"""Select the voice backend and collect local task replies for a Live tool call."""

import os
from contextlib import contextmanager
from contextvars import ContextVar

from Core.config import config

_task_speech = ContextVar("live_task_speech", default=None)


def voice_backend():
    return (os.getenv("FRIDAY_VOICE_BACKEND") or config.voice.get("backend", "legacy")).strip().lower()


@contextmanager
def collect_task_speech():
    replies = []
    token = _task_speech.set(replies)
    try:
        yield replies
    finally:
        _task_speech.reset(token)


def collecting_task_speech():
    return _task_speech.get() is not None


def capture_task_speech(text):
    replies = _task_speech.get()
    if replies is None:
        return False
    if text and text.strip():
        replies.append(text.strip())
    return True


_watch_handler = None


def set_watch_handler(handler):
    global _watch_handler
    _watch_handler = handler


def dispatch_watch_message(message):
    handler = _watch_handler
    if handler is not None:
        handler(message)
