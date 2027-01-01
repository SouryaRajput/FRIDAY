"""Resolve software names before searching web pages. Discovery never executes packages."""

import base64
import hashlib
import platform
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import requests
import urllib3

from Core import workstation as ws

BASE = "https://downloads.claude.ai/claude-code-releases"
GOOGLE = "https://marketplace.visualstudio.com/_apis/public/gallery/publishers/GoogleCloudTools/vsextensions/cloudcode/latest/vspackage"
NETWORK = (requests.RequestException, urllib3.exceptions.HTTPError, OSError)
NAME = re.compile(r"(?:@[a-z0-9_-]+/)?[a-z0-9][a-z0-9._+-]{0,100}")
REPOSITORY = r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,98}"
APP_MENU = re.compile(r"\s+(?:to|in|into)\s+(?:(?:my|the)\s+)?(?:linux\s+)?(?:apps?|applications?)\s+(?:menu|launcher)\s*$", re.I)


@dataclass(frozen=True)
class Package:
    source: str
    name: str
    url: str = ""
    checksum: str = ""
    size: int | None = None
    filename: str = ""
    repository: str = ""
    signature: bytes = b""


def metadata(url):
    reply = requests.get(url, timeout=(3, 6), allow_redirects=False)
    if reply.status_code == 429 or reply.status_code >= 500:
        raise requests.HTTPError("Release service temporarily unavailable.")
    if reply.status_code != 200:
        raise ValueError("No matching release metadata.")
    return reply


def claude_release(channel="latest"):
    arch = {"x86_64": "x64", "aarch64": "arm64"}.get(platform.machine())
    if platform.system() != "Linux" or not arch:
        raise ValueError("This Claude Code downloader supports Linux x64 and arm64.")
    target = "linux-" + arch
    version = metadata(f"{BASE}/{channel}").text.strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Invalid release version.")
    release = metadata(f"{BASE}/{version}/manifest.json").json()["platforms"][target]
    if (
        not re.fullmatch("[0-9a-f]{64}", release["checksum"])
        or not isinstance(release["size"], int)
        or release["size"] <= 0
    ):
        raise ValueError("Incomplete release manifest.")
    return Package(
        "Anthropic",
        f"Claude Code {version}",
        f"{BASE}/{version}/{target}/claude",
        release["checksum"],
        release["size"],
        f"claude-{version}-{target}",
    )


def package_request(goal):
    text = ws.request_body(goal)
    lookup = ws.category(text) == "lookup"
    if lookup:
        text = re.sub(
            r"^(?:look up (?:the )?(?:app|application|package|download)(?: for)?|find (?:the )?(?:official )?download (?:for|of))\s+",
            "lookup ", text, count=1, flags=re.I,
        )
    match = re.fullmatch(
        r"(download|install|lookup)\s+(.+?)(?:\s+for me)?[.!?]*", text, re.IGNORECASE
    )
    if not match:
        return None
    name = match[2].strip()
    verb = match[1].lower()
    if verb in {"download", "install"} and (menu := APP_MENU.search(name)):
        name = name[:menu.start()].strip()
        verb = "install_menu"
    typed = re.match(r"(?:the )?(package|app|application)\s+(.+)", name, re.I)
    if typed:
        name = typed[2]
        if verb == "download" and typed[1].casefold() == "package":
            verb = "download_package"
    if name.casefold() in ("cloud code for vs code", "google cloud code for vs code"):
        return verb, "google cloud code"
    if repository := re.fullmatch(rf"(?:https://github\.com/|github[ :]+)({REPOSITORY})/?", name, re.I):
        return verb, repository[1]
    if repo_hint := re.fullmatch(r"(.+?)\s+from github", name, re.I):
        name = repo_hint[1]
        if re.fullmatch(r"[\w][\w .+-]{0,95}", name) and ws.filtered(name) == name:
            return verb, "github:" + name
    if official_document(name.casefold()):
        return verb, name
    if re.search(
        r"\.(pdf|docx?|txt|csv|xlsx?|png|jpe?g|mp[34]|zip|tar|gz|exe|deb|vsix)$",
        name,
        re.IGNORECASE,
    ) or ("/" in name and not NAME.fullmatch(name)):
        return None
    if ws.filtered(name) != name or re.search(
        r"\b(my|our|private|invoice|report|document|attachment|password|token|secret|photo|video|email)\b",
        name,
        re.IGNORECASE,
    ):
        return None
    if not re.fullmatch(r"[\w@][\w@ ./+-]{0,95}", name) or re.search(
        r"\b(and|then|using|from|via|with|in|into|on|at|for|but|without|please)\b",
        name,
        re.IGNORECASE,
    ):
        return None
    return verb, name


def followup_request(goal, context):
    if not (command := re.fullmatch(
        r"(download|install)\s+(?:it|that|(?:the|that)\s+(?:one|app|application|package|file))[.!?]*",
        ws.request_body(goal), re.I,
    )):
        return None
    for turn in reversed(context.get("recent_turns", [])):
        if turn.get("role") != "user":
            continue
        previous = package_request(turn.get("content", ""))
        if previous and previous[1].casefold() not in {"it", "that", "the app", "the file", "the package"}:
            verb = "download_package" if "package" in command[0].casefold() else command[1].lower()
            if previous[0] == "install_menu" and verb != "download_package":
                verb = "install_menu"
            return verb, previous[1]
    return None


def publisher_request(goal):
    """Resolve a named public document only on the publisher the user supplied."""
    match = re.fullmatch(
        r"download\s+(?:the\s+)?([\w .()+-]{1,130}\.(?:pdf|txt|csv|json|epub))\s+from\s+"
        r"(?:https://)?([a-z0-9.-]+\.[a-z]{2,})(?:/)?[.!?]*",
        ws.request_body(goal),
        re.I,
    )
    return (match[1], match[2].lower()) if match else None


def publisher_file(name, host):
    from Core.web_searcher import DDGS

    if DDGS is None:
        return None
    with DDGS(timeout=5) as search:
        rows = search.text(f'site:{host} "{name}"', max_results=10)
    for row in rows:
        link = row.get("href", "")
        try:
            parsed = ws.checked_url(link)
        except (ValueError, TypeError):
            continue
        if (
            parsed.hostname.removeprefix("www.") == host.removeprefix("www.")
            and unquote(parsed.path.rsplit("/", 1)[-1]).casefold() == name.casefold()
        ):
            return Package(host, name, link, filename=name)
    return None


def handle_publisher_file(job, name, host):
    from agents.mission import Blocked

    job.checkpoint("Checking the publisher site")
    try:
        package = publisher_file(name, host)
        if package:
            return fetch(job, package, approve=False)
    except Exception as exc:
        raise Blocked(f"The publisher lookup or download failed ({type(exc).__name__}).") from exc
    raise Blocked(f"I couldn't verify {name} on {host}.")



def pacman(name, stop):
    with tempfile.TemporaryDirectory() as empty:
        rows = ws.run(
            ["pacman", "-Sp", "--nodeps", "--cachedir", empty, "--print-format", "%r %n %l %h", name],
            stop,
            8,
        )
    for line in rows.splitlines():
        parts = line.split()
        if len(parts) == 4:
            repo, package, url, checksum = parts
        elif len(parts) == 3:
            package, url, checksum = parts
            repo = ""
        else:
            continue
        if (
            package == name
            and url.startswith("https://")
            and re.fullmatch("[0-9a-f]{64}", checksum)
        ):
            return Package("Pacman", name, url, checksum, repository=repo)


def mirrors(repository, stop):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,80}", repository):
        return []
    rows = ws.run(["pacman-conf", "--repo", repository, "Server"], stop, 3)
    result = []
    for line in rows.splitlines():
        base = line.strip().rstrip("/")
        try:
            parsed = ws.checked_url(base)
        except (ValueError, TypeError):
            continue
        if not parsed.query and base not in result:
            result.append(base)
    return result[:4]


def _repository_entry(repository, mirror, name, stop):
    """Read a temporary repository index without mutating the system package DB."""
    with tempfile.TemporaryDirectory(prefix="friday-repo-") as temp:
        archive = Path(temp) / "index.db"
        with requests.get(
            f"{mirror}/{repository}.db", stream=True, timeout=(3, 5), allow_redirects=False,
        ) as response:
            response.raise_for_status()
            if response.status_code != 200:
                return None
            size = 0
            with archive.open("wb") as output:
                for chunk in response.iter_content(65536):
                    size += len(chunk)
                    if stop() or size > 32 * 1024**2:
                        return None
                    output.write(chunk)
        desc = ws.run(["bsdtar", "-xOf", str(archive), "--include", name + "-[0-9]*/desc"], stop, 6)
    fields = {
        key: value.strip()
        for key, value in re.findall(r"(?ms)^%([A-Z0-9]+)%\n([^\n]+)", desc)
    }
    filename = fields.get("FILENAME", "")
    digest = fields.get("SHA256SUM", "")
    if (
        fields.get("NAME") != name
        or not filename.startswith(name + "-")
        or not re.fullmatch(r"[a-zA-Z0-9._+-]+\.pkg\.tar\.(?:zst|xz|gz)", filename)
        or not re.fullmatch("[0-9a-f]{64}", digest)
    ):
        return None
    architecture = fields.get("ARCH")
    if architecture not in {"any", platform.machine(), "x86_64_v3", "x86_64_v4"}:
        return None
    signature = base64.b64decode(fields.get("PGPSIG", ""), validate=True)
    size = int(fields.get("CSIZE", "0"))
    if not signature or not 0 < size <= 2 * 1024**3:
        return None
    return Package("Pacman", name, f"{mirror}/{filename}", digest, size, filename, repository, signature)


def _verify_package(signature, path, cancelled):
    """Verify a freshly discovered archive against installed distribution keys."""
    keyrings = [p for p in Path("/usr/share/pacman/keyrings").glob("*.gpg") if p.is_file()]
    if not keyrings:
        raise ValueError("No distribution signing keyring is available.")
    with tempfile.TemporaryDirectory(prefix="friday-package-signature-") as temp:
        sig = Path(temp) / "package.sig"
        sig.write_bytes(signature)
        args = ["gpgv", "--homedir", temp]
        for keyring in keyrings:
            args += ["--keyring", str(keyring)]
        ws.run([*args, str(sig), str(path)], cancelled, 8)


def tailscale_release():
    architecture = {"x86_64": "amd64", "aarch64": "arm64", "i686": "386"}.get(platform.machine())
    if not architecture:
        return None
    origin = "https://pkgs.tailscale.com/stable/"
    release = metadata(origin + "?mode=json").json()["Tarballs"].get(architecture)
    if not isinstance(release, str) or not re.fullmatch(
        rf"tailscale_[0-9]+\.[0-9]+\.[0-9]+_{architecture}\.tgz", release,
    ):
        return None
    checksum = metadata(origin + release + ".sha256").text.strip()
    if re.fullmatch("[0-9a-f]{64}", checksum):
        return Package("Tailscale", "tailscale", origin + release, checksum, filename=release)


def package_sources(package, stop):
    yield package
    if not package.repository or stop():
        return
    try:
        configured = mirrors(package.repository, stop)
    except (OSError, ValueError):
        return
    filename = Path(urlsplit(package.url).path).name
    tried = {package.url}
    for index, mirror in enumerate(configured):
        url = f"{mirror}/{filename}"
        if url not in tried and not stop():
            tried.add(url)
            yield replace(package, url=url)
        if stop():
            return
        if index >= 2:
            continue
        try:
            current = _repository_entry(package.repository, mirror, package.name, stop)
        except (*NETWORK, ValueError):
            continue
        if current and current.url not in tried:
            tried.add(current.url)
            yield current


def npm(name, stop):
    info = metadata(
        "https://registry.npmjs.org/" + quote(name, safe="@") + "/latest"
    ).json()
    url = info["dist"]["tarball"]
    if info["name"] == name and urlsplit(url).hostname == "registry.npmjs.org":
        return Package("npm", name, url)


def aur(name, stop):
    info = metadata(
        "https://aur.archlinux.org/rpc/v5/info?arg[]=" + quote(name, safe="")
    ).json()
    for item in info["results"]:
        if item["Name"] == name and re.fullmatch(
            r"/cgit/aur.git/snapshot/[\w.+-]+\.tar\.gz", item["URLPath"]
        ):
            return Package(
                "AUR source recipe", name, "https://aur.archlinux.org" + item["URLPath"]
            )


def flatpak(name, stop):
    app = ws.app_id(name, stop)
    return Package(
        "Flathub", app, f"https://dl.flathub.org/repo/appstream/{app}.flatpakref"
    )


def discover(name, stop, *, skip_flatpak=False):
    slug = name.lower().replace(" ", "-")
    sources = [] if skip_flatpak else [(flatpak, name)]
    if NAME.fullmatch(slug):
        sources.append((pacman, slug))
        sources.append((npm, slug))
        if not slug.startswith("@"):
            sources.append((aur, slug))

    def check(pair):
        fn, key = pair
        if stop():
            return None
        try:
            pkg = fn(key, stop)
            if fn is flatpak and pkg.name == key:
                ref = ws.run(
                    ["flatpak", "remote-info", "--user", "--show-ref", "flathub", key],
                    stop,
                    10,
                )
                if not ref.startswith("app/" + key + "/"):
                    return None
            return pkg
        except (*NETWORK, ValueError, KeyError, TypeError, IndexError):
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        return [p for p in pool.map(check, sources) if p]


def resolve_cloud(job, name):
    from agents.mission import Blocked

    clean = name.lower()
    if clean in ("cloud code", "cloudcode", "clawed code", "clod code"):
        choice = job.state.get("cloud_choice")
        if not choice:
            answer = (
                job.ask(
                    "Did you mean Claude Code by Anthropic, or Google Cloud Code for VS Code? Say Anthropic or Google."
                )
                .casefold()
                .strip(" .!?")
            )
            answer = re.sub(
                r"^(?:(?:yes|yep|yeah|no)[, ]+)?(?:i (?:mean|meant|means|want) )?",
                "",
                answer,
            )
            answer = re.sub(r"[, ]+please$", "", answer)
            if re.fullmatch(
                r"(?:anthropic|claude(?: code)?|claude code by anthropic|the first one|first|one|1)",
                answer,
            ):
                choice = "claude code"
            elif re.fullmatch(
                r"(?:google(?: cloud code)?|the second one|second|two|2)", answer
            ):
                choice = "google cloud code"
            else:
                raise Blocked(
                    "I need the publisher, Anthropic or Google, before choosing the download."
                )
            job.state["cloud_choice"] = choice
            job.checkpoint("Identified " + choice)
        clean = choice
    if clean in (
        "claude code",
        "claude-code",
        "anthropic claude code",
        "claude code by anthropic",
        "@anthropic-ai/claude-code",
    ):
        return "anthropic"
    if clean in (
        "google cloud code",
        "googlecloudtools.cloudcode",
        "cloud code for vs code",
    ):
        return "google"


def fetch(job, pkg, *, approve=True):
    from agents.mission import Blocked

    stop = lambda: job.cancelled or not job.updates.empty()
    filename = pkg.filename or pkg.url.rsplit("/", 1)[-1]
    dest = Path.home() / "Downloads" / filename
    if (
        pkg.checksum
        and dest.is_file()
        and not dest.is_symlink()
        and (not pkg.size or dest.stat().st_size == pkg.size)
    ):
        with dest.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() == pkg.checksum:
                return (
                    f"Already downloaded and verified {pkg.name} in Downloads.\n{dest}"
                )
    if approve:
        job.approve(
            f"Download {pkg.name} from {pkg.source} ({urlsplit(pkg.url).hostname}) as {filename} in Downloads?"
        )
    if stop():
        raise Blocked("Download stopped.")
    job.checkpoint("Downloading " + pkg.name)
    result = ws.download(
        pkg.url,
        stop,
        filename=filename,
        checksum=pkg.checksum or None,
        expected_size=pkg.size,
        **({"verify": lambda path: _verify_package(pkg.signature, path, stop)} if pkg.signature else {}),
    )
    receipt = result + f"\nSource: {pkg.source} ({urlsplit(pkg.url).hostname})\n{dest}"
    job.state["evidence"].append({"action": "download_file", "result": receipt})
    return receipt


def handle(job, verb, name):
    """Return None to hand an unresolved public name to the general planner."""
    from agents.mission import Blocked

    stop = lambda: job.cancelled or not job.updates.empty()
    if re.fullmatch(REPOSITORY, name):
        return handle_github(job, verb, name, repository=name, required=True)
    if name.startswith("github:"):
        return handle_github(job, verb, name.removeprefix("github:"), required=True)
    chosen = resolve_cloud(job, name)
    if chosen and verb == "install_menu":
        raise Blocked("This release has no Linux desktop launcher. Ask for a file download instead.")
    if chosen == "anthropic" and verb == "lookup":
        return "Found Claude Code from Anthropic.\nhttps://code.claude.com/docs/en/setup"
    if chosen == "google" and verb == "lookup":
        return "Found Google Cloud Code in the Visual Studio Marketplace.\nhttps://marketplace.visualstudio.com/items?itemName=GoogleCloudTools.cloudcode"
    if chosen == "anthropic":
        for channel in ("latest", "stable"):
            job.checkpoint("Checking Anthropic's " + channel + " release")
            if stop():
                raise Blocked("Stopped before downloading.")
            try:
                pkg = claude_release(channel)
                receipt = fetch(job, pkg)
                break
            except (*NETWORK, KeyError, IndexError, TypeError):
                if stop() or channel == "stable":
                    raise Blocked(
                        "Anthropic's release could not be retrieved. No installation attempted."
                    )
            except ValueError as exc:
                raise Blocked(str(exc)) from exc
        if verb in {"download", "download_package"}:
            return receipt
        target = Path.home() / ".local/bin/claude"
        if target.exists() or target.is_symlink():
            raise Blocked(
                "Claude Code was downloaded. I won't replace an existing claude command."
            )
        job.approve(
            f"Install the verified {pkg.name} binary as {target} for your account?"
        )
        if stop():
            raise Blocked("Stopped before installation.")
        job.checkpoint("Installing Claude Code")
        target.parent.mkdir(parents=True, exist_ok=True)
        with (
            (Path.home() / "Downloads" / pkg.filename).open("rb") as src,
            tempfile.NamedTemporaryFile(dir=target.parent) as dst,
        ):
            import os
            import shutil

            shutil.copyfileobj(src, dst)
            dst.flush()
            dst.seek(0)
            if hashlib.file_digest(dst, "sha256").hexdigest() != pkg.checksum or stop():
                raise Blocked(
                    "Install cancelled or binary changed. No command installed."
                )
            os.fchmod(dst.fileno(), 0o755)
            os.link(dst.name, target)
        return f"Installed {pkg.name} at {target}. Its checksum matches Anthropic's release."
    if chosen == "google":
        if verb == "install":
            raise Blocked(
                "Google Cloud Code is a VS Code extension. Ask me to download its VSIX file."
            )
        return fetch(
            job,
            Package(
                "Visual Studio Marketplace",
                "Google Cloud Code",
                GOOGLE,
                filename="google-cloud-code.vsix",
            ),
        )
    job.checkpoint("Looking up " + name)
    title = name.casefold().strip()
    if document := official_document(title):
        return source_receipt(document) if verb == "lookup" else fetch(job, document, approve=False)

    # An explicitly named ecosystem always wins over a package with the same slug elsewhere.
    ecosystem = re.fullmatch(r"(npm|aur)\s+(.+)", title)
    if ecosystem:
        resolver, label = (npm, "npm") if ecosystem[1] == "npm" else (aur, "AUR")
        if verb == "install" or not NAME.fullmatch(ecosystem[2]):
            raise Blocked(f"Use a valid {label} package name for download.")
        try:
            result = resolver(ecosystem[2], stop)
        except (*NETWORK, ValueError, TypeError, KeyError):
            result = None
        if not result:
            raise Blocked(f"No exact package found in {label}.")
        return source_receipt(result) if verb == "lookup" else fetch(job, result, approve=False)

    app = None
    if verb != "download_package":
        try:
            app = flatpak(name, stop)
        except (ValueError, OSError):
            pass
    if app:
        try:
            if verb == "lookup":
                ws._flathub_ref(app.name, stop)
                return f"Found {name} on Flathub.\nhttps://flathub.org/apps/{app.name}"
            if stop():
                raise Blocked("App installation stopped.")
            job.state["inflight"] = "install_app"
            job.checkpoint(f"Installing {name} from Flathub")
            result = ws.install(app.name, stop)
            job.state.pop("inflight", None)
            return result
        except (ValueError, OSError) as exc:
            raise Blocked(str(exc)) from exc
    if verb == "install_menu":
        return handle_github(job, verb, name, required=True)

    slug = title.replace(" ", "-")
    native = None
    if NAME.fullmatch(slug) and not slug.startswith("@"):
        try:
            native = pacman(slug, stop)
        except (ValueError, OSError):
            pass
    if stop():
        raise Blocked("Package lookup stopped.")
    if verb == "lookup":
        if slug == "tailscale":
            return "Found Tailscale's official Linux downloads.\nhttps://pkgs.tailscale.com/stable/"
        if native:
            return f"Found {native.name} in the configured {native.repository or 'Pacman'} repository."
        return handle_github(job, verb, name, required=True)
    if verb == "install":
        if native:
            raise Blocked(f"{name} is available as a package for Downloads; this request needs a system package installer.")
        return handle_github(job, verb, name, required=True)

    last_error = None
    if native:
        for candidate in package_sources(native, stop):
            try:
                return fetch(job, candidate, approve=False)
            except (ws.DownloadHTTPError, *NETWORK) as exc:
                last_error = exc
            except ValueError as exc:
                # A corrupt or mismatched mirror can be discarded. Do not repeat
                # local filesystem errors or retry a cancelled request.
                if re.search(r"checksum mismatch|size mismatch|gpgv exited", str(exc), re.I):
                    last_error = exc
                    continue
                raise Blocked(str(exc)) from exc
    if slug == "tailscale" and not stop():
        try:
            if release := tailscale_release():
                return fetch(job, release, approve=False)
        except (ValueError, *NETWORK, KeyError, TypeError) as exc:
            last_error = exc
    if stop():
        raise Blocked("Download stopped.")
    if last_error:
        status = f" The last mirror returned HTTP {last_error.status}." if isinstance(last_error, ws.DownloadHTTPError) else ""
        raise Blocked(f"I couldn't verify a downloadable {name} archive after trying the available sources.{status}")
    return handle_github(job, verb, name) if verb == "download" else None


def handle_github(job, verb, name, *, repository=None, required=False):
    from agents.mission import Blocked
    from Core import github_apps

    stop = lambda: job.cancelled or not job.updates.empty()
    job.checkpoint("Checking GitHub releases for " + name)
    try:
        matches = github_apps.discover(name, stop, repository=repository)
        if stop():
            raise Blocked("Stopped while checking GitHub releases.")
        if len(matches) > 1:
            choices = ", ".join(package.repository for package in matches)
            raise Blocked(f"I found multiple matching GitHub releases: {choices}. Specify the repository.")
        if not matches:
            if required:
                raise Blocked(f"I couldn't verify a Linux AppImage for {name} on GitHub.")
            return None
        package = matches[0]
        if verb == "lookup":
            return source_receipt(package)
        if verb in {"download", "install", "install_menu"}:
            job.checkpoint("Registering " + package.name + " in the app menu")
            return github_apps.install(package, stop)
        return fetch(job, package, approve=False)
    except (*NETWORK, KeyError, TypeError, ValueError) as exc:
        if required:
            raise Blocked(f"I couldn't verify or retrieve {name} from GitHub. {exc}") from exc
        return None


def official_document(title):
    match = re.fullmatch(r"(?:ietf\s+)?rfc[ -]?(\d{1,5})(?:\.txt)?", title)
    if match:
        filename = f"rfc{match[1]}.txt"
        return Package("RFC Editor", f"RFC {match[1]}", f"https://www.rfc-editor.org/rfc/{filename}", filename=filename)


def source_receipt(package):
    return f"Found {package.name} from {package.source}.\n{package.url}"
