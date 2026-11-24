#!/usr/bin/env python3
"""
Interactive YouTube Music Premium Authentication Setup for FRIDAY / JARVIS.
Generates and validates credentials in Core/storage/ytmusic_auth.json.
"""

import os
import sys
import json
import time
from pathlib import Path

AUTH_FILE = Path(__file__).resolve().parent.parent / "Core" / "storage" / "ytmusic_auth.json"
AUTH_FILE.parent.mkdir(parents=True, exist_ok=True)


def print_banner():
    print("=" * 65)
    print(" 🎵 FRIDAY — YouTube Music Premium Setup Wizard")
    print("=" * 65)
    print("Connect your YouTube Music Premium account to enable:")
    print("  • Play your personal Liked Songs & custom playlists")
    print("  • Ad-free, high-quality audio streaming")
    print("  • Personalized history and recommendations")
    print("=" * 65)


def method_browser_headers():
    print("\n📋 Step-by-Step Instructions (Fastest & 100% Reliable):")
    print("1. Open Firefox, Brave, or Chrome.")
    print("2. Go to https://music.youtube.com and make sure you are LOGGED IN.")
    print("3. Press F12 (or right-click anywhere -> Inspect) to open Developer Tools.")
    print("4. Go to the 'Network' tab.")
    print("5. In the filter box, type: browse")
    print("6. Click on any playlist or song in YouTube Music, then click on the 'browse' network request.")
    print("7. Look at the 'Request Headers' section.")
    print("8. Right-click the request or headers -> 'Copy' -> 'Copy Request Headers'.")
    print("-----------------------------------------------------------------")
    print("Now PASTE the copied request headers below.")
    print("(Press Ctrl+D on Linux/macOS or Enter on an empty line twice when done):")
    print("-----------------------------------------------------------------")

    lines = []
    try:
        while True:
            line = input()
            lines.append(line)
    except EOFError:
        pass
    except KeyboardInterrupt:
        print("\nSetup cancelled.")
        return False

    raw_headers = "\n".join(lines).strip()
    if not raw_headers:
        print("❌ No headers provided. Setup aborted.")
        return False

    import ytmusicapi
    try:
        ytmusicapi.setup(filepath=str(AUTH_FILE), headers_raw=raw_headers)
        print("\n✅ Parsed headers successfully!")
        return verify_auth(AUTH_FILE)
    except Exception as e:
        print(f"\n❌ Error parsing headers: {e}")
        print("Tip: Make sure you copied the 'Request Headers' from a request made to music.youtube.com while logged in.")
        return False


def method_cookie_direct():
    print("\n🍪 Paste Cookie String Directly:")
    print("If you prefer, just paste your 'cookie:' header line from music.youtube.com:")
    try:
        cookie_val = input("Cookie: ").strip()
        authuser_val = input("x-goog-authuser (default 0): ").strip() or "0"
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
        return False

    if not cookie_val:
        print("❌ No cookie provided.")
        return False

    raw = f"cookie: {cookie_val}\nx-goog-authuser: {authuser_val}\naccept: */*\nuser-agent: Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
    import ytmusicapi
    try:
        ytmusicapi.setup(filepath=str(AUTH_FILE), headers_raw=raw)
        return verify_auth(AUTH_FILE)
    except Exception as e:
        print(f"❌ Error setting up cookie: {e}")
        return False


def verify_auth(filepath: Path) -> bool:
    print("\n🔍 Verifying YouTube Music Premium connection...")
    import ytmusicapi
    try:
        ytm = ytmusicapi.YTMusic(str(filepath))
        # Test library access
        liked = ytm.get_liked_songs(limit=5)
        count = len(liked.get("tracks", []))
        print("🎉 SUCCESS! Connected to your YouTube Music account!")
        print(f"   • Liked Songs verified: {count}+ tracks accessible")
        
        # Test playlists
        try:
            playlists = ytm.get_library_playlists(limit=5)
            print(f"   • Playlists verified: {len(playlists)} accessible")
        except Exception:
            pass

        print(f"\n📁 Credentials saved to: {filepath}")
        print("Voice commands now available:")
        print("  • 'Friday, play my liked songs on youtube music'")
        print("  • 'Friday, play <song name> on youtube music'")
        print("  • 'Friday, pause music' / 'next song' / 'volume 80'")
        
        # Hot-reload running player engine if loaded
        try:
            from tools.ytmusic_player import ytmusic_player
            ytmusic_player.reload_auth()
        except Exception:
            pass

        return True
    except Exception as e:
        print(f"❌ Verification failed: {e}")
        print("The headers or cookies may have expired or lacked authorization. Please try copying fresh headers.")
        return False


def main():
    print_banner()

    # Check if already authenticated
    if AUTH_FILE.exists() and AUTH_FILE.stat().st_size > 10:
        print(f"Found existing credentials at: {AUTH_FILE}")
        choice = input("Do you want to re-authenticate or verify existing? [v: verify, r: re-authenticate, q: quit]: ").strip().lower()
        if choice == "v":
            if verify_auth(AUTH_FILE):
                return
        elif choice == "q":
            return

    print("\nChoose setup method:")
    print("  [1] Paste Request Headers from browser (Recommended - Works with all Google accounts)")
    print("  [2] Paste Cookie header directly")
    print("  [3] Test unauthenticated public playback only")
    print("  [q] Quit")

    try:
        opt = input("\nSelect option (1/2/3/q): ").strip().lower()
        if opt == "1":
            method_browser_headers()
        elif opt == "2":
            method_cookie_direct()
        elif opt == "3":
            print("\nPublic playback is already enabled! You can ask FRIDAY to play any public song without login.")
        else:
            print("Exiting.")
    except (KeyboardInterrupt, EOFError):
        print("\nExiting.")


if __name__ == "__main__":
    main()
