import re
import webbrowser
from typing import Optional, Dict, Any, List
from plugins.base import FastCommandPlugin
from Core.system_control import parse_open_targets, open_multiple_dynamic


class AppLauncherPlugin(FastCommandPlugin):
    """
    Handles explicit "open <app/website>" commands dynamically.
    
    Correctly handles:
      "open discord"                 → opens Discord app or discord.com
      "open netflix"                 → opens netflix.com dynamically
      "open netflix and chrome"      → opens Netflix on web and Google Chrome app
      "open discord on web"          → opens discord.com
      "can you open reddit"          → opens reddit.com
      "please launch chrome"         → opens Chrome app
      
    Correctly IGNORES (passes to agentic / web action system):
      "click the open discord button on screen"  → vision/action task
      "open youtube and search for X"            → multi-step web task
      "close discord"                            → not an open command
      "what is discord"                          → not an open command
    """
    
    # Action verbs that indicate the user wants to DO something else,
    # not just open an app. If any of these appear after "and",
    # this is a multi-step workflow.
    NON_OPEN_VERBS = {
        "click", "press", "tap", "type", "scroll", "drag", "drop",
        "close", "minimize", "maximize", "resize", "move", "select",
        "find", "search", "download", "extract", "copy", "paste",
        "delete", "remove", "install", "uninstall", "read", "analyze",
        "check", "watch", "play", "show", "hide", "summarize", "post",
    }
    
    PREFIXES = [
        "can you", "could you", "would you", "please",
        "just", "hey", "friday", "hey friday", "orion", "hey orion", "jarvis", "hey jarvis", "first",
    ]
    
    def handle(self, text: str) -> Optional[Dict[str, Any]]:
        text = text.strip().lower()
        
        # ─── STEP 1: Reject if "open"/"launch" isn't present ───
        if "open " not in text and "launch " not in text:
            return None
        
        # ─── STEP 2: Reject multi-step action workflows (e.g. 'open X and search Y') ───
        if " and " in text:
            after_and = text.split(" and ", 1)[1].strip()
            first_word_after_and = after_and.split()[0] if after_and.split() else ""
            if first_word_after_and in self.NON_OPEN_VERBS or any(w in after_and for w in ["search for", "click", "download", "play "]):
                return None
        
        # ─── STEP 3: Find the primary verb of the sentence ───
        stripped = text
        for prefix in self.PREFIXES:
            if stripped.startswith(prefix + " "):
                stripped = stripped[len(prefix):].strip()
        
        primary_verb = stripped.split()[0] if stripped.split() else ""
        if primary_verb not in ("open", "launch"):
            return None
        
        # ─── STEP 4: Parse targets dynamically ───
        targets = parse_open_targets(text)
        if not targets:
            return None
        
        # ─── STEP 5: Launch targets dynamically (local app or web service) ───
        results = open_multiple_dynamic(targets)
        opened = []
        for r in results:
            if r["success"]:
                if r["kind"] == "app":
                    opened.append(r["detail"])
                else:
                    opened.append(r["target"].title())
        
        if not opened:
            return None
        
        if len(opened) == 1:
            reply = f"Opening {opened[0]}."
        elif len(opened) == 2:
            reply = f"Opening {opened[0]} and {opened[1]}."
        else:
            reply = f"Opening {', '.join(opened[:-1])}, and {opened[-1]}."
        
        return {"action": "reply", "reply": reply}
