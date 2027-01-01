"""Local workstation actions. Commands run as argv, never as shell programs."""

import hashlib
import ipaddress
import os
import re
import shlex
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

from Core.controls import filtered


def request_body(text):
    return re.sub(
        r"^(?:(?:hey\s+)?friday[,!. ]+|please |(?:can|could|would|will) you )+",
        "",
        text.strip(),
        flags=re.I,
    )


def ram_question(text):
    q = request_body(text).lower()
    if re.search(
        r"\b(?:does|did) .+ (?:use|consume)|\b(?:chrome|firefox|brave|spotify|python|discord|friday|chatgpt|vscode|java)\b",
        q,
    ):
        return False
    return bool(
        re.search(r"\b(?:ram|memory)\b", q)
        and re.search(
            r"\b(?:us(?:e|ed|age|ing)|consum\w+|taking|eating|available|free|left|most|highest|top|how much|hogs?)\b",
            q,
        )
        and not re.search(
            r"\b(?:kill|stop|close|end|restart|clear|release|free up|install|run|download|fix|reduce|increase|upgrade|buy|how to|how do i|should|why|cpu|disk|vram|gpu|swap|save|write|send|open|search|browser history)\b",
            q,
        )
        and re.match(
            r"(?:check|tell|show|list|give|which|what|how much|who|find|report|ram|memory|top)\b",
            q,
        )
    )


def ram_report():
    import psutil

    memory = psutil.virtual_memory()
    report = f"You're using {memory.percent:.0f}% of RAM, with {memory.available / 2**30:.1f} GB available."
    top = None
    for proc in psutil.process_iter(["name", "memory_info"]):
        try:
            info = proc.info
            if info.get("memory_info") and (
                not top or info["memory_info"].rss > top[0]
            ):
                top = (
                    info["memory_info"].rss,
                    info.get("name") or f"PID {proc.pid}",
                    proc,
                )
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    if not top:
        return report + " I couldn't read the process list."
    size = f"{top[0] / 2**30:.2f} GB" if top[0] >= 2**30 else f"{top[0] / 2**20:.0f} MB"
    name = re.sub(r"[^\w .+-]", "", top[1])[:64]
    if name.lower().startswith("python"):
        try:
            if top[2].cmdline()[1:3] == ["-m", "voice.voice_loop"]:
                name = "FRIDAY’s voice engine"
        except (psutil.Error, OSError):
            pass
    return f"{report} {name} is the largest individual process at {size}."


def category(text):
    q = request_body(text)
    if re.match(r"(?:look up (?:the )?(?:app|application|package|download)|find (?:the )?(?:official )?download (?:for|of))\b", q, re.I):
        return "lookup"
    if re.match(r"download\b", q, re.I):
        return "download"
    if re.match(r"install\b", q, re.I):
        return "install"
    tokens = q.split()
    if (
        len(tokens) >= 2
        and tokens[0].lower() in {"run", "execute"}
        and tokens[1] in COMMANDS
    ):
        return "terminal"
    if re.match(
        r"(?:run|execute)\b.*\b(?:command|terminal|shell|free|ps|df|uptime|uname|pwd|ls|git|du|lsblk|lscpu|whoami)\b",
        q,
        re.I,
    ):
        return "terminal"


def direct(text):
    q = request_body(text)
    m = re.fullmatch(r"download\s+(https://\S+)", q, re.I)
    if m:
        return "download_file", {"url": m[1]}
    m = re.fullmatch(r"install\s+([A-Za-z0-9][\w.+-]*(?: [\w.+-]+){0,3})", q, re.I)
    if m and not re.search(r"\b(?:and|then|from|using|via|with|on|for)\b", m[1], re.I):
        return "install_app", {"package": m[1].rstrip(".")}
    m = re.fullmatch(
        r"(?:run|execute)\s+(?:(?:the )?(?:terminal |shell )?command[: ]+)?(.+?)(?: in (?:the )?terminal)?",
        q,
        re.I,
    )
    if (
        m
        and m[1].strip()
        and m[1].split()[0] in COMMANDS
        and not re.search(r"\b(?:and|then)\b", m[1])
    ):
        return "shell_execute", {"command": m[1]}
    return None


# Diagnostic invocations that expose no file contents or command-line secrets.
AUTO = {
    "free",
    "free -h",
    "uptime",
    "uname -a",
    "uname -r",
    "df -h",
    "pwd",
    "whoami",
    "lscpu",
    "lsblk",
    "ps -eo pid,comm,rss --sort=-rss",
    "ps -eo pid,comm,%mem --sort=-%mem",
}
COMMANDS = {c.split()[0] for c in AUTO} | {
    "ls",
    "du",
    "stat",
    "wc",
    "head",
    "tail",
    "cat",
    "date",
    "hostname",
    "id",
    "git",
    "mkdir",
    "touch",
    "cp",
    "mv",
    "pacman",
    "flatpak",
    "which",
    "ps",
}


def command_args(command):
    from Core.security.policy import SecurityPolicy

    if (
        not isinstance(command, str)
        or len(command) > 400
        or any(c in command for c in "\r\n\x00;&|`$<>")
        or SecurityPolicy().evaluate(command).is_blocked
    ):
        raise ValueError(
            "Use one command without shell operators, elevated privileges or secrets."
        )
    args = shlex.split(command)
    if not args or args[0] not in COMMANDS:
        raise ValueError(
            "Unsupported terminal program. Use a diagnostic, file command, or the dedicated installer."
        )
    name = args[0]
    if any(ord(c) < 32 or ord(c) == 127 for c in command):
        raise ValueError("Control characters are not supported.")
    if name == "git" and args[1:] not in (
        ["status"],
        ["status", "--short"],
        ["branch"],
        ["log", "-1", "--oneline"],
    ):
        raise ValueError("Use git status, branch or log -1 --oneline.")
    if (name == "pacman" and args[1:] not in (["-Q"], ["-Qe"])) or (
        name == "flatpak" and args[1:] not in (["list"], ["list", "--app"])
    ):
        raise ValueError("Use the dedicated installer for package changes.")
    if (
        name
        in {
            "free",
            "uptime",
            "uname",
            "df",
            "pwd",
            "whoami",
            "lscpu",
            "lsblk",
            "hostname",
            "id",
            "which",
        }
        and " ".join(args) not in AUTO
    ):
        if (
            name != "which"
            or len(args) != 2
            or not re.fullmatch("[a-zA-Z0-9_.+-]+", args[1])
        ):
            raise ValueError("Unsupported diagnostic arguments.")
    if name == "ps" and " ".join(args) not in AUTO:
        raise ValueError(
            "Use ps -eo pid,comm,rss --sort=-rss to omit private command lines."
        )
    if name in {
        "mkdir",
        "touch",
        "cp",
        "mv",
        "ls",
        "stat",
        "du",
        "wc",
        "cat",
        "head",
        "tail",
        "date",
    }:
        for arg in args[1:]:
            if arg.startswith("-"):
                if arg not in {
                    "-l",
                    "-h",
                    "-lh",
                    "-sh",
                    "-n",
                    "-p",
                    "-a",
                    "-la",
                    "-b",
                    "-w",
                    "-c",
                }:
                    raise ValueError("Unsupported file command option.")
                continue
            path = Path(arg).expanduser().resolve()
            if (
                not any(
                    path.is_relative_to(base)
                    for base in (Path.home(), Path.cwd(), Path.cwd().parent)
                )
                or any(p.startswith(".") for p in path.parts)
                or path.name in {"credentials.json", "id_rsa"}
                or path.suffix in {".pem", ".key", ".db", ".sqlite3"}
            ):
                raise ValueError(
                    "Choose a non-sensitive file in your home or project folders."
                )
            if name == "touch" and path.exists():
                raise ValueError("Choose a new filename.")
            if name in {"head", "tail", "cat", "wc"} and not path.is_file():
                raise ValueError("Choose a regular file.")
    if name in {"cp", "mv"}:
        paths = [Path(a).expanduser() for a in args[1:] if not a.startswith("-")]
        if len(paths) != 2 or not paths[0].is_file() or paths[0].is_symlink():
            raise ValueError("Specify one regular source file and one destination.")
        dest = paths[1] / paths[0].name if paths[1].is_dir() else paths[1]
        if dest.exists() or dest.is_symlink():
            raise ValueError("I won't overwrite an existing file.")
        args.insert(1, "--update=none-fail")
    return [os.path.expanduser(a) for a in args]


def run(args, cancelled, timeout=25):
    if cancelled():
        raise ValueError("Cancelled.")
    env = {
        k: v
        for k, v in os.environ.items()
        if k
        in {
            "HOME",
            "LANG",
            "USER",
            "XDG_RUNTIME_DIR",
            "DBUS_SESSION_BUS_ADDRESS",
            "DISPLAY",
            "WAYLAND_DISPLAY",
            "XDG_DATA_HOME",
            "XDG_CONFIG_HOME",
        }
    }
    env.update(
        PATH="/usr/bin:/bin",
        LC_ALL="C.UTF-8",
        GIT_PAGER="cat",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL="/dev/null",
        GIT_CONFIG_COUNT="1",
        GIT_CONFIG_KEY_0="core.fsmonitor",
        GIT_CONFIG_VALUE_0="false",
    )
    with tempfile.TemporaryFile() as log:
        with subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=env,
            start_new_session=True,
        ) as proc:
            end = time.monotonic() + timeout
            while proc.poll() is None:
                if (
                    cancelled()
                    or time.monotonic() > end
                    or os.fstat(log.fileno()).st_size > 4 * 1024 * 1024
                ):
                    import signal

                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    raise ValueError(
                        "Command stopped, timed out or produced too much output. Check its state before retrying."
                    )
                time.sleep(0.05)
            log.seek(0)
            raw = log.read(8192).decode(errors="replace").strip()
            output = filtered(raw)
            if proc.returncode:
                raise ValueError(
                    f"{args[0]} exited with code {proc.returncode}. {output[-300:]}"
                )
            # Preserve checksums only for the internal package resolver.
            return raw if args[:2] == ["pacman", "-Sp"] or args[0] in {"pacman-conf", "bsdtar"} else output


def flatpak_data():
    return Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local/share")) / "flatpak"


def app_id(package, cancelled):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.+_ -]{0,90}", package):
        raise ValueError("Specify an app name or Flathub ID.")
    if re.fullmatch(r"[a-zA-Z][\w-]*(?:\.[\w-]+){2,}", package):
        return package
    publisher, _, title = package.partition(" ")
    namespace = {"gnome": "org.gnome.", "kde": "org.kde."}.get(publisher.casefold())
    find = title if namespace and title else package
    rows = run(
        ["flatpak", "search", "--user", "--columns=name,application,remotes", find],
        cancelled,
        12,
    )
    matches = []
    for line in rows.splitlines():
        parts = line.split("\t")
        if (
            len(parts) == 3
            and "flathub" in parts[2].split(",")
            and re.fullmatch(r"[a-zA-Z][\w-]*(?:\.[\w-]+){2,}", parts[1])
        ):
            matches.append(parts[:2])
    def normalize(name):
        return re.sub(r"[^a-z0-9]", "", name.casefold())

    exact = list({
        app for name, app in matches
        if normalize(name) == normalize(find) and (not namespace or app.casefold().startswith(namespace))
    })
    if len(exact) == 1:
        return exact[0]
    choices = ", ".join(app for _, app in matches[:4])
    raise ValueError(
        "Specify the exact Flathub ID"
        + (" from " + choices if choices else " for " + package)
        + "."
    )


def checked_url(url):
    if len(url) > 2048 or any(c.isspace() or ord(c) < 32 for c in url) or "\\" in url:
        raise ValueError("Invalid URL.")
    u = urlsplit(url)
    if (
        u.scheme != "https"
        or not u.hostname
        or u.username is not None
        or u.port not in (None, 443)
        or u.fragment
    ):
        raise ValueError("Use a public HTTPS link without credentials or fragments.")
    return u


class DownloadHTTPError(ValueError):
    def __init__(self, status):
        self.status = status
        super().__init__(f"Download returned HTTP {status}.")


def download(url, cancelled, *, filename=None, checksum=None, expected_size=None, verify=None, folder=None):
    import urllib3

    package = filename is not None
    u = checked_url(url)
    filename = filename or unquote(u.path.rsplit("/", 1)[-1]) or "download"
    if not re.fullmatch(
        r"[\w][\w .()+-]{0,180}", filename
    ) or filename.lower().endswith((".desktop", ".service", ".lnk")):
        raise ValueError("Choose a direct link with a safe file name.")
    folder = folder if folder is not None else Path.home() / "Downloads"
    folder.mkdir(exist_ok=True)
    target = folder / filename
    if target.exists() or target.is_symlink():
        raise ValueError("That file already exists. I won't overwrite it.")
    limit = min(2 * 1024**3, shutil.disk_usage(folder).free - 512 * 1024**2)
    deadline = time.monotonic() + 600
    for _ in range(6):
        if cancelled():
            raise ValueError("Download cancelled.")
        # Pin the validated address while retaining TLS hostname checks.
        addresses = socket.getaddrinfo(u.hostname, 443, type=socket.SOCK_STREAM)
        candidates = [ipaddress.ip_address(row[4][0]) for row in addresses]
        if not candidates or any(
            not ip.is_global or ip.is_multicast for ip in candidates
        ):
            raise ValueError("Private and local addresses are blocked.")
        addr = min(candidates, key=lambda ip: ip.version)
        with urllib3.HTTPSConnectionPool(
            str(addr),
            443,
            server_hostname=u.hostname,
            assert_hostname=u.hostname,
            cert_reqs="CERT_REQUIRED",
        ) as pool:
            path = (u.path or "/") + ("?" + u.query if u.query else "")
            with pool.urlopen(
                "GET",
                path,
                headers={"Host": u.hostname, "Accept-Encoding": "identity"},
                redirect=False,
                retries=False,
                preload_content=False,
                timeout=urllib3.Timeout(connect=8, read=15),
            ) as response:
                if response.status in {
                    301,
                    302,
                    303,
                    307,
                    308,
                } and response.headers.get("location"):
                    url = urljoin(url, response.headers["location"])
                    u = checked_url(url)
                    continue
                if response.status != 200:
                    raise DownloadHTTPError(response.status)
                if (
                    package
                    and "text/html" in response.headers.get("content-type", "").lower()
                ):
                    raise ValueError(
                        "The publisher returned a web page instead of a package."
                    )
                length = int(response.headers.get("content-length", "-1"))
                if length > limit:
                    raise ValueError(
                        "This file exceeds available space or the 2 GB download limit."
                    )
                encoding = response.headers.get("content-encoding", "identity").lower()
                if package and encoding not in {"identity", "gzip"}:
                    raise ValueError("Unexpected package encoding.")
                decompress = package and encoding == "gzip"
                digest = hashlib.sha256()
                size = 0
                with tempfile.NamedTemporaryFile(dir=folder, prefix=".friday-download-") as tmp:
                    for chunk in response.stream(65536, decode_content=decompress):
                        size += len(chunk)
                        if cancelled() or time.monotonic() > deadline or size > limit:
                            raise ValueError(
                                "Download stopped. No partial file retained."
                            )
                        tmp.write(chunk)
                        digest.update(chunk)
                    received = response.tell() if decompress else size
                    if not size or (length >= 0 and received != length) or cancelled():
                        raise ValueError("Incomplete or cancelled download.")
                    if expected_size is not None and size != expected_size:
                        raise ValueError("Release size mismatch. No file saved.")
                    if checksum and digest.hexdigest() != checksum:
                        raise ValueError("Release checksum mismatch. No file saved.")
                    tmp.flush()
                    if package and filename == "google-cloud-code.vsix":
                        import json
                        import zipfile

                        try:
                            with zipfile.ZipFile(tmp) as archive:
                                info = archive.getinfo("extension/package.json")
                                if info.file_size > 2_000_000:
                                    raise ValueError(
                                        "Unexpected extension manifest size."
                                    )
                                manifest = json.loads(archive.read(info))
                                if (
                                    manifest.get("publisher", "").lower(),
                                    manifest.get("name", "").lower(),
                                ) != ("googlecloudtools", "cloudcode"):
                                    raise ValueError(
                                        "Wrong extension publisher or name."
                                    )
                        except (zipfile.BadZipFile, KeyError, AttributeError) as exc:
                            raise ValueError(
                                "Invalid VS Code extension archive."
                            ) from exc
                    if verify:
                        verify(Path(tmp.name))
                    if cancelled():
                        raise ValueError("Download cancelled.")
                    os.link(tmp.name, target)
                return f"Downloaded {filename} to Downloads ({size:,} bytes).\nSHA256 {digest.hexdigest()}"
    raise ValueError("Too many redirects.")


def _launcher(app):
    import configparser

    export = flatpak_data() / "exports/share/applications" / f"{app}.desktop"
    if not export.is_file():
        raise ValueError(f"{app} is installed, but Flatpak did not export an app-menu launcher.")
    entry = configparser.ConfigParser(interpolation=None, strict=False)
    entry.read(export, encoding="utf-8")
    if not entry.has_section("Desktop Entry"):
        raise ValueError("The exported app-menu launcher is invalid.")
    desktop = entry["Desktop Entry"]
    try:
        command = shlex.split(desktop.get("Exec", ""))
    except ValueError:
        command = []
    if (
        desktop.get("Type") != "Application" or desktop.getboolean("NoDisplay", fallback=False)
        or desktop.getboolean("Hidden", fallback=False) or desktop.get("X-Flatpak") != app
        or not command or Path(command[0]).name != "flatpak"
        or "run" not in command or app not in command
    ):
        raise ValueError(f"{app} did not export a visible Flatpak launcher.")
    data_dirs = {Path(path) for path in os.environ.get("XDG_DATA_DIRS", "").split(":") if path}
    if export.parent.parent not in data_dirs:
        directory = flatpak_data().parent / "applications"
        directory.mkdir(parents=True, exist_ok=True)
        link = directory / export.name
        try:
            link.symlink_to(export)
        except FileExistsError:
            if link.resolve() != export.resolve():
                raise ValueError(f"Another launcher already uses the menu ID {app}.")
        return link
    return export


def _flathub_ref(app, cancelled):
    import configparser

    settings = configparser.ConfigParser(interpolation=None)
    settings.read(flatpak_data() / "repo/config")
    remote = 'remote "flathub"'
    if not settings.has_section(remote):
        raise ValueError("Flathub is not configured for this account.")
    if (
        settings.get(remote, "url", fallback="").rstrip("/") != "https://dl.flathub.org/repo"
        or not settings.getboolean(remote, "gpg-verify", fallback=False)
    ):
        raise ValueError("The configured Flathub remote does not use its signed official repository.")
    ref = run(
        ["flatpak", "remote-info", "--user", "--show-ref", "flathub", app],
        cancelled,
        15,
    )
    if not ref.startswith("app/" + app + "/"):
        raise ValueError("No matching Flathub app found.")
    return ref


def _installed_flatpak_runtime(ref, cancelled):
    try:
        runtime = run(["flatpak", "remote-info", "--user", "--show-runtime", "flathub", ref], cancelled, 12)
    except ValueError:
        return False
    if not re.fullmatch(r"[A-Za-z0-9._-]+/[a-z0-9_]+/[A-Za-z0-9._-]+", runtime):
        return False
    for scope in ("--user", "--system"):
        try:
            if run(["flatpak", "info", scope, "--show-ref", "runtime/" + runtime], cancelled, 8) == "runtime/" + runtime:
                return True
        except ValueError:
            continue
    return False


def install(app, cancelled):
    if not re.fullmatch(r"[A-Za-z][\w-]*(?:\.[\w-]+){2,}", app):
        raise ValueError("Invalid Flathub ID.")
    ref = _flathub_ref(app, cancelled)
    try:
        installed = run(["flatpak", "info", "--user", "--show-ref", app], cancelled, 8)
    except ValueError:
        installed = ""
    if installed != ref:
        flags = ["--no-deps", "--no-related"] if _installed_flatpak_runtime(ref, cancelled) else []
        run(
            ["flatpak", "install", "--user", "--noninteractive", *flags, "flathub", ref],
            cancelled,
            900,
        )
        if run(["flatpak", "info", "--user", "--show-ref", app], cancelled, 8) != ref:
            raise ValueError("Could not verify the installed app.")
    launcher = _launcher(app)
    return f"Installed and verified {app} in your Linux app menu.\n{launcher}"


TOOLS = {
    "shell_execute": {
        "command": "One terminal command without pipes. Diagnostics like free -h, ps -eo pid,comm,rss --sort=-rss, ls, df, du, git status, or file commands mkdir, touch, cp, mv."
    },
    "download_file": {
        "url": "Direct public HTTPS download URL. Save into Downloads without running."
    },
    "install_app": {"package": "Desktop app name or exact Flathub application ID."},
}


def execute(job, action, args):
    from agents.mission import Blocked

    if (
        action not in TOOLS
        or not isinstance(args, dict)
        or args.keys() != TOOLS[action].keys()
    ):
        raise Blocked("Please give me one command, download link or app name.")
    value = next(iter(args.values()))
    if not isinstance(value, str) or not value.strip():
        raise Blocked("Missing command, download link or app name.")

    def stopped():
        return job.cancelled or not job.updates.empty()

    if stopped():
        raise Blocked("Stopped before starting that action.")
    try:
        question = None
        if action == "shell_execute":
            argv = command_args(value)
            display = shlex.join(argv)
            if " ".join(argv) not in AUTO or tuple(argv) != tuple(
                " ".join(argv).split()
            ):
                if filtered(display) != display:
                    raise ValueError(
                        "I can't confirm commands containing sensitive values."
                    )
                question = f"Run {display} in {Path.cwd()}?"
        elif action == "download_file":
            u = checked_url(value)
            if (
                len(u.path) > 300
                or filtered(u.path) != u.path
                or not u.hostname.isascii()
            ):
                raise ValueError("Please use a shorter public download link.")
            if direct(job.goal) != (action, args):
                question = (
                    f"Download {u.path} from {u.hostname} to Downloads"
                    + (" using a link with query parameters" if u.query else "")
                    + "?"
                )
        else:
            app = app_id(value, stopped)
            question = f"Install or update {app} from Flathub for your account?"
        if question:
            job.approve(question)
        if stopped():
            raise Blocked("Stopped before running that action.")
        signature = hashlib.sha256((action + "\0" + value).encode()).hexdigest()
        if question:
            if signature in job.state.get("dispatched", []):
                raise Blocked("I stopped before repeating the previous action.")
            job.state.setdefault("dispatched", []).append(signature)
            job.state["inflight"] = action
        job.checkpoint("Running " + action.replace("_", " "))
        if action == "shell_execute":
            result = run(argv, stopped) or "Command completed with exit code zero."
        elif action == "download_file":
            import urllib3

            try:
                result = download(value, stopped)
            except urllib3.exceptions.HTTPError as exc:
                raise Blocked(
                    "The secure download failed. Check the link and connection."
                ) from exc
        else:
            result = install(app, stopped)
        job.state.pop("inflight", None)
        return result
    except (ValueError, OSError) as exc:
        raise Blocked(str(exc)) from exc
