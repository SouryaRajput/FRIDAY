import re
from typing import Optional, Dict, Any
from plugins.base import FastCommandPlugin


class DetectivePlugin(FastCommandPlugin):

    COMPANY_KEYWORDS = {"stock", "company", "business"}
    CONNECTORS = {"de", "van", "von", "al", "el", "la", "del", "bin", "ibn", "of", "the"}

    CONVERSATION_PATTERNS = [
        r"analy[sz]e this person",
        r"analy[sz]e their messages",
        r"how does this person talk",
        r"what are they interested in",
        r"suggest a reply",
        r"what should i say",
        r"what should i reply",
        r"reply to the highlighted",
        r"reply to the selected",
        r"hook this person",
        r"conversation mode",
        r"analy[sz]e this chat",
        r"analy[sz]e the chat",
        r"analy[sz]e this conversation",
        r"analy[sz]e the conversation",
    ]

    MONITOR_PATTERNS = [
        r"monitor this conversation",
        r"watch this chat",
        r"monitor the chat",
        r"start monitoring",
    ]

    COMPANY_ONLY_PATTERNS = [
        r"analy[sz]e this company",
        r"tell me about (.+?)\s+(?:stock|company|business)",
        r"is (.+?) worth investing",
        r"how is (.+?) doing",
    ]

    AMBIGUOUS_PATTERNS = [
        r"analy[sz]e (.+?)(?:\s+company)?\s*$",
        r"research (.+?)(?:\s+company)?\s*$",
        r"investigate (.+?)(?:\s+company)?\s*$",
    ]

    PERSON_ONLY_PATTERNS = [
        r"who is (.+)",
        r"find (.+)",
    ]

    PERSON_AMBIGUOUS_PATTERNS = [
        r"tell me about (.+)",
        r"research (.+)",
        r"investigate (.+)",
    ]

    def handle(self, text: str) -> Optional[Dict[str, Any]]:
        original = text.strip()
        cleaned = original.lower()

        # --- Monitor mode (highest priority) ---
        for pattern in self.MONITOR_PATTERNS:
            if re.search(pattern, cleaned):
                return {
                    "action": "detective",
                    "reply": "I will silently monitor this conversation. Ask me if you need advice.",
                    "mode": "monitor",
                    "target": "",
                }

        # --- Conversation mode (highest priority) ---
        for pattern in self.CONVERSATION_PATTERNS:
            if re.search(pattern, cleaned):
                return {
                    "action": "detective",
                    "reply": "Let me analyze this conversation for you.",
                    "mode": "conversation",
                    "target": "",
                }

        # --- Company-only patterns (unambiguous) ---
        for pattern in self.COMPANY_ONLY_PATTERNS:
            m = re.search(pattern, cleaned)
            if m:
                target = self._extract_original_target(original, m) if m.lastindex else ""
                return self._company_result(target)

        # --- Person-only patterns (unambiguous) ---
        for pattern in self.PERSON_ONLY_PATTERNS:
            m = re.search(pattern, cleaned)
            if m:
                target = self._extract_original_target(original, m)
                if self._looks_like_name(target):
                    return self._person_result(target)
                return None

        # --- Ambiguous patterns: decide company vs person vs skip ---
        for pattern in self.AMBIGUOUS_PATTERNS:
            m = re.search(pattern, cleaned)
            if m:
                raw_target = m.group(1).strip()
                target = self._extract_original_target(original, m)
                lower_words = raw_target.split()
                if any(w in self.COMPANY_KEYWORDS for w in lower_words):
                    target = re.sub(r"\s+company$", "", target, flags=re.IGNORECASE).strip()
                    return self._company_result(target)
                if self._looks_like_name(target):
                    return self._company_result(target)
                return None

        # --- Person-ambiguous patterns (tell me about, research, investigate without company keywords) ---
        for pattern in self.PERSON_AMBIGUOUS_PATTERNS:
            m = re.search(pattern, cleaned)
            if m:
                target = self._extract_original_target(original, m)
                if self._looks_like_name(target):
                    return self._person_result(target)
                return None

        return None

    def _extract_original_target(self, original: str, match: re.Match) -> str:
        start, end = match.start(1), match.end(1)
        return original[start:end].strip()

    def _looks_like_name(self, target: str) -> bool:
        words = target.split()
        if len(words) < 1 or len(words) > 5:
            return False
        return all(
            w[0].isupper() or w.lower() in self.CONNECTORS
            for w in words
        )

    def _company_result(self, target: str) -> Dict[str, Any]:
        reply = f"Investigating {target}. Give me a moment." if target else "Investigating. Give me a moment."
        return {"action": "detective", "reply": reply, "mode": "company", "target": target}

    def _person_result(self, target: str) -> Dict[str, Any]:
        return {"action": "detective", "reply": f"Let me dig up everything on {target}.", "mode": "person", "target": target}
