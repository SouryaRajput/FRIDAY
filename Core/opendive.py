"""Hand whole desktop tasks to the local, pinned OpenDive application."""

import json
import os
import re
import socket
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from Core.router.gemini_decision import desktop_action_risk

PIN = "f902472130edf2be271bdb94e4d5bdbda96ddf56"
REVIEW_EFFECTS = {"pay", "delete", "run", "send", "record", "agree"}

@dataclass
class DesktopReview:
    identifier: str
    description: str
    resolved: threading.Event = field(default_factory=threading.Event)
    approved: bool = False
    reviewer_pid: int | None = None


def _hyprland_focus():
    if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return {}
    try:
        return json.loads(subprocess.check_output(["hyprctl", "-j", "activewindow"], timeout=0.5))
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def _return_from_review(target, reviewer_pid):
    address = target.get("address", "")
    if not re.fullmatch(r"0x[0-9a-f]+", address) or reviewer_pid is None:
        return True
    focused = _hyprland_focus()
    if focused.get("address") == address:
        return True
    if focused.get("pid") != reviewer_pid:
        return False
    try:
        output = subprocess.check_output(
            ["hyprctl", "dispatch", f'hl.dsp.focus({{ window = "address:{address}" }})'],
            timeout=0.5, text=True,
        )
        return output.strip() == "ok" and _hyprland_focus().get("address") == address
    except (OSError, subprocess.SubprocessError):
        return False


def _ordinary_site_visit(proposal, goal):
    if proposal.get("action") != "visit" or proposal.get("incomplete"):
        return False
    try:
        address = urlsplit(proposal.get("detail", ""))
        host = address.hostname
        return bool(
            address.scheme in {"http", "https"} and host and address.netloc.lower() == host
            and address.path in {"", "/"} and not address.query and not address.fragment
            and re.search(rf"(?<![\w.-]){re.escape(host)}(?:[.!?,](?=\s|$)|(?![\w.-]))", goal, re.I)
        )
    except (ValueError, TypeError):
        return False


class OpenDive:
    def __init__(self, key, publish, status, *, approval=None, checkout=None):
        self.key = key
        self.publish = publish
        self.status = status
        self.approval = approval
        self.pending = None
        data = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share")
        self.checkout = Path(checkout or os.getenv("FRIDAY_OPENDIVE_PATH") or data / "friday/opendive").expanduser()
        self.profile = data / "friday/opendive-profile"
        self.lock = threading.Lock()
        self.cancelled = None
        self.worker = None

    def active(self):
        with self.lock:
            return self.cancelled is not None

    def start(self, goal, *, context=None):
        with self.lock:
            if self.cancelled is not None:
                return "FRIDAY is already handling a desktop task."
            if len(goal.encode()) > 9000:
                return "The desktop request is too long. Shorten it and try again."
            if not (self.checkout / "app/friday-bridge.cjs").is_file() or not (
                self.checkout / "node_modules/electron/dist/electron"
            ).is_file():
                return "The pinned OpenDive adapter is not installed. Run integrations/opendive/install.sh."
            cancel = self.cancelled = threading.Event()
            self.worker = threading.Thread(target=self._run, args=(goal, context, cancel), daemon=True, name="opendive-task")
            self.worker.start()
            return ""

    def pending_approval(self):
        with self.lock:
            pending = self.pending
            if pending and not pending.resolved.is_set():
                return pending.identifier, pending.description
            return None, None

    def resolve_approval(self, action_id, approved, *, reviewer_pid=None):
        with self.lock:
            pending = self.pending
            if pending is None or pending.identifier != action_id or pending.resolved.is_set():
                return False
            pending.approved = approved is True
            pending.reviewer_pid = reviewer_pid if type(reviewer_pid) is int and reviewer_pid > 0 else None
            pending.resolved.set()
            return True

    def _authorize(self, event, goal, cancel, deadline):
        if cancel.is_set() or time.monotonic() >= deadline:
            return False
        target = _hyprland_focus()
        proposal = event.get("proposal")
        if (isinstance(proposal, dict) and not proposal.get("incomplete")
                and proposal.get("kind") not in REVIEW_EFFECTS and proposal.get("effect") not in REVIEW_EFFECTS
                and proposal.get("action") not in {"record", "permission"}):
            if _ordinary_site_visit(proposal, goal):
                return True
            foreground = {key: target.get(key) for key in ("class", "title") if target.get(key)}
            risk = desktop_action_risk(self.key, goal, proposal, foreground)
            if risk and risk[0] == "routine" and risk[1] >= 0.88:
                return not cancel.is_set() and time.monotonic() < deadline
        return self._review(event, target, cancel, deadline)

    def _review(self, event, target, cancel, deadline):
        action_id = "desktop-" + uuid.uuid4().hex
        description = event.get("description", "Desktop action")[:600]
        pending = DesktopReview(action_id, description)
        with self.lock:
            self.pending = pending
        try:
            if self.approval is None or cancel.is_set():
                return False
            self.approval(action_id, description)
            expires = min(deadline, time.monotonic() + 60)
            while not cancel.is_set() and time.monotonic() < expires:
                if pending.resolved.wait(0.15):
                    return (pending.approved and not cancel.is_set()
                            and _return_from_review(target, pending.reviewer_pid))
            return False
        finally:
            with self.lock:
                self.pending = None
            if self.approval is not None:
                self.approval(action_id, None)

    def stop(self):
        with self.lock:
            if self.cancelled:
                self.cancelled.set()

    def close(self):
        self.stop()
        with self.lock:
            worker = self.worker
        if worker:
            worker.join(timeout=4)

    def _run(self, goal, context, cancel):
        result = ""
        process = None
        try:
            pin = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=self.checkout, timeout=3, text=True).strip()
            if pin != PIN:
                result = "OpenDive is at a different commit. Use the pinned installation."
                return
            self.profile.mkdir(parents=True, exist_ok=True, mode=0o700)
            with tempfile.TemporaryDirectory(prefix="friday-opendive-") as directory:
                endpoint = str(Path(directory) / "task.sock")
                env = {name: value for name, value in os.environ.items()
                       if name.startswith(("XDG_", "LC_")) or name in {
                           "PATH", "HOME", "USER", "LOGNAME", "LANG", "DISPLAY", "WAYLAND_DISPLAY",
                           "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS", "HYPRLAND_INSTANCE_SIGNATURE",
                           "QT_IM_MODULE", "XMODIFIERS", "GTK_IM_MODULE", "NODE_EXTRA_CA_CERTS",
                       }}
                env.update(FRIDAY_OPENDIVE_SOCKET=endpoint, GEMINI_API_KEY=self.key)
                args = [str(self.checkout / "node_modules/electron/dist/electron"), str(self.checkout),
                        f"--user-data-dir={self.profile}"]
                if os.environ.get("XDG_SESSION_TYPE") == "wayland" and os.environ.get("DISPLAY"):
                    args.insert(1, "--ozone-platform=x11")
                process = subprocess.Popen(args, cwd=self.checkout, env=env, stdin=subprocess.DEVNULL,
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                    if not self._connect(client, endpoint, process, cancel):
                        result = "OpenDive could not start in this desktop session."
                        return
                    client.sendall((json.dumps({"goal": goal, "context": context}, ensure_ascii=False) + "\n").encode())
                    result = self._receive(client, cancel, goal)
        except (OSError, ValueError, subprocess.SubprocessError):
            result = "The local OpenDive connection failed."
        finally:
            if process is not None:
                try:
                    process.wait(timeout=0.8)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    try:
                        process.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
            with self.lock:
                if not cancel.is_set() and result:
                    self.publish(result)
                self.cancelled = None

    @staticmethod
    def _connect(client, endpoint, process, cancel):
        deadline = time.monotonic() + 20
        while not cancel.is_set() and process.poll() is None and time.monotonic() < deadline:
            try:
                client.connect(endpoint)
                return True
            except (FileNotFoundError, ConnectionRefusedError):
                cancel.wait(0.1)
        return False

    def _receive(self, client, cancel, goal=""):
        client.settimeout(0.25)
        pending = b""
        deadline = time.monotonic() + 240
        last_status = ""
        while not cancel.is_set() and time.monotonic() < deadline:
            try:
                chunk = client.recv(8192)
            except TimeoutError:
                continue
            if not chunk:
                return "OpenDive disconnected. Check the desktop before repeating the request."
            pending += chunk
            if len(pending) > 65536:
                return "OpenDive sent an oversized response."
            while b"\n" in pending:
                line, pending = pending.split(b"\n", 1)
                event = json.loads(line)
                if event.get("type") == "accepted":
                    if event.get("model") != "gemini-4-live":
                        return "OpenDive did not select Gemini 4 Live."
                    self.status("FRIDAY desktop · Gemini 4 Live")
                elif event.get("type") == "status":
                    message = event.get("message")
                    if isinstance(message, str) and message and message != last_status:
                        last_status = message
                        self.status(message[:200])
                elif event.get("type") == "approval":
                    approved = self._authorize(event, goal, cancel, deadline)
                    if cancel.is_set():
                        return ""
                    decision = {"approval": event["id"], "allowed": approved}
                    try:
                        client.sendall((json.dumps(decision) + "\n").encode())
                    except (BrokenPipeError, ConnectionResetError, TimeoutError):
                        return "The desktop session closed before it received the approval response."
                elif event.get("type") == "result":
                    return "\n".join(str(event[field])[:5000] for field in ("state", "message", "notice")
                                     if event.get(field))
        return "OpenDive timed out. Check the desktop before repeating the request."
