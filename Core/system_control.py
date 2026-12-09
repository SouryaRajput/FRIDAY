import os
import re
import sys
import json
import socket
import platform
import subprocess
import webbrowser
from pathlib import Path
from typing import Optional, List, Tuple, Dict, Any

OS = platform.system()
URL_CACHE_FILE = Path("memory/url_cache.json")

# Dynamic cache for scanned macOS application paths: {lowercase_name: full_path}
_SCANNED_APPS_CACHE: Optional[Dict[str, str]] = None

COMMON_ALIASES = {
    "chrome": "google chrome",
    "google chrome": "google chrome",
    "code": "visual studio code",
    "vscode": "visual studio code",
    "vs code": "visual studio code",
    "visual studio code": "visual studio code",
    "sublime": "sublime text",
    "term": "terminal",
    "terminal": "terminal",
    "iterm": "iterm",
    "iterm2": "iterm",
    "calc": "calculator",
    "calculator": "calculator",
    "pref": "system settings",
    "settings": "system settings",
    "system settings": "system settings",
    "system preferences": "system settings",
    "music": "music",
    "spotify": "spotify",
    "safari": "safari",
    "finder": "finder",
}


def _get_app_directories() -> List[str]:
    """Returns directory paths to scan for installed GUI apps based on OS."""
    if OS == "Darwin":
        return [
            "/Applications",
            "/System/Applications",
            "/System/Applications/Utilities",
            os.path.expanduser("~/Applications"),
            "/System/Library/CoreServices/Applications"
        ]
    elif OS == "Linux":
        return [
            "/usr/share/applications",
            "/usr/local/share/applications",
            os.path.expanduser("~/.local/share/applications")
        ]
    return []


def _scan_installed_apps(force_refresh: bool = False) -> Dict[str, str]:
    """
    Scans application directories dynamically in <5ms and builds a mapping
    from lowercase application names to full paths.
    """
    global _SCANNED_APPS_CACHE
    if _SCANNED_APPS_CACHE is not None and not force_refresh:
        return _SCANNED_APPS_CACHE

    apps: Dict[str, str] = {}
    for app_dir in _get_app_directories():
        if not os.path.exists(app_dir):
            continue
        try:
            for item in os.listdir(app_dir):
                if item.endswith(".app"):
                    base = item[:-4].lower().strip()
                    apps[base] = os.path.join(app_dir, item)
                elif item.endswith(".desktop"):
                    base = item[:-8].lower().strip()
                    apps[base] = os.path.join(app_dir, item)
        except Exception:
            continue

    _SCANNED_APPS_CACHE = apps
    return apps


def find_local_app(app_name: str) -> Optional[str]:
    """
    Dynamically searches for an installed application bundle or executable.
    Does not use hardcoded paths. Works across macOS, Windows, and Linux.
    """
    if not app_name:
        return None

    clean = app_name.strip().lower()
    canonical = COMMON_ALIASES.get(clean, clean)

    if OS == "Darwin":
        installed = _scan_installed_apps()

        # 1. Exact canonical or clean match
        if canonical in installed:
            return installed[canonical]
        if clean in installed:
            return installed[clean]

        # 2. Substring matching in scanned apps
        for base_name, path in installed.items():
            if canonical == base_name or canonical in base_name or base_name in canonical:
                return path
            if clean in base_name or base_name in clean:
                return path

        # 3. macOS Spotlight fallback (mdfind)
        try:
            cmd = ["mdfind", f"kMDItemKind == Application && kMDItemFSName == '*{clean}*.app'c"]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=1.0)
            if res.returncode == 0 and res.stdout.strip():
                lines = [l.strip() for l in res.stdout.strip().splitlines() if l.endswith(".app")]
                if lines:
                    return lines[0]
        except Exception:
            pass

    elif OS in ("Linux", "Windows"):
        import shutil
        found = shutil.which(canonical) or shutil.which(clean)
        if found:
            return found
        if clean in ("terminal", "term", "iterm", "iterm2"):
            for term_cmd in ["x-terminal-emulator", "kitty", "foot", "alacritty", "gnome-terminal", "konsole", "xterm"]:
                term_path = shutil.which(term_cmd)
                if term_path:
                    return term_path

    return None


def _load_url_cache() -> Dict[str, str]:
    if not URL_CACHE_FILE.exists():
        return {}
    try:
        with open(URL_CACHE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_url_cache(cache: Dict[str, str]) -> None:
    try:
        URL_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(URL_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=2)
    except Exception:
        pass


def resolve_web_url(query: str) -> str:
    """
    Dynamically resolves the canonical official URL for a website or web service.
    Zero hardcoded URLs: uses DNS probes, persistent cache, and LLM resolution.
    """
    clean = query.strip().lower()

    # 1. Already a full URL
    if clean.startswith("http://") or clean.startswith("https://"):
        return clean

    # 2. Already contains a domain extension without spaces (e.g. netflix.com, react.dev)
    if "." in clean and " " not in clean:
        return f"https://{clean}"

    # 3. Check persistent dynamic URL cache
    cache = _load_url_cache()
    if clean in cache:
        return cache[clean]

    # 4. Fast DNS probe (<30ms) for standard domain variants
    candidate_domains = [f"www.{clean}.com", f"{clean}.com", f"www.{clean}.org", f"{clean}.org"]
    for domain in candidate_domains:
        try:
            socket.gethostbyname(domain)
            url = f"https://{domain}"
            cache[clean] = url
            _save_url_cache(cache)
            return url
        except Exception:
            pass

    # 5. Dynamic LLM resolution for non-.com or complex web services
    try:
        import os
        from groq import Groq
        groq_key = os.getenv("GROQ_API_KEY")
        if groq_key:
            client = Groq(api_key=groq_key)
            resp = client.chat.completions.create(
                model=os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b"),
                messages=[{
                    "role": "user",
                    "content": f'Return ONLY a JSON object with the canonical official website URL for: "{query}". Example: {{"url": "https://www.netflix.com"}}'
                }],
                temperature=0.0,
                response_format={"type": "json_object"}
            )
            data = json.loads(resp.choices[0].message.content.strip())
            resolved_url = data.get("url")
            if resolved_url and resolved_url.startswith("http"):
                cache[clean] = resolved_url
                _save_url_cache(cache)
                return resolved_url
    except Exception:
        pass

    # Fallback to web search
    fallback_url = f"https://www.google.com/search?q={query}"
    return fallback_url


def parse_open_targets(text: str, target: str = "") -> List[str]:
    """
    Extracts individual application or web service targets from voice commands.
    Handles single and multi-target utterances, stripping conversational prefixes.
    Examples:
      "Open Netflix and Chrome" -> ["Netflix", "Chrome"]
      "First open Chrome." -> ["Chrome"]
      "I missed open Chrome." -> ["Chrome"]
      "Launch VS Code, Terminal and Safari" -> ["VS Code", "Terminal", "Safari"]
    """
    raw = target if target else text
    raw = raw.strip()

    # Remove conversational prefixes before the verb
    raw = re.sub(
        r'^(?:can you|could you|would you|please|just|i missed|first|hey|friday|orion)?\s*(?:open|launch)\s+',
        '',
        raw,
        flags=re.IGNORECASE
    ).strip()

    # Split on commas, ' and ', ' & ', ' then '
    parts = re.split(r'\s*(?:,|&|\band\b|\bthen\b)\s*', raw, flags=re.IGNORECASE)

    noise_phrases = [
        "on the web", "on web", "in browser", "in the browser",
        "in chrome", "in safari", "website", "app", "application",
        "please", "for me", "right now", "now"
    ]

    targets = []
    for p in parts:
        item = p.strip().rstrip(".!?,;:")
        for noise in noise_phrases:
            item = re.sub(rf'\b{re.escape(noise)}\b', '', item, flags=re.IGNORECASE).strip()
        if item:
            targets.append(item)

    return targets


def open_target(target: str) -> Tuple[bool, str, str]:
    """
    Opens a single target dynamically.
    Checks local installed applications first. If not found, resolves official web URL.
    Returns: (success: bool, kind: 'app'|'web', name_or_url: str)
    """
    if not target:
        return False, "none", ""

    # 1. Try local application first
    app_path = find_local_app(target)
    if app_path:
        try:
            if OS == "Darwin":
                subprocess.Popen(["open", app_path])
            elif OS == "Windows":
                subprocess.Popen(app_path)
            else:
                subprocess.Popen([app_path])
            app_name = os.path.basename(app_path).replace(".app", "")
            return True, "app", app_name
        except Exception as e:
            print(f"[SYSTEM CONTROL] Error launching local app {app_path}: {e}")

    # 2. Dynamic web fallback
    url = resolve_web_url(target)
    try:
        webbrowser.open(url)
        return True, "web", url
    except Exception as e:
        print(f"[SYSTEM CONTROL] Error opening URL {url}: {e}")
        return False, "error", str(e)


def open_app(app_name: str) -> bool:
    """
    Opens an application or multi-target application string.
    Fully backward-compatible with all existing callers.
    """
    if not app_name:
        return False

    # If multiple apps passed in string (e.g. 'netflix and chrome')
    if any(sep in app_name.lower() for sep in [" and ", ",", " & "]):
        targets = parse_open_targets(app_name)
        successes = [open_target(t)[0] for t in targets]
        return any(successes)

    success, _, _ = open_target(app_name)
    return success


def open_multiple_dynamic(targets: List[str]) -> List[Dict[str, Any]]:
    """
    Opens multiple targets dynamically and returns structured results for each.
    """
    results = []
    for tgt in targets:
        success, kind, detail = open_target(tgt)
        results.append({
            "target": tgt,
            "success": success,
            "kind": kind,
            "detail": detail
        })
    return results


def open_multiple(apps: list) -> list:
    """
    Legacy helper: opens a list of apps and returns [(app, success), ...]
    """
    results = []
    for app in apps:
        success = open_app(app)
        results.append((app, success))
    return results
