"""Discover and register Linux AppImages from GitHub release metadata."""

import configparser
import hashlib
import os
import platform
import re
import shlex
import shutil
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlencode

from Core import workstation as ws

API = "https://api.github.com"


def normalize(name):
    return re.sub(r"[^a-z0-9]", "", name.casefold())


def discover(name, cancelled, *, repository=None):
    from Core.packages import Package, REPOSITORY, metadata

    arch = {"x86_64": "x86_64|amd64|x64", "aarch64": "aarch64|arm64"}.get(platform.machine())
    if platform.system() != "Linux" or not arch:
        return []
    if repository:
        candidates = [repository]
    else:
        query = urlencode({"q": f"{normalize(name)} in:name archived:false", "sort": "stars", "per_page": 12})
        rows = metadata(f"{API}/search/repositories?{query}").json()["items"]
        candidates = [
            row["full_name"] for row in rows
            if normalize(row["name"]) == normalize(name) and not row.get("fork")
        ][:6]

    matches = []
    for repo in dict.fromkeys(candidates):
        if cancelled():
            break
        if not re.fullmatch(REPOSITORY, repo):
            continue
        try:
            release = metadata(f"{API}/repos/{repo}/releases/latest").json()
        except ValueError:
            continue
        if release.get("draft") or release.get("prerelease"):
            continue
        assets = []
        for asset in release.get("assets", []):
            filename = asset.get("name", "")
            digest = asset.get("digest") or ""
            url = asset.get("browser_download_url", "")
            size = asset.get("size")
            if not (
                re.fullmatch(r"[\w][\w .()+-]{0,180}", filename)
                and filename.lower().endswith(".appimage")
                and re.search(rf"(?:^|[._ -])(?:{arch})(?=[._ -])", filename, re.I)
                and re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
                and type(size) is int and size > 0
            ):
                continue
            try:
                parsed = ws.checked_url(url)
            except ValueError:
                continue
            prefix = f"/{repo}/releases/download/"
            if (
                parsed.hostname == "github.com"
                and unquote(parsed.path).casefold().startswith(prefix.casefold())
                and unquote(parsed.path.rsplit("/", 1)[-1]) == filename
                and not parsed.query
            ):
                assets.append(Package(
                    f"GitHub repository {repo}", repo.split("/")[-1], url,
                    digest.removeprefix("sha256:"), size, filename, repo,
                ))
        if len(assets) == 1:
            matches.extend(assets)
    return matches


def verified_binary(path, package):
    if not path.is_file() or path.is_symlink() or path.stat().st_size != package.size:
        return False
    with path.open("rb") as binary:
        header = binary.read(11)
        if header[:4] != b"\x7fELF" or header[8:11] != b"AI\x02":
            return False
        binary.seek(0)
        return hashlib.file_digest(binary, "sha256").hexdigest() == package.checksum


def existing_launcher(launchers, package):
    for launcher in launchers.glob("*.desktop"):
        config = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            if launcher.stat().st_size > 64 * 1024:
                continue
            config.read(launcher, encoding="utf-8")
            entry = config["Desktop Entry"]
            if (
                normalize(entry.get("Name", "")) != normalize(package.name)
                or entry.get("Type") != "Application"
                or entry.getboolean("Hidden", False)
                or entry.getboolean("NoDisplay", False)
                or entry.get("OnlyShowIn")
                or entry.get("NotShowIn")
            ):
                continue
            argv = shlex.split(entry["Exec"])
            if len(argv) != 1 and argv[1:] != ["--appimage-extract-and-run"]:
                continue
            binary = Path(argv[0])
            if binary.is_absolute() and os.access(binary, os.X_OK) and verified_binary(binary, package):
                return launcher
        except (OSError, ValueError, configparser.Error, KeyError, IndexError):
            continue


def install(package, cancelled):
    data_home = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share")
    launchers = data_home / "applications"
    if cancelled():
        raise ValueError("App installation stopped.")
    if launcher := existing_launcher(launchers, package):
        return f"{package.name} is already in your Linux app menu and matches the GitHub release.\n{launcher}"

    owner, repo = package.repository.lower().split("/")
    launcher = launchers / f"friday.github.{owner}.{repo}.desktop"
    folder = data_home / "friday/appimages" / owner / repo / package.checksum
    target = folder / package.filename
    if launcher.exists() or launcher.is_symlink():
        raise ValueError(f"An existing launcher for {package.repository} needs review before replacement.")
    # Keep the generated Exec value literal under the desktop-entry and Exec parsers.
    if not re.fullmatch(r"[\w/ .()+-]+", str(target)) or not target.is_absolute():
        raise ValueError("The app menu needs a supported absolute data path.")
    folder.mkdir(parents=True, exist_ok=True)
    launchers.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=folder) as staging:
        if not verified_binary(target, package):
            source = Path.home() / "Downloads" / package.filename
            if not verified_binary(source, package):
                ws.download(package.url, cancelled, filename=package.filename, checksum=package.checksum,
                            expected_size=package.size, folder=Path(staging))
                source = Path(staging) / package.filename
            if not verified_binary(source, package) or cancelled():
                raise ValueError("The verified AppImage could not be installed.")
            candidate = Path(staging) / "verified.AppImage"
            with source.open("rb") as src, candidate.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            if not verified_binary(candidate, package) or cancelled():
                raise ValueError("The AppImage changed before installation.")
            candidate.chmod(0o755)
            try:
                os.link(candidate, target)
            except FileExistsError:
                if not verified_binary(target, package) or not os.access(target, os.X_OK):
                    raise

        if cancelled() or not os.access(target, os.X_OK):
            raise ValueError("The launcher could not be installed.")
        content = (
            f'[Desktop Entry]\nType=Application\nName={package.name}\n'
            f'Exec="{target}" --appimage-extract-and-run\nIcon=application-x-executable\nTerminal=false\n'
        )
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=launchers) as entry:
            entry.write(content)
            entry.flush()
            os.link(entry.name, launcher)
        if existing_launcher(launchers, package) is None:
            launcher.unlink()
            raise ValueError("The desktop entry could not be verified.")
    return f"Installed and verified {package.name} in your Linux app menu.\n{launcher}"
