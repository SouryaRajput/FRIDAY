import re
from Core.browser_control import open_url, google_search, youtube_search

COMMON_WEB_TLDS = (".com", ".org", ".net", ".io", ".in", ".co", ".app", ".dev", ".ai", ".tv", ".edu", ".gov", ".me")

def handle_browser_command(text: str):
    clean = text.strip()
    lower = clean.lower()

    # -----------------------
    # 1. GOOGLE SEARCH
    # -----------------------
    google_match = re.search(r'^(?:search\s+google\s+for|google\s+search\s+for|google\s+search|google)\s+(.+)$', lower)
    if google_match:
        query = google_match.group(1).strip()
        if query:
            google_search(query)
            return f"Searching Google for {query}"

    # -----------------------
    # 2. YOUTUBE SEARCH & PLAYBACK
    # -----------------------
    yt_play = re.search(r'^(?:play\s+(.+)\s+on\s+youtube|search\s+youtube\s+for\s+(.+)|youtube\s+search\s+(.+))$', lower)
    if yt_play:
        query = next(g for g in yt_play.groups() if g).strip()
        if query:
            youtube_search(query)
            return f"Playing {query} on YouTube"

    if lower in ("open youtube", "launch youtube", "go to youtube"):
        open_url("https://www.youtube.com")
        return "Opening YouTube"

    # -----------------------
    # 3. DIRECT URL / DOMAIN (e.g. "open youtube.com", "go to reddit.com", "open https://...")
    # -----------------------
    url_match = re.search(r'^(?:open|go\s+to|visit|browse\s+to|navigate\s+to)\s+(?:https?:\/\/)?([a-zA-Z0-9\-]+(?:\.[a-zA-Z0-9\-]+)+(?:\/[^\s]*)?)$', lower)
    if url_match:
        domain_or_path = url_match.group(1).strip()
        target_url = domain_or_path if domain_or_path.startswith("http://") or domain_or_path.startswith("https://") else f"https://{domain_or_path}"
        open_url(target_url)
        return f"Opening {domain_or_path}"

    # -----------------------
    # 4. EXPLICIT WEBSITE TARGET (e.g. "open the website reddit", "open website discord")
    # -----------------------
    site_match = re.search(r'^(?:open|go\s+to|visit|browse\s+to)\s+(?:the\s+)?(?:website|site|webpage)\s+([a-zA-Z0-9_\-\. ]+)$', lower)
    if site_match:
        site_name = site_match.group(1).strip()
        if site_name:
            try:
                from Core.system_control import resolve_web_url
                resolved = resolve_web_url(site_name)
                open_url(resolved)
                return f"Opening {site_name.title()}"
            except Exception as e:
                print(f"[BROWSER INTENT ERROR] {e}")
                target_url = f"https://www.{site_name}.com"
                open_url(target_url)
                return f"Opening {site_name.title()}"

    return None
