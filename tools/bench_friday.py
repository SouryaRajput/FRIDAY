"""Local repeatable UI fixtures. Run via python -m tools.bench_friday."""

import resource
import time
from statistics import median

import pytesseract
from PIL import Image, ImageDraw, ImageFont

from Core.perception import recognize
from Core.router.hybrid_router import router


def bench(label, callback, n=20):
    times = []
    start, cpu = time.perf_counter(), time.process_time()
    for i in range(n):
        tick = time.perf_counter()
        callback(i)
        times.append((time.perf_counter() - tick) * 1000)
    print(
        label,
        "median/p95 ms",
        round(median(times), 2),
        round(sorted(times)[int(n * 0.95) - 1], 2),
        "process CPU %",
        round(100 * (time.process_time() - cpu) / (time.perf_counter() - start)),
        "peak MiB",
        round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024),
        flush=True,
    )


def desktop():
    bench(
        "route",
        lambda i: router.route(
            [
                "Make a trip to Ladakh",
                "Push and deploy to Vercel",
                "Fix the error on screen",
                "Open Firefox",
            ][i % 4]
        ),
        100,
    )
    labels = [
        "Dashboard",
        "Logs",
        "Events",
        "Activity",
        "Overview",
        "Settings",
        "Dismiss",
        "Retry",
        "Details",
        "Refresh",
    ]
    font = ImageFont.truetype("DejaVuSans.ttf", 22)

    def fixture(i, size):
        img = Image.new("L", size, 255 if i % 2 else 24)
        draw = ImageDraw.Draw(img)
        for j in range(5):
            draw.text(
                (30, 15 + 46 * j),
                labels[(i + j) % 10],
                font=font,
                fill=20 if i % 2 else 255,
            )
        draw.text((235, 15), f"Service {i}", font=font, fill=20 if i % 2 else 255)
        return img

    def old(img):
        return pytesseract.image_to_data(
            img, output_type=pytesseract.Output.DICT, config="--psm 11", timeout=10
        )

    small = [fixture(i, (450, 260)) for i in range(20)]
    full = [fixture(i, (1280, 800)) for i in range(20)]
    bench("pytesseract region", lambda i: old(small[i]))
    correct = []

    def check(i):
        data = recognize(small[i], lambda: old(small[i]))
        for j in range(5):
            indices = [
                k for k, t in enumerate(data["text"]) if t == labels[(i + j) % 10]
            ]
            correct.append(
                len(indices) == 1 and abs(data["top"][indices[0]] - 15 - j * 46) < 16
            )

    bench("persistent region", check)
    print("OCR fixture labels located", sum(correct), "/", len(correct))
    bench("persistent sparse full", lambda i: recognize(full[i], lambda: old(full[i])))
    bench("cached sparse full", lambda i: recognize(full[-1], lambda: old(full[-1])))
    import queue

    import numpy as np

    from voice import tts

    tts.audio_queue = queue.Queue()

    def ack(i):
        phrase = ["Checking that.", "On it."][i % 2]
        assert tts._kitten_cache(phrase).exists()
        tts.speak_audio(phrase)
        stream = tts.audio_queue.get(timeout=2)[0]
        while True:
            chunk = stream.get(timeout=2)
            assert chunk
            if np.abs(np.frombuffer(chunk, dtype="<f4")).max() > 0.01:
                break
        tts.audio_queue.task_done()

    bench("cached acknowledgement to non-silent PCM (no device)", ack)


if __name__ == "__main__":
    desktop()
