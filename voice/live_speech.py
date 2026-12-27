"""Keep tool syntax and links out of the spoken channel."""

import re

_URL = re.compile(
    r"(?:https?://|www\.)[^\s<>)]+|"
    r"\b[\w-]+(?:\.[\w-]+)*\.(?:com|org|net|in|io|ai|dev|edu|gov)(?:/[^\s<>)]+)?\b",
    re.I,
)
_INTERNAL = re.compile(
    r"\b(?:route[_ ]friday[_ ]request|tool_call|action_input|friday_notification|"
    r"(?:open|click|browser|screen|web|file)_[a-z_]+)\b|"
    r"</?(?:think|tool(?:_call)?|action)(?=[\s>/])|"
    r'\{\s*"(?:functionCalls|functionResponses|action_input|arguments|tool|name)"\s*:',
    re.I,
)
_SPOKEN_URL = re.compile(r"\b(?:h\s*t\s*t\s*p(?:\s*s)?|double u double u double u|dot com slash|colon slash)\b", re.I)
_LINK = re.compile(r"\[([^\]]+)\]\(https?://[^)]+\)", re.I)


def unsafe_transcript(text):
    return bool(_INTERNAL.search(text) or _URL.search(text) or _SPOKEN_URL.search(text))


def terminal_reply(text):
    """Keep links and useful prose visible; remove internal action sentences."""
    return " ".join(
        sentence for sentence in re.split(r"(?<=[.!?])\s+|\n+", text)
        if not _INTERNAL.search(sentence)
    ).strip()


def speech_only(text, max_chars=4000):
    lines = []
    for line in (text or "").splitlines():
        clean = _URL.sub("", _LINK.sub(r"\1", line))
        if _INTERNAL.search(clean) or _SPOKEN_URL.search(clean):
            continue
        clean = re.sub(r"^```.*$|^[#* >-]+|[`*_]+", "", clean).strip()
        if clean and re.search(r"\w", clean):
            lines.append(clean.rstrip(" ,:;-"))
    spoken = " ".join(lines)
    if len(spoken) <= max_chars:
        return spoken
    return spoken[:max_chars].rsplit(" ", 1)[0]


def spoken_sentence_end(text, seconds):
    """Use a complete sentence as the resume point, never a partial word."""
    ends = re.finditer(r"""[.!?]["”’']*(?=\s|$)""", text)
    # Live transcriptions have no per-word audio timestamps. Avoid advancing
    # past a sentence supplied ahead of enough PCM to plausibly have played it.
    return max((end.end() for end in ends if len(text[:end.end()].split()) <= seconds * 4), default=0)


def continuation_text(text, offset):
    remainder = terminal_reply(text[offset:].strip())
    remainder = _LINK.sub(r"\1", remainder)
    remainder = _URL.sub(
        lambda match: "the link" + match[0][len(match[0].rstrip(".,;!?")):], remainder
    )
    return speech_only(remainder, max_chars=len(remainder))
