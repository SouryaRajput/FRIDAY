"""Linux capture sources for a single live coaching session."""

import asyncio
import glob
import os
import select
import shutil
import struct
import subprocess
import sys
import time
from contextlib import asynccontextmanager


class CaptureError(Exception):
    pass


def cameras():
    """List V4L2 capture nodes, excluding metadata nodes on USB cameras."""
    if sys.platform != "linux":
        return {}
    import fcntl
    devices = {}
    for node in sorted(glob.glob("/dev/video[0-9]*")):
        try:
            with open(node, "rb") as device:
                capability = bytearray(104)
                fcntl.ioctl(device, 0x80685600, capability, True)  # VIDIOC_QUERYCAP
            flags, device_flags = struct.unpack_from("=II", capability, 84)
            if (device_flags if flags & 0x80000000 else flags) & 0x00000001:
                name = capability[16:48].split(b"\0", 1)[0].decode(errors="replace")
                devices[node] = f"{name} ({node})"
        except OSError:
            continue
    return devices


async def _wait_for(awaitable, stopped, deadline):
    task = asyncio.ensure_future(awaitable)
    try:
        while not task.done():
            if stopped.is_set():
                raise CaptureError("Capture cancelled.")
            if time.monotonic() >= deadline:
                raise CaptureError("The capture picker timed out.")
            await asyncio.wait({task}, timeout=0.1)
        return task.result()
    finally:
        if not task.done():
            task.cancel()


@asynccontextmanager
async def screen_portal(stopped):
    from dbus_next import Message, MessageType, Variant
    from dbus_next.aio import MessageBus

    bus = await _wait_for(MessageBus(negotiate_unix_fd=True).connect(),
                          stopped, time.monotonic() + 5)
    service = "org.freedesktop.portal.Desktop"
    root = "/org/freedesktop/portal/desktop"
    interface = f"{service}.ScreenCast"
    sender = bus.unique_name[1:].replace(".", "_")
    token = f"friday{time.monotonic_ns()}"
    session = f"{root}/session/{sender}/{token}"
    deadline = time.monotonic() + 90
    responses = {}
    revoked = False

    def receive(message):
        nonlocal revoked
        if message.interface == "org.freedesktop.portal.Request" and message.member == "Response":
            pending = responses.get(message.path)
            if pending is not None and not pending.done():
                pending.set_result(message.body)
        if message.interface == "org.freedesktop.portal.Session" and message.member == "Closed":
            if message.path == session:
                revoked = True

    async def call(path, iface, member, signature="", body=None):
        reply = await _wait_for(
            bus.call(Message(destination=service, path=path, interface=iface, member=member,
                             signature=signature, body=body or [])), stopped, deadline)
        if reply.message_type == MessageType.ERROR:
            raise CaptureError(f"Screen sharing portal failed at {member}.")
        return reply

    async def request(member, signature, args):
        handle = f"{token}{member}"
        path = f"{root}/request/{sender}/{handle}"
        pending = responses[path] = asyncio.get_running_loop().create_future()
        try:
            args[-1]["handle_token"] = Variant("s", handle)
            reply = await call(root, interface, member, signature, args)
            if reply.body[0] != path:
                raise CaptureError("The screen sharing portal returned an unexpected request handle.")
            code, values = await _wait_for(pending, stopped, deadline)
            if code:
                raise CaptureError("Screen sharing was cancelled or denied.")
            return values
        finally:
            if not pending.done() or pending.cancelled():
                bus.send(Message(destination=service, path=path,
                                 interface="org.freedesktop.portal.Request", member="Close"))
            responses.pop(path, None)

    bus.add_message_handler(receive)
    fd = None
    try:
        for signal_interface in ("org.freedesktop.portal.Request", "org.freedesktop.portal.Session"):
            reply = await _wait_for(bus.call(Message(
                destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
                interface="org.freedesktop.DBus", member="AddMatch", signature="s",
                body=[f"type='signal',sender='{service}',interface='{signal_interface}'"],
            )), stopped, deadline)
            if reply.message_type == MessageType.ERROR:
                raise CaptureError("Could not listen for screen sharing events.")
        properties = await call(root, "org.freedesktop.DBus.Properties", "Get", "ss",
                                [interface, "AvailableSourceTypes"])
        types = properties.body[0].value & 3
        if not types:
            raise CaptureError("The desktop portal offers no window or display sharing.")
        created = await request("CreateSession", "a{sv}", [{"session_handle_token": Variant("s", token)}])
        session = created["session_handle"].value
        await request("SelectSources", "oa{sv}", [session, {
            "types": Variant("u", types), "multiple": Variant("b", False),
        }])
        started = await request("Start", "osa{sv}", [session, "", {}])
        streams = started["streams"].value
        if len(streams) != 1:
            raise CaptureError("Select one window or display to share.")
        remote = await call(root, interface, "OpenPipeWireRemote", "oa{sv}", [session, {}])
        fd = remote.unix_fds[remote.body[0]]
        node, properties = streams[0]
        source_type = properties.get("source_type")
        name = {1: "Display", 2: "Window"}.get(source_type.value if source_type else None, "Screen")
        yield fd, node, name, lambda: revoked
    finally:
        if fd is not None:
            os.close(fd)
        try:
            await asyncio.wait_for(bus.send(Message(destination=service, path=session,
                                                    interface="org.freedesktop.portal.Session",
                                                    member="Close")), 0.25)
        except (OSError, asyncio.TimeoutError):
            pass
        finally:
            bus.disconnect()


async def _read_frames(source, stopped, frame, interval, *, fd=None, revoked=lambda: False):
    if not shutil.which("gst-launch-1.0"):
        raise CaptureError("Install GStreamer and its capture plugins to start watching.")
    # Throttle before JPEG encoding. One reader consumes the stream, so old frames never queue.
    filters = ["!", "queue", "max-size-buffers=1", "leaky=downstream", "!", "videorate",
               "drop-only=true", "!", f"video/x-raw,framerate={round(1000 / interval)}/1000",
               "!", "videoconvert", "!", "jpegenc", "quality=75", "!", "fdsink", "fd=1", "sync=false"]
    process = subprocess.Popen(
        ["gst-launch-1.0", "-q", *source, *filters], stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, pass_fds=() if fd is None else (fd,),
    )
    buffer = bytearray()
    last = time.monotonic()
    try:
        while not stopped.is_set() and not revoked():
            if not select.select([process.stdout], [], [], 0)[0]:
                if time.monotonic() - last > max(6, interval * 3):
                    raise CaptureError("Capture stopped producing frames. Check the source and GStreamer plugins.")
                await asyncio.sleep(0.03)
                continue
            chunk = os.read(process.stdout.fileno(), 65536)
            if not chunk:
                raise CaptureError("Capture source closed. Check device permissions and GStreamer plugins.")
            buffer.extend(chunk)
            while (end := buffer.find(b"\xff\xd9")) >= 0:
                start = buffer.find(b"\xff\xd8", 0, end)
                if start >= 0 and not stopped.is_set():
                    frame(bytes(buffer[start:end + 2]))
                    last = time.monotonic()
                del buffer[:end + 2]
            if len(buffer) > 16 * 1024 * 1024:
                raise CaptureError("Capture returned an oversized frame.")
            await asyncio.sleep(0)
        if revoked():
            raise CaptureError("Screen sharing ended.")
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        process.stdout.close()


def capture(source, stopped, frame, interval, device=None, *, source_selected=lambda _: None):
    if sys.platform != "linux":
        raise CaptureError("Live capture currently requires a Linux desktop.")

    async def run():
        if source == "screen":
            async with screen_portal(stopped) as (fd, node, name, revoked):
                source_selected(name)
                await _read_frames(
                    ["pipewiresrc", f"fd={fd}", f"path={node}", "do-timestamp=true", "keepalive-time=750"],
                    stopped, frame, interval, fd=fd, revoked=revoked,
                )
        else:
            if device not in cameras():
                raise CaptureError("The selected camera is unavailable.")
            await _read_frames(["v4l2src", f"device={device}", "!", "decodebin"],
                               stopped, frame, interval)

    asyncio.run(run())
