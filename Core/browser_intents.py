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
    # 2. YOUTUBE MUSIC & PLAYBACK
    # -----------------------
    ytm_play = re.search(r'^(?:play\s+(.+)\s+on\s+(?:youtube\s+music|yt\s+music)|play\s+my\s+liked\s+songs(?:\s+on\s+youtube\s+music)?|play\s+music\s+by\s+(.+))$', lower)
    if ytm_play:
        query = next((g for g in ytm_play.groups() if g), "").strip()
        from tools.ytmusic_player import ytmusic_player
        if not query or "liked" in lower:
            return ytmusic_player.play_liked_songs()
        return ytmusic_player.play(query)

    # Media Controls
    if lower in ("pause music", "pause the song", "pause song", "pause audio"):
        from tools.ytmusic_player import ytmusic_player
        return ytmusic_player.pause()

    if lower in ("resume music", "resume song", "unpause music", "continue music"):
        from tools.ytmusic_player import ytmusic_player
        return ytmusic_player.resume()

    if lower in ("stop music", "stop the music", "stop song", "stop the song"):
        from tools.ytmusic_player import ytmusic_player
        return ytmusic_player.stop()

    if lower in ("next song", "skip song", "next track", "skip track"):
        from tools.ytmusic_player import ytmusic_player
        return ytmusic_player.next_track()

    if lower in ("previous song", "prev song", "previous track"):
        from tools.ytmusic_player import ytmusic_player
        return ytmusic_player.previous_track()

    if lower in ("what song is this", "what song is playing", "what's playing", "now playing"):
        from tools.ytmusic_player import ytmusic_player
        return ytmusic_player.now_playing()

    if lower in ("open youtube music", "launch youtube music", "go to youtube music"):
        open_url("https://music.youtube.com")
        return "Opening YouTube Music"

    # -----------------------
    # 3. YOUTUBE SEARCH & PLAYBACK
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
