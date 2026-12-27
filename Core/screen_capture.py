import os
import sys
import shutil
import tempfile
import subprocess
from PIL import Image


def capture_screen(region=None) -> str:
    """
    Capture the current screen across Linux (Wayland / X11) and macOS.
    Returns the file path of the captured screenshot.
    """
    tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
    tmp_path = tmp.name
    tmp.close()

    # 1. macOS screencapture
    if sys.platform == "darwin" and shutil.which("screencapture"):
        try:
            subprocess.run(["screencapture", "-x", tmp_path], check=True, capture_output=True)
            if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 0:
                return tmp_path
        except Exception:
            pass

    # 2. Linux Wayland (grim)
    if shutil.which("grim"):
        try:
            args = ["grim", "-l", "1"]
            if region:
                x, y, width, height = region
                args.extend(["-g", f"{x},{y} {width}x{height}"])
            subprocess.run([*args, tmp_path], check=True, capture_output=True, timeout=5)
            if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 0:
                return tmp_path
        except Exception:
            pass

    if region:
        return tmp_path

    # 3. Linux X11 (import from ImageMagick or scrot)
    if shutil.which("scrot"):
        try:
            subprocess.run(["scrot", tmp_path], check=True, capture_output=True)
            if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 0:
                return tmp_path
        except Exception:
            pass

    if shutil.which("import") and os.environ.get("DISPLAY"):
        try:
            subprocess.run(["import", "-window", "root", tmp_path], check=True, capture_output=True)
            if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 0:
                return tmp_path
        except Exception:
            pass

    # 4. Universal PIL ImageGrab fallback
    try:
        from PIL import ImageGrab
        im = ImageGrab.grab()
        im.save(tmp_path)
        return tmp_path
    except Exception as e:
        print(f"[SCREEN CAPTURE ERROR] Fallback capture failed: {e}")

    return tmp_path
