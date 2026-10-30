"""
Tier 0 In-Process Fast Intent Classifier
Executes in under 10 ms on CPU without network calls.
Distinguishes between Fast Questions/Conversations and Complex Engineering/Agent Tasks.
"""

import re
import time
from typing import Dict, Any, Tuple, Optional


class FastIntentClassifier:
    """
    Syntactic and semantic classifier for ultrafast intent triage.
    """

    # Multi-step or engineering action indicators
    COMPLEX_INDICATORS = [
        r'\b(inspect|audit|analyze|investigate)\b.*\b(page|ui|code|project|workspace|app|defect|bug)\b',
        r'\b(direct|instruct|guide)\b.*\b(coding agent|agent|developer|vscode|vs code|antigravity)\b',
        r'\b(refactor|rewrite|rearchitect|implement|build)\b.*\b(system|feature|module|endpoint|frontend|backend)\b',
        r'\b(read|execute|achieve|follow)\b.*\b(prd|spec|requirements|design doc)\b',
        r'\b(antigravity|cursor|windsurf)\b',
        r'\b(compare|benchmark)\b.*\b(with|against|competitor|alternative)\b',
        r'\bfind clients\b|\bclient hunter\b|\blead gen\b|\bprospects\b',
        r'\bdeep research\b|\bresearch deeply\b',
        r'\band then\b.*\b(fix|update|change|push|deploy|run)\b',
        r'\b(deploy|migration|database schema|dns record)\b',
    ]

    # Lightweight single-action indicators
    LIGHTWEIGHT_ACTIONS = [
        (r'^(open|launch)\s+([a-zA-Z0-9_\-\. ]+)$', 'open_app'),
        (r'^(close|quit)\s+([a-zA-Z0-9_\- ]+)$', 'close_app'),
        (r'\b(what time is it|current time|what is the date|today\'s date)\b', 'time_query'),
        (r'\b(weather in|temperature in|forecast)\b', 'weather_query'),
        (r'^(mute|unmute|stop speaking|quiet|shut up|pause speech)$', 'speech_control'),
    ]

    # Web search and live retrieval indicators
    WEB_SEARCH_INDICATORS = [
        r'\b(from the web|on the web|search the web|search online|check online|look up online|find on the web|search the internet|browse the web)\b',
        r'\b(where (?:can i|to) (?:watch|stream|find|download|buy))\b',
        r'\b(what(?:\'s| is) the (?:latest|current|live) (?:news|score|update|price))\b',
        r'^search (?:the web |online |the internet )?for\b',
        r'^find me\b.*\b(from the web|on the web|online|on internet)\b',
        r'\b(who won|latest news on|current price of|who is the current)\b',
    ]

    # Web navigation indicators (URLs, domains, search engine shortcuts)
    WEB_NAVIGATION_INDICATORS = [
        (r'^(?:open|go to|visit|browse to)\s+((?:https?:\/\/)?[a-zA-Z0-9\-]+(?:\.[a-zA-Z0-9\-]+)+(?:\/[^\s]*)?)$', 'open_url'),
        (r'^(?:open|go to|visit|browse to)\s+(?:the\s+)?(?:website|site|webpage)\s+([a-zA-Z0-9_\-\. ]+)$', 'open_site'),
        (r'^(?:search\s+google\s+for|google\s+search\s+for|google)\s+(.+)$', 'google_search'),
        (r'^(?:search\s+youtube\s+for|play\s+(.+)\s+on\s+youtube)$', 'youtube_search'),
    ]

    # Common greetings and casual conversation
    CASUAL_GREETINGS = [
        r'^(hi|hello|hey|good morning|good afternoon|good evening|howdy|sup)\b',
        r'^(how are you|how is it going|what\'s up|how you doing)\b',
        r'^(thank you|thanks|bye|goodbye|see you|good night)\b',
    ]

    # Standard informational questions (Mode 1 Fast Path)
    QUESTION_STARTERS = [
        r'^(what|who|when|where|why|how|which|whose|whom)\b',
        r'^(can you explain|tell me about|define|meaning of|what is|what are)\b',
        r'^(do you know|is it true that|calculate|summarize)\b',
    ]

    COMMON_WEB_TLDS = {".com", ".org", ".net", ".io", ".in", ".co", ".app", ".dev", ".ai", ".tv", ".edu", ".gov", ".me"}

    def classify(self, text: str, context: Optional[list] = None) -> Dict[str, Any]:
        """
        Classifies user utterance into category, mode, task_spec, and confidence score.
        """
        t0 = time.perf_counter()
        clean = text.strip()
        lower = clean.lower()
        words = lower.split()

        # 1. Check for Complex Engineering / Multi-step Tasks
        for pattern in self.COMPLEX_INDICATORS:
            if re.search(pattern, lower, re.IGNORECASE):
                # Extract workspace or project if mentioned
                workspace = None
                # Prioritize inspect/audit/in <Target>
                ws_match = re.search(r'\b(?:inspect|audit|analyze|investigate|project|repo|workspace)\s+([A-Za-z0-9_\-]+)\b', clean, re.IGNORECASE)
                if ws_match:
                    workspace = ws_match.group(1)
                else:
                    ws_match = re.search(r'\b(?:of|for)\s+([A-Za-z0-9_\-]+)\b', clean, re.IGNORECASE)
                    if ws_match:
                        workspace = ws_match.group(1)

                return {
                    "mode": "COMPLEX",
                    "category": "coding_project" if any(w in lower for w in ["code", "coding", "agent", "bug", "ui", "page", "vscode", "antigravity", "prd"]) else "task",
                    "fast_path_action": None,
                    "task_spec": {
                        "goal": clean,
                        "target_workspace": workspace,
                        "requires_planning": True,
                        "consequential": any(w in lower for w in ["delete", "deploy", "push", "drop", "destroy"])
                    },
                    "confidence": 0.95,
                    "duration_ms": (time.perf_counter() - t0) * 1000
                }

        # 1b. Check for Login / Web / Account Automation Actions
        login_match = re.search(r'\b(?:log\s*(?:in|on)|sign\s*(?:in|up)|authenticate)\b(?:\s+(?:to|into|on))?\s*([a-zA-Z0-9_\-\. ]+)?', lower)
        if login_match:
            site_target = login_match.group(1).strip() if login_match.group(1) else ""
            return {
                "mode": "COMPLEX",
                "category": "task",
                "fast_path_action": "login",
                "task_spec": {
                    "goal": clean,
                    "target_site": site_target,
                    "action": "login",
                    "requires_planning": True
                },
                "confidence": 0.95,
                "duration_ms": (time.perf_counter() - t0) * 1000
            }

        # 2. Check for Web Search / Live Info Queries
        for pattern in self.WEB_SEARCH_INDICATORS:
            if re.search(pattern, lower):
                return {
                    "mode": "FAST",
                    "category": "web_search",
                    "fast_path_action": "web_search",
                    "task_spec": {"query": clean},
                    "confidence": 0.96,
                    "duration_ms": (time.perf_counter() - t0) * 1000
                }

        # 3. Check for Web Navigation (Explicit URL, Domain, Google/YouTube shortcuts)
        for pattern, action_name in self.WEB_NAVIGATION_INDICATORS:
            match = re.search(pattern, lower)
            if match:
                target = match.group(1).strip() if match.lastindex and match.lastindex >= 1 else clean
                return {
                    "mode": "FAST",
                    "category": "web_navigation",
                    "fast_path_action": action_name,
                    "task_spec": {"action": action_name, "target": target},
                    "confidence": 0.98,
                    "duration_ms": (time.perf_counter() - t0) * 1000
                }

        # 4. Check for Lightweight Tool Actions
        for pattern, action_name in self.LIGHTWEIGHT_ACTIONS:
            match = re.search(pattern, lower)
            if match:
                target = match.group(2).strip() if match.lastindex and match.lastindex >= 2 else ""
                # If target is a domain name (e.g. "open discord.com" or "open reddit.com"), treat as web_navigation
                is_domain = any(target.endswith(tld) or f"{tld}/" in target for tld in self.COMMON_WEB_TLDS)
                if is_domain or target.startswith("http://") or target.startswith("https://"):
                    return {
                        "mode": "FAST",
                        "category": "web_navigation",
                        "fast_path_action": "open_url",
                        "task_spec": {"action": "open_url", "target": target},
                        "confidence": 0.98,
                        "duration_ms": (time.perf_counter() - t0) * 1000
                    }

                return {
                    "mode": "FAST",
                    "category": "lightweight_tool",
                    "fast_path_action": action_name,
                    "task_spec": {"action": action_name, "target": target},
                    "confidence": 0.98,
                    "duration_ms": (time.perf_counter() - t0) * 1000
                }

        # 5. Check for Casual Greeting / Small Talk
        for pattern in self.CASUAL_GREETINGS:
            if re.search(pattern, lower):
                return {
                    "mode": "FAST",
                    "category": "conversation",
                    "fast_path_action": None,
                    "task_spec": {},
                    "confidence": 0.95,
                    "duration_ms": (time.perf_counter() - t0) * 1000
                }

        # 6. Check for Informational Questions (Fast conversational mode)
        for pattern in self.QUESTION_STARTERS:
            if re.search(pattern, lower):
                # If question explicitly asks about web/online/streaming, route to web_search
                if any(w in lower for w in ["from the web", "on the web", "search the web", "online", "internet", "google", "where to watch", "where can i stream", "where to stream"]):
                    return {
                        "mode": "FAST",
                        "category": "web_search",
                        "fast_path_action": "web_search",
                        "task_spec": {"query": clean},
                        "confidence": 0.95,
                        "duration_ms": (time.perf_counter() - t0) * 1000
                    }

                # Ensure it's not a multi-step task phrased as a question
                if not any(w in lower for w in ["and then", "direct my", "fix the", "execute this"]):
                    return {
                        "mode": "FAST",
                        "category": "question",
                        "fast_path_action": None,
                        "task_spec": {},
                        "confidence": 0.92,
                        "duration_ms": (time.perf_counter() - t0) * 1000
                    }

        # 5. Short or Ambiguous utterances
        if len(words) <= 2:
            confidence = 0.65 if words else 0.0
            return {
                "mode": "FAST" if len(words) > 0 else "CLARIFY",
                "category": "conversation" if len(words) > 0 else "unknown",
                "fast_path_action": None,
                "task_spec": {},
                "confidence": confidence,
                "duration_ms": (time.perf_counter() - t0) * 1000
            }

        # 6. Default to Fast conversational response with moderate confidence
        return {
            "mode": "FAST",
            "category": "conversation",
            "fast_path_action": None,
            "task_spec": {},
            "confidence": 0.85,
            "duration_ms": (time.perf_counter() - t0) * 1000
        }
