"""Use Antigravity's structured output to edit a Reel script."""

import json
import os
import re
import shutil
import subprocess
import tempfile

from .media import reel_scenes

FIELDS = {"headline": {"type": "string"}, "narration": {"type": "string"},
          "items": {"type": "array", "items": {"type": "string"}}}
SCRIPT_SCHEMA = {"type": "object", "properties": {
    "hook": {"type": "string"}, "caption": {"type": "string"},
    "scenes": {"type": "array", "items": {"type": "object", "properties": FIELDS, "required": list(FIELDS)}},
}, "required": ["hook", "caption", "scenes"]}

WRITER_BRIEF = """You are editing a short vertical video for a real audience. Use the supplied storyboard as
the only evidence. Open on a concrete moment of friction in language a customer would actually use, then
show the problem, a specific change, and the payoff. Write spoken lines that sound natural read aloud.
Keep the total narration between 40 and 65 words, with one clear idea per scene. Avoid introductions,
generic AI claims, exaggerated results, and repetitive calls to action. Use one low-pressure CTA at the end.
For on-screen items, write short messages or labels one could actually see in the scene. Keep each item
under 80 characters. Preserve the number of scenes, and keep the visual content compatible with the
original layouts. Never put scene directions or speaker labels in narration. Do not use tools or files.
"""


class AntigravityReelWriter:
    def __init__(self, model, use_api_key=False):
        self.model = model
        self.use_api_key = use_api_key

    def polish(self, spec, *, seconds):
        scenes = reel_scenes(spec)
        executable = shutil.which("agy")
        if not executable:
            raise RuntimeError("Antigravity CLI is unavailable")
        context = {
            "hook": spec["hook"], "caption": spec["caption"],
            "scenes": [{key: scene[key] for key in ("layout", "headline", "items", "narration")}
                       for scene in scenes],
        }
        settings = {
            "agentMode": "", "toolPermission": "strict", "allowNonWorkspaceAccess": False,
            "permissions": {"deny": ["command(*)", "read_file(*)", "write_file(*)", "read_url(*)",
                                     "execute_url(*)", "download_url(*)", "mcp(*)", "unsandboxed(*)"]},
        }
        env = {name: os.environ[name] for name in (
            "PATH", "HOME", "LANG", "LC_ALL", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS",
        ) if name in os.environ}
        if self.use_api_key:
            key = os.getenv("GEMINI_API_KEY")
            if not key:
                raise RuntimeError("Antigravity writing needs a Gemini API key")
            env["GEMINI_API_KEY"] = key
            settings["modelProvider"] = "gemini"
        timeout = min(75, max(1, seconds))
        with tempfile.TemporaryDirectory(prefix="friday-reel-writer-") as directory:
            result = subprocess.run(
                [executable, "--settings", json.dumps(settings), "--disable-slash-commands",
                 "--print-timeout", f"{max(1, int(timeout) - 2)}s", "--model", self.model,
                 "--output-format", "json", "-p",
                 WRITER_BRIEF + "\nReturn only a JSON object matching this schema:\n" + json.dumps(SCRIPT_SCHEMA)
                 + "\nStoryboard:\n" + json.dumps(context, ensure_ascii=False)],
                cwd=directory, env=env, capture_output=True, text=True, timeout=timeout, check=False,
            )
        if result.returncode:
            raise RuntimeError(f"Antigravity script request failed (exit {result.returncode})")
        envelope = json.loads(result.stdout)
        if envelope.get("status") != "SUCCESS":
            raise ValueError("Antigravity did not complete the script edit")
        content = envelope.get("response")
        if not isinstance(content, str):
            raise ValueError("Antigravity returned an empty script")
        edited = json.loads(re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", content, flags=re.I))
        if not isinstance(edited, dict) or not isinstance(edited.get("scenes"), list) or len(edited["scenes"]) != len(scenes):
            raise ValueError("Antigravity returned an invalid scene list")
        if any(not isinstance(scene, dict) or not FIELDS.keys() <= scene.keys() for scene in edited["scenes"]):
            raise ValueError("Antigravity returned an incomplete scene")
        for key, limit in (("hook", 100), ("caption", 2200)):
            if not isinstance(edited.get(key), str) or not 1 <= len(edited[key].strip()) <= limit:
                raise ValueError(f"Antigravity returned an invalid {key}")
        combined = [
            {**original, **{key: revision[key] for key in FIELDS}}
            for original, revision in zip(scenes, edited["scenes"])
        ]
        return {**spec, "hook": edited["hook"], "caption": edited["caption"],
                "scenes": reel_scenes({"scenes": combined}), "script_model": self.model}
