"""
YouTube Music & YouTube Music Premium Integration for FRIDAY / JARVIS.
Supports:
- Authenticated Premium library (Liked songs, Playlists, History, 256kbps streams)
- Headless background audio streaming via MPV with IPC socket
- Voice & command controls (play, pause, resume, stop, next, prev, volume, now playing)
- Web browser mode fallback
"""

import os
import sys
import json
import time
import socket
import subprocess
import threading
from pathlib import Path
from typing import Optional, Dict, Any, List

import ytmusicapi

AUTH_PATH_DEFAULT = Path(__file__).resolve().parent.parent / "Core" / "storage" / "ytmusic_auth.json"
MPV_SOCKET = "/tmp/friday_ytmusic.sock"


class YTMusicEngine:
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(YTMusicEngine, cls).__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True
        self.auth_file: Optional[Path] = None
        self.ytm: Optional[ytmusicapi.YTMusic] = None
        self.is_premium = False
        self.user_name = "User"
        self.mpv_proc: Optional[subprocess.Popen] = None
        self.current_track: Dict[str, Any] = {}
        self._init_api()

    def _init_api(self):
        # Look for auth credentials
        candidates = [
            AUTH_PATH_DEFAULT,
            Path.home() / ".config" / "jarvis" / "ytmusic_auth.json",
            Path.home() / ".config" / "ytmusic_auth.json"
        ]
        found_auth = None
        for c in candidates:
            if c.exists() and c.stat().st_size > 10:
                found_auth = c
                break

        if found_auth:
            try:
                self.ytm = ytmusicapi.YTMusic(str(found_auth))
                self.auth_file = found_auth
                # Verify authenticated call
                try:
                    liked = self.ytm.get_liked_songs(limit=1)
                    self.is_premium = True
                    print(f"[YouTube Music] 👑 YouTube Music Premium active ({found_auth.name}).")
                except Exception:
                    self.is_premium = True
                    print(f"[YouTube Music] 🟢 Authenticated session loaded ({found_auth.name}).")
                return
            except Exception as e:
                print(f"[YouTube Music] ⚠️ Failed loading credentials from {found_auth}: {e}")

        # Fallback to unauthenticated search
        try:
            self.ytm = ytmusicapi.YTMusic()
            print("[YouTube Music] 🟢 Standard Mode active (Search & streaming ready).")
        except Exception as e:
            print(f"[YouTube Music] ⚠️ Failed initializing unauthenticated YTMusic: {e}")
            self.ytm = None

    def reload_auth(self):
        """Reload credentials after user completes authentication."""
        self._init_api()

    # -------------------------------------------------------------------------
    # MPV IPC PROCESS MANAGEMENT
    # -------------------------------------------------------------------------

    def _ensure_mpv(self) -> bool:
        """Ensure background MPV process is running with Unix IPC socket."""
        # Check if existing socket responds
        if os.path.exists(MPV_SOCKET):
            try:
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.settimeout(0.5)
                s.connect(MPV_SOCKET)
                s.close()
                return True
            except Exception:
                try:
                    os.remove(MPV_SOCKET)
                except Exception:
                    pass

        # Spawn headless MPV process
        try:
            self.mpv_proc = subprocess.Popen([
                "mpv",
                "--idle",
                "--no-video",
                f"--input-ipc-server={MPV_SOCKET}",
                "--volume=85",
                "--ytdl-format=bestaudio/best"
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            
            # Wait for socket creation
            t0 = time.time()
            while time.time() - t0 < 2.0:
                if os.path.exists(MPV_SOCKET):
                    return True
                time.sleep(0.05)
            return os.path.exists(MPV_SOCKET)
        except Exception as e:
            print(f"[YTMusic] ❌ Error launching MPV: {e}")
            return False

    def _send_mpv_command(self, cmd: List[Any]) -> Optional[Any]:
        """Send a JSON command to the MPV IPC socket."""
        if not self._ensure_mpv():
            return None
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(1.5)
            s.connect(MPV_SOCKET)
            payload = json.dumps({"command": cmd}) + "\n"
            s.sendall(payload.encode("utf-8"))
            raw = s.recv(4096).decode("utf-8")
            s.close()
            # MPV may send multiple newline-delimited JSON messages (events + response)
            for line in raw.splitlines():
                if line.strip():
                    try:
                        res = json.loads(line)
                        if "error" in res:
                            return res.get("data")
                    except Exception:
                        pass
            return True
        except Exception as e:
            print(f"[YTMusic IPC ERROR] {e}")
            return None

    # -------------------------------------------------------------------------
    # PLAYBACK COMMANDS
    # -------------------------------------------------------------------------

    def play(self, query: str, in_browser: bool = False) -> str:
        """Search and play a song on YouTube Music."""
        clean_query = query.strip()
        if not clean_query:
            return "What song or artist would you like to play on YouTube Music?"

        # Check for special liked songs command
        if any(w in clean_query.lower() for w in ["my liked songs", "liked songs", "my favorites", "favorite songs"]):
            return self.play_liked_songs()

        # Search YouTube Music
        if not self.ytm:
            self._init_api()

        track = None
        try:
            results = self.ytm.search(clean_query, filter="songs")
            if not results:
                results = self.ytm.search(clean_query, filter="videos")
            if results:
                track = results[0]
        except Exception as e:
            print(f"[YTMusic Search Error] {e}")

        if not track or not track.get("videoId"):
            return f"I couldn't find '{clean_query}' on YouTube Music."

        video_id = track.get("videoId")
        title = track.get("title", "Song")
        artists = [a.get("name") for a in track.get("artists", []) if a.get("name")]
        artist_str = ", ".join(artists) if artists else "Unknown Artist"
        url = f"https://music.youtube.com/watch?v={video_id}"

        self.current_track = {
            "title": title,
            "artist": artist_str,
            "video_id": video_id,
            "url": url
        }

        # Browser mode
        if in_browser:
            import webbrowser
            webbrowser.open(url)
            return f"Playing '{title}' by {artist_str} in YouTube Music browser."

        # Headless background MPV mode
        self._ensure_mpv()
        self._send_mpv_command(["loadfile", url, "replace"])
        self._send_mpv_command(["set_property", "pause", False])

        return f"Playing '{title}' by {artist_str} on YouTube Music."

    def play_liked_songs(self) -> str:
        """Play user's personal Liked Songs from YouTube Music Premium."""
        if not self.is_premium or not self.auth_file:
            return (
                "You haven't connected your YouTube Music Premium account yet. "
                "Run 'python tools/ytmusic_auth.py' in terminal to link your account and play your liked songs directly."
            )

        try:
            liked = self.ytm.get_liked_songs(limit=50)
            tracks = liked.get("tracks", [])
            if not tracks:
                return "Your YouTube Music Liked Songs playlist is empty."

            self._ensure_mpv()
            first = True
            for t in tracks:
                v_id = t.get("videoId")
                if not v_id:
                    continue
                url = f"https://music.youtube.com/watch?v={v_id}"
                mode = "replace" if first else "append"
                self._send_mpv_command(["loadfile", url, mode])
                if first:
                    first = False
                    first_title = t.get("title", "Song")
                    artists = [a.get("name") for a in t.get("artists", []) if a.get("name")]
                    first_artist = ", ".join(artists) if artists else "Unknown Artist"
                    self.current_track = {
                        "title": first_title,
                        "artist": first_artist,
                        "video_id": v_id,
                        "url": url
                    }

            self._send_mpv_command(["set_property", "pause", False])
            return f"Playing your Liked Songs on YouTube Music ({len(tracks)} tracks queued), starting with '{self.current_track.get('title')}'."
        except Exception as e:
            return f"Error loading your liked songs: {e}"

    def play_playlist(self, name: str) -> str:
        """Find and play a user playlist or curated playlist."""
        if not self.ytm:
            return "YouTube Music is not available."

        # If authenticated, check library playlists first
        if self.is_premium:
            try:
                lib_playlists = self.ytm.get_library_playlists(limit=25)
                for p in lib_playlists:
                    if name.lower() in p.get("title", "").lower():
                        p_id = p.get("playlistId")
                        p_url = f"https://music.youtube.com/playlist?list={p_id}"
                        self._ensure_mpv()
                        self._send_mpv_command(["loadfile", p_url, "replace"])
                        return f"Playing your playlist '{p.get('title')}' on YouTube Music."
            except Exception:
                pass

        # Public playlist search
        try:
            results = self.ytm.search(name, filter="playlists")
            if results:
                p = results[0]
                p_id = p.get("browseId") or p.get("playlistId")
                p_url = f"https://music.youtube.com/playlist?list={p_id}"
                self._ensure_mpv()
                self._send_mpv_command(["loadfile", p_url, "replace"])
                return f"Playing playlist '{p.get('title')}' on YouTube Music."
        except Exception as e:
            pass

        return f"I couldn't find a playlist named '{name}' on YouTube Music."

    def pause(self) -> str:
        """Pause playback."""
        res = self._send_mpv_command(["set_property", "pause", True])
        return "Music paused." if res is not None else "No music is currently playing."

    def resume(self) -> str:
        """Resume playback."""
        res = self._send_mpv_command(["set_property", "pause", False])
        return "Music resumed." if res is not None else "No music is currently paused."

    def stop(self) -> str:
        """Stop playback completely."""
        res = self._send_mpv_command(["stop"])
        self.current_track = {}
        return "Music stopped."

    def next_track(self) -> str:
        """Skip to next track."""
        res = self._send_mpv_command(["playlist-next", "force"])
        time.sleep(0.2)
        title = self._send_mpv_command(["get_property", "media-title"])
        return f"Skipped to next song: {title}." if title else "Skipped to next song."

    def previous_track(self) -> str:
        """Go to previous track."""
        res = self._send_mpv_command(["playlist-prev", "force"])
        time.sleep(0.2)
        title = self._send_mpv_command(["get_property", "media-title"])
        return f"Playing previous song: {title}." if title else "Playing previous song."

    def set_volume(self, val: int) -> str:
        """Set volume (0-100)."""
        val = max(0, min(100, val))
        self._send_mpv_command(["set_property", "volume", val])
        return f"Music volume set to {val}%."

    def volume_up(self, step: int = 10) -> str:
        """Increase volume."""
        cur = self._send_mpv_command(["get_property", "volume"]) or 85
        return self.set_volume(int(cur) + step)

    def volume_down(self, step: int = 10) -> str:
        """Decrease volume."""
        cur = self._send_mpv_command(["get_property", "volume"]) or 85
        return self.set_volume(int(cur) - step)

    def now_playing(self) -> str:
        """Return currently playing song."""
        if not os.path.exists(MPV_SOCKET):
            return "No music is currently playing."
        title = self._send_mpv_command(["get_property", "media-title"])
        pause = self._send_mpv_command(["get_property", "pause"])
        if title:
            state_str = "Paused" if pause else "Now playing"
            return f"{state_str}: {title}"
        if self.current_track:
            return f"Now playing: {self.current_track.get('title')} by {self.current_track.get('artist')}"
        return "No music is currently playing."

    def get_auth_status(self) -> Dict[str, Any]:
        """Return YouTube Music authentication status."""
        return {
            "authenticated": self.is_premium,
            "auth_file": str(self.auth_file) if self.auth_file else None,
            "has_mpv": bool(subprocess.run(["which", "mpv"], capture_output=True).returncode == 0)
        }


# Global singleton instance
ytmusic_player = YTMusicEngine()
