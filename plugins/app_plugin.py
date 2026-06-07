import re
import webbrowser
from typing import Optional, Dict, Any
from plugins.base import FastCommandPlugin


class AppLauncherPlugin(FastCommandPlugin):
    """
    Handles ONLY explicit "open <app/website>" commands.
    
    Correctly handles:
      "open discord"          → opens Discord app or discord.com
      "open youtube"          → opens youtube.com
      "open discord on web"   → opens discord.com
      "can you open reddit"   → opens reddit.com
      "please launch chrome"  → opens Chrome app
      
    Correctly IGNORES (passes to agentic system):
      "click the open discord button on screen"  → vision/action task
      "open youtube and search for X"            → multi-step web task
      "close discord"                            → not an open command
      "what is discord"                          → not an open command
    """
    
    # Action verbs that indicate the user wants to DO something else,
    # not open an app. If any of these appear as the primary verb
    # (before "open"), "open" is just a modifier, not the intent.
    NON_OPEN_VERBS = {
        "click", "press", "tap", "type", "scroll", "drag", "drop",
        "close", "minimize", "maximize", "resize", "move", "select",
        "find", "search", "download", "extract", "copy", "paste",
        "delete", "remove", "install", "uninstall", "read", "analyze",
        "check", "watch", "play", "show", "hide",
    }
    
    # Words that, when appearing after the app name, are noise to strip
    TRAILING_NOISE = [
        "on the web", "on web", "in browser", "in the browser",
        "in chrome", "in safari", "in firefox", "website",
        "please", "for me", "right now", "now",
    ]
    
    # Conversational prefixes to strip before parsing
    PREFIXES = [
        "can you", "could you", "would you", "please",
        "just", "hey", "orion", "hey orion",
    ]
    
    def handle(self, text: str) -> Optional[Dict[str, Any]]:
        text = text.strip().lower()
        
        # ─── STEP 1: Reject if "open"/"launch" isn't even present ───
        if "open " not in text and "launch " not in text:
            return None
        
        # ─── STEP 2: Reject multi-step commands (handled by web interceptor) ───
        if " and " in text:
            return None
        
        # ─── STEP 3: Find the primary verb of the sentence ───
        # Strip conversational prefixes to find the real verb
        stripped = text
        for prefix in self.PREFIXES:
            if stripped.startswith(prefix + " "):
                stripped = stripped[len(prefix):].strip()
        
        # The first word of the stripped text is the primary verb
        primary_verb = stripped.split()[0] if stripped.split() else ""
        
        # If the primary verb is NOT open/launch, then "open" is just
        # a word in the sentence (e.g. "click the open button")
        if primary_verb not in ("open", "launch"):
            return None
        
        # ─── STEP 4: Extract the app/website name ───
        # Remove the verb itself
        after_verb = stripped.split(" ", 1)[1] if " " in stripped else ""
        if not after_verb:
            return None
        
        # Remove trailing noise phrases (order matters: longest first)
        app_name = after_verb
        for noise in sorted(self.TRAILING_NOISE, key=len, reverse=True):
            app_name = app_name.replace(noise, "")
        
        # Clean up whitespace and punctuation
        app_name = app_name.strip().rstrip(".!?,;:")
        
        if not app_name:
            return None
        
        # ─── STEP 5: Try opening as a local macOS app ───
        from Core.system_control import open_app
        if open_app(app_name):
            return {"action": "reply", "reply": f"Opening {app_name}."}
        
        # ─── STEP 6: Open as a website ───
        # Build a clean domain: "you tube" → "youtube", strip spaces
        domain = app_name.replace(" ", "")
        
        # If it already has a TLD, use it directly
        if "." in domain:
            url = f"https://{domain}"
        else:
            url = f"https://{domain}.com"
        
        webbrowser.open(url)
        return {"action": "reply", "reply": f"Opening {domain} on the web."}
