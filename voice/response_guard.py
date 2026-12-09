import re

# Internal system tags or scaffolding to strip (case-insensitive)
SYSTEM_TAG_PATTERNS = [
    r"\[(?:thinking|action|tool|status|call|observation|query|result)[^\]]*\]",
    r"<(?:think|thought|tool_call)[^>]*>[\s\S]*?</(?:think|thought|tool_call)>",  # Strip full thinking/tool blocks
    r"</?(?:tool_call|think|thought|tool|action|call|observation|query|result)[^>]*>",  # Strip orphan/unclosed tags
    r"<[^>]+>",  # Strip any leftover XML/HTML tags (e.g. <tool_call>, </think>)
    r"\((?:whispering|whispers|laughs|giggles|sighs|clears throat|smiling|smiles|chuckling|chuckles|pause|cough|nodding)\)",
]

# Scaffolding prefix labels at the start of clauses/lines
PREFIX_PATTERNS = [
    r"^(?:completed step|step\s*\d+|next step|task completed)\s*[:!,-]?\s*",
]


def clean_response(text: str) -> str:
    """Sanitize model output for voice speech without destroying real conversational content."""
    if not text:
        return text

    cleaned = text

    # 1. Strip system/scaffold bracket tags
    for pattern in SYSTEM_TAG_PATTERNS:
        cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE)

    # 2. Strip markdown headers, list markers, and quotes at line start
    cleaned = re.sub(r"^(?:[#*>]|-(?!\d))+\s*", "", cleaned)

    # 3. Strip step prefix labels (preserving the actual text that follows)
    for pattern in PREFIX_PATTERNS:
        cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE)

    # 4. Replace parenthetical wrappers with natural pauses instead of deleting the inner text
    cleaned = re.sub(r"\(([^)]+)\)", r", \1,", cleaned)

    # 5. Remove any leftover square brackets or curly braces
    cleaned = re.sub(r"[\[\]{}]", "", cleaned)

    # 6. Normalize punctuation and whitespace
    cleaned = re.sub(r"\s+([,?.!])", r"\1", cleaned)
    cleaned = re.sub(r"([.!?]),", r"\1", cleaned)
    cleaned = re.sub(r",([.!?])", r"\1", cleaned)
    cleaned = re.sub(r",+", ",", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = cleaned.strip(", ")

    # 7. Fallback safety: If cleaning accidentally wiped everything but text had real words,
    # recover a safe sanitization of text so FRIDAY is never silenced!
    if not cleaned and text.strip():
        raw_words = re.sub(r"\[.*?\]|\(.*?\)", "", text).strip()
        if raw_words:
            cleaned = re.sub(r"\s+", " ", raw_words).strip()
        else:
            cleaned = text.strip("[](){}\"'\t\n ")

    return cleaned
