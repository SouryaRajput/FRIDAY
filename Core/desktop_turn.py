"""Desktop ownership and dialogue routing adapted from Opensky 4c1b65e.
See docs/licenses/opensky-MIT.txt for attribution and MIT license.
"""

import json
import re
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

_owner = threading.RLock()
BUSY = "Another task is using the desktop. Stop it or wait for it to finish."


@dataclass
class Observation:
    source: str = ""
    identity: object = None
    controls: dict[str, str] = field(default_factory=dict)
    page: str = ""


current_view = ContextVar("current_view", default=None)


@contextmanager
def desktop_turn():
    acquired = _owner.acquire(blocking=False)
    token = current_view.set(Observation())
    try:
        yield acquired
    finally:
        current_view.reset(token)
        if acquired:
            _owner.release()


# Explicit follow-ups only. Ambiguous references still use normal routing.
_EXTERNAL = re.compile(
    r"\b(?:screen|screenshot|display|visible|selected|highlighted|window|tab|page|link|"
    r"button|dialog|menu|field|panel|cursor|icon|sidebar|error|heading|document|image|"
    r"click|press|select|open|close|launch|switch|scroll|type|copy|paste|move|drag|"
    r"search|show|point|read|send|save|delete|run|play|do it|do that|try again|"
    r"go to|bring up|navigate|take me|fill in|push|deploy|book|buy|pay)\b"
)
_DIALOGUE = re.compile(
    r"^(?:(?:what|which (?:one|option|name)) did (?:i|you|we) (?:just |originally )?"
    r"(?:say|ask|mean|mention|choose|pick|recommend|call|decide|discuss)|"
    r"what (?:was|were) (?:my|your|our) (?:last|previous|original|first) (?:answer|question|message|choice)|"
    r"what were we (?:talking about|discussing)|do you remember what (?:i|we) (?:said|asked|discussed)|"
    r"(?:can you )?(?:repeat|rephrase|explain|summarize) (?:that answer|your (?:last |previous )?(?:answer|reply)|our conversation)|"
    r"(?:(?:no|actually|sorry)[, ]+)?(?:i (?:meant|was (?:asking|talking) about|had that backwards)|"
    r"that(?:'s| is) not what i (?:meant|asked)|you misunderstood (?:me|my question)))\b"
)


def dialogue_reply(text, history):
    question = " ".join(text.casefold().replace("’", "'").split())
    if not history or not _DIALOGUE.match(question) or _EXTERNAL.search(question):
        return None
    from Core.controls import filtered

    turns = [
        {"role": m["role"], "content": filtered(m["content"])[:1200]}
        for m in history[-8:]
        if isinstance(m, dict)
        and m.get("role") in ("user", "assistant")
        and isinstance(m.get("content"), str)
        and m["content"].strip()
    ]
    if not turns:
        return None
    if re.fullmatch(
        r"(?:can you )?repeat (?:that answer|your (?:last |previous )?(?:answer|reply))[.?!]*",
        question,
    ):
        return next(
            (m["content"] for m in reversed(turns) if m["role"] == "assistant"),
            "Which answer do you mean?",
        )
    if re.fullmatch(
        r"what (?:did i (?:just )?(?:say|ask)|was my (?:last|previous) (?:message|question))[.?!]*",
        question,
    ):
        return next(
            (m["content"] for m in reversed(turns) if m["role"] == "user"),
            "I don't have your previous question.",
        )
    from Core.providers import default_gateway
    from voice.response_guard import clean_response

    try:
        reply = default_gateway.complete(
            tier="fast",
            messages=[
                {
                    "role": "system",
                    "content": "Answer briefly using only this conversation. Use the latest correction even when it contradicts an earlier reply. Ask one clarifying question if needed. No desktop access or tool execution is available. Never claim to have taken action.",
                },
                *turns,
                {"role": "user", "content": filtered(text)},
            ],
            timeout=8,
        )
        answer = clean_response(reply.content)
        if answer and not reply.content.lstrip().startswith(("{", "[", "<tool")):
            return answer
    except (RuntimeError, ValueError, OSError, AttributeError, TypeError):
        pass
    return "Could you clarify which part of my previous answer you meant?"


def normalize_answer(data):
    """Some providers wrap the final reply in the same envelope as a tool call."""
    if data.get("action") != "final_answer" or data.get("steps"):
        return data
    payload = data.get("action_input") or data.get("final_answer") or data.get("answer")
    if isinstance(payload, dict):
        payload = next(
            (
                payload[key]
                for key in (
                    "final_answer",
                    "answer",
                    "text",
                    "response",
                    "content",
                    "message",
                    "result",
                    "output",
                )
                if payload.get(key)
            ),
            None,
        )
    if not isinstance(payload, str) or not payload.strip():
        return data
    result = dict(data, final_answer=payload.strip())
    result.pop("action")
    result.pop("action_input", None)
    return result


def decision_object(raw):
    """Accept a complete model response, never extract executable fragments from prose."""
    if not isinstance(raw, str) or len(raw.encode()) > 1024 * 1024:
        raise ValueError("Invalid planner response")
    text = raw.strip()
    wrapper = re.fullmatch(
        r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL | re.IGNORECASE
    )
    if wrapper:
        text = wrapper[1]

    def unique(pairs):
        values = dict(pairs)
        if len(values) != len(pairs):
            raise ValueError("Duplicate decision fields")
        return values

    data = json.loads(text, object_pairs_hook=unique)
    if not isinstance(data, dict):
        raise ValueError("Expected one decision")
    data = normalize_answer(data)
    if data.get("action") and (data.get("final_answer") or data.get("steps")):
        raise ValueError("Ambiguous action")
    return data
