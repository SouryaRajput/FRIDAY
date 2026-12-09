"""Produce reviewable Reel drafts with local narration and optional generated footage."""

import json
import os
import re
import subprocess
import time
import uuid
from pathlib import Path

from .connectors import digest, request
from .reel_graphics import LAYOUTS, render_cards, write_motion_manifest


def kitten_narration(text, cancelled):
    from voice.kitten_tts import DEFAULT_VOICE, pcm_chunks
    return b"".join(pcm_chunks(text, os.getenv("KITTEN_TTS_VOICE") or DEFAULT_VOICE, cancelled))


class ComfyVideo:
    def __init__(self, url, workflow_path, timeout=480):
        self.url = url.rstrip("/")
        self.workflow_path = Path(workflow_path)
        self.timeout = timeout

    def render(self, prompt, output, seconds=None):
        workflow = json.loads(self.workflow_path.read_text())
        nodes = [node for node in workflow.values()
                 if isinstance(node, dict) and isinstance(node.get("inputs", {}).get("text"), str)
                 and "{{PROMPT}}" in node["inputs"]["text"]]
        if len(nodes) != 1:
            raise ValueError("The ComfyUI API workflow needs exactly one {{PROMPT}} text input")
        nodes[0]["inputs"]["text"] = nodes[0]["inputs"]["text"].replace("{{PROMPT}}", prompt)
        deadline = time.monotonic() + min(self.timeout, seconds if seconds is not None else self.timeout)
        prompt_id = str(request("POST", f"{self.url}/prompt", json={"prompt": workflow},
                                timeout=max(0.1, min(15, deadline - time.monotonic())))["prompt_id"])
        if not re.fullmatch(r"[a-zA-Z0-9-]+", prompt_id):
            raise ValueError("ComfyUI returned an invalid job ID")
        while time.monotonic() < deadline:
            history = request("GET", f"{self.url}/history/{prompt_id}",
                              timeout=max(0.1, min(15, deadline - time.monotonic()))).get(prompt_id)
            if history:
                for node in history.get("outputs", {}).values():
                    for media in [*node.get("videos", []), *node.get("gifs", []), *node.get("images", [])]:
                        if media.get("filename", "").lower().endswith(".mp4"):
                            self._download(media, output)
                            return
                raise RuntimeError("ComfyUI finished without an MP4")
            time.sleep(max(0, min(2, deadline - time.monotonic())))
        raise TimeoutError("ComfyUI video generation timed out")

    def _download(self, media, output):
        import requests
        params = {key: media[key] for key in ("filename", "subfolder", "type") if key in media}
        with requests.get(f"{self.url}/view", params=params, stream=True, timeout=30,
                          allow_redirects=False) as response:
            if response.status_code != 200:
                raise RuntimeError(f"ComfyUI returned HTTP {response.status_code}")
            size = 0
            with output.open("wb") as target:
                for chunk in response.iter_content(65_536):
                    size += len(chunk)
                    if size > 150_000_000:
                        raise ValueError("Generated video exceeds the 150 MB draft limit")
                    target.write(chunk)


VOICE_CUE = re.compile(r"\b(?:narrat(?:ion|or)|voice[ -]?over|visuals?|scene(?:\s+\d+)?|on[ -]screen(?: text)?|stage direction)\s*:\s*", re.I)


def spoken_lines(text):
    """Extract speech from older mixed scripts and discard visual directions."""
    text = re.sub(r"\[[^\]]*\]", "", text)
    cues = list(VOICE_CUE.finditer(text))
    if not cues:
        return " ".join(text.split())
    parts = []
    for index, cue in enumerate(cues):
        if cue.group().casefold().startswith(("narrat", "voice")):
            end = cues[index + 1].start() if index + 1 < len(cues) else len(text)
            parts.append(text[cue.end():end].strip())
    return " ".join(" ".join(parts).split())


def reel_scenes(spec):
    def bounded(value, label, size):
        if not isinstance(value, str) or not value.strip() or len(value) > size:
            raise ValueError(f"{label} needs between 1 and {size} characters")
        return value.strip()

    if "scenes" not in spec:
        legacy = {"layout": "cards", "headline": spec.get("hook"), "narration": spec.get("script"),
                  "items": [spec["hook"]]}
        for key in ("visual_prompt", "asset"):
            if spec.get(key):
                legacy[key] = spec[key]
        source = [legacy]
    else:
        source = spec["scenes"]
    if not isinstance(source, list) or not 1 <= len(source) <= 6:
        raise ValueError("Provide one to six Reel scenes")
    scenes = []
    for scene in source:
        if not isinstance(scene, dict) or scene.get("layout") not in LAYOUTS:
            raise ValueError("Each Reel scene needs a supported layout")
        items = scene.get("items")
        if not isinstance(items, list) or not 1 <= len(items) <= 4:
            raise ValueError("Each Reel scene needs one to four on-screen items")
        fields = {"layout": scene["layout"], "headline": bounded(scene.get("headline"), "Scene headline", 100),
                  "narration": bounded(spoken_lines(bounded(scene.get("narration"), "Narration", 600)), "Spoken narration", 600),
                  "items": [bounded(item, "On-screen item", 100) for item in items]}
        for key, maximum in (("visual_prompt", 1200), ("asset", 300)):
            if scene.get(key):
                fields[key] = bounded(scene[key], key, maximum)
        scenes.append(fields)
    return scenes


class ReelRenderer:
    def __init__(self, root, narration=None, gpu=None):
        self.root = Path(root)
        self.narration = narration
        self.gpu = gpu

    def render(self, spec, project, *, seconds=900):
        deadline = time.monotonic() + seconds
        scenes = reel_scenes(spec)
        assets = [self._asset(project, scene.get("asset")) for scene in scenes]
        directory = self.root / uuid.uuid4().hex
        directory.mkdir(parents=True, mode=0o700)
        pieces = []
        notes = []
        sources = []
        length = 0
        brand = str(spec.get("brand") or Path(project).name)[:40]
        for index, (scene, asset) in enumerate(zip(scenes, assets)):
            scene_dir = directory / f"scene-{index}"
            scene_dir.mkdir()
            pcm = (self.narration(scene["narration"]) if self.narration else
                   kitten_narration(scene["narration"], lambda: time.monotonic() >= deadline))
            if time.monotonic() >= deadline:
                raise TimeoutError("Reel narration exceeded the cycle time limit")
            seconds_spoken = len(pcm) / (24_000 * 4)
            if not 0 < seconds_spoken <= 180:
                raise ValueError("Reel scenes require valid narration audio")
            duration = max(seconds_spoken + 0.20, 3.1 if len(scenes) == 1 else 2.4)
            length += duration
            if length > 180:
                raise ValueError("Reels must be at most three minutes")
            (scene_dir / "voice.pcm").write_bytes(pcm)
            if not asset and self.gpu and scene.get("visual_prompt") and deadline - time.monotonic() > 45:
                try:
                    generated = scene_dir / "generated.mp4"
                    self.gpu.render(scene["visual_prompt"], generated, deadline - time.monotonic() - 40)
                    self._segment(scene_dir, duration, generated, deadline)
                except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
                    notes.append(f"Scene {index + 1} used local graphics after a GPU error ({type(exc).__name__}).")
                else:
                    pieces.append(f"scene-{index}/segment.mp4")
                    sources.append("ComfyUI")
                    continue
            if asset:
                self._segment(scene_dir, duration, asset, deadline)
            else:
                frames = render_cards(scene_dir, scene, brand, index, len(scenes))
                write_motion_manifest(scene_dir, frames, duration)
                self._segment(scene_dir, duration, None, deadline)
            pieces.append(f"scene-{index}/segment.mp4")
            sources.append("Project footage" if asset else "Local motion graphics")
        (directory / "segments.txt").write_text("".join(f"file '{piece}'\n" for piece in pieces))
        self._ffmpeg(directory, deadline, ["-f", "concat", "-safe", "1", "-i", "segments.txt",
                                          "-c", "copy", "-movflags", "+faststart", "reel.mp4"])
        video = directory / "reel.mp4"
        return {"video": str(video), "sha256": digest(video), "render_note": " ".join(notes) or None,
                "scenes": scenes, "script": " ".join(scene["narration"] for scene in scenes),
                "visual_sources": sources}

    @staticmethod
    def _asset(project, name):
        if not name:
            return None
        root = (Path(project) / "assets").absolute()
        asset = root / name
        if (root.resolve() != root or asset.resolve() != asset or not asset.is_relative_to(root)
                or not asset.is_file() or asset.suffix.lower() not in (".mp4", ".mov", ".jpg", ".jpeg", ".png")):
            raise ValueError("Reel assets must be MP4, MOV, JPG, or PNG files inside the project's assets directory")
        return asset

    def _segment(self, directory, duration, asset, deadline):
        if not asset:
            video = ["-f", "concat", "-safe", "1", "-i", "frames.txt"]
        elif asset.suffix.lower() in (".png", ".jpg", ".jpeg"):
            video = ["-f", "image2", "-loop", "1", "-framerate", "30", "-i", str(asset)]
        else:
            video = ["-f", "mov", "-stream_loop", "-1", "-i", str(asset)]
        filters = ("scale=720:1280:force_original_aspect_ratio=decrease,pad=720:1280:(ow-iw)/2:(oh-ih)/2,"
                   "setsar=1,fps=30,tpad=stop_mode=clone:stop_duration=1")
        if not asset:
            filters += (f",fade=t=in:d=0.16:color=0x0b201b,"
                        f"fade=t=out:st={duration - 0.14:.3f}:d=0.14:color=0x0b201b")
        self._ffmpeg(directory, deadline, [*video, "-f", "f32le", "-ar", "24000", "-ac", "1", "-i", "voice.pcm",
                                          "-map", "0:v:0", "-map", "1:a:0", "-vf", filters, "-af", "apad", "-t", str(duration),
                                          "-c:v", "libx264", "-threads", "2", "-preset", "fast", "-pix_fmt", "yuv420p",
                                          "-c:a", "aac", "-ar", "48000", "segment.mp4"])

    @staticmethod
    def _ffmpeg(directory, deadline, args):
        timeout = min(240, deadline - time.monotonic())
        if timeout <= 0:
            raise TimeoutError("Reel render exceeded the cycle time limit")
        subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-filter_threads", "2",
                        "-protocol_whitelist", "file,pipe", *args], cwd=directory, check=True, capture_output=True,
                       timeout=timeout)
