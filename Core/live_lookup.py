"""Recognize lookup requests and unfulfilled assistant commitments."""

import re

from Core.controls import filtered

_PROMISE = re.compile(
    r"(?:^|[.!?]\s+)\s*(?:sure[,.]?\s+|okay[,.]?\s+)?"
    r"(?:i(?:['’]ll| will| can|['’]m going to| am going to|['’]m| am)|let me|"
    r"one moment[,.;]?\s+i(?:['’]ll| will))\s+(?:quickly\s+)?"
    r"(?:check(?:ing)?\b|look(?:ing)?\s+(?:it |that |this )?up\b|look(?:ing)?\s+into\b|"
    r"search(?:ing)?\b|look(?:ing)?\s+for\b|pull(?:ing)?\s+up\b|take\s+a\s+look\b|"
    r"verify(?:ing)?\b|find(?:ing)?\s+out\b|get(?:ting)?\s+back to you\b)",
    re.I,
)
_LIVE = re.compile(
    r"^(?:(?:can|could|would) you\s+)?(?:please\s+)?(?:look up|search for|search online for)\s+\S|"
    r"\b(?:current|latest|live|today['’]s|right now)\b.{0,70}\b"
    r"(?:forecast|weather|price|stock|exchange rate|headlines?|news|score|version|status|"
    r"availability|traffic|results?|opening hours|time|temperature)\b|"
    r"\b(?:weather|temperature|forecast|exchange rate|score|price|traffic|open|stock)\b"
    r".{0,80}\b(?:today|tonight|tomorrow|right now|currently)\b|"
    r"\b(?:weather|forecast)\s+(?:in|for|around)\s+\w|"
    r"^who\s+(?:is|runs)\s+(?:the\s+)?(?:president|prime minister|mayor|ceo)\s+of\s+\S",
    re.I,
)
_PRIVATE = re.compile(
    r"\b(?:(?:my|our|this|the current)\s+(?:email|inbox|calendar|messages?|account|orders?|"
    r"bank|bookings?|files?|folders?|computer|laptop|screen|tab|project|"
    r"team|tasks?|drafts?|analytics|dashboard|logs|browser history)|"
    r"local files?|passwords?|credentials?|private key|tracking number|team status)\b",
    re.I,
)
_SENSITIVE = re.compile(r"(?:\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b|https?://\S+\?|(?:/home/|/Users/)\S+)", re.I)
_LOOKUP = re.compile(r"\b(?:who|what|when|where|why|how|which|look up|search|find|check|verify|tell)\b", re.I)


def promised_lookup(reply):
    return bool(_PROMISE.search(reply))


def live_question(request):
    return bool(_LIVE.search(request))


def public_query(request):
    """Use the user's wording, never a model-supplied search target."""
    query = " ".join(request.split()).strip()
    if (
        not query or len(query) > 600 or not (query.endswith("?") or _LOOKUP.search(query))
        or _PRIVATE.search(query) or _SENSITIVE.search(query) or filtered(query) != query
    ):
        return ""
    return query
