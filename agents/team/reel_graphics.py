"""Draw original vertical layouts for structured Reel scenes."""

from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

SIZE = (720, 1280)
INK = "#ebfaf1"
MUTED = "#95b4a7"
ACCENT = "#71edaf"
CARD = "#16332d"
EDGE = "#315b4e"
DARK = "#0b201b"
LAYOUTS = {"inbox", "chat", "listing", "handoff", "cta", "cards"}


@lru_cache(maxsize=16)
def font(size, bold=False):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    try:
        return ImageFont.truetype(name, size)
    except OSError:
        return ImageFont.load_default(size=size)


def wrap(draw, text, face, width):
    lines = []
    for paragraph in text.splitlines():
        line = ""
        for word in paragraph.split():
            candidate = f"{line} {word}".strip()
            if draw.textlength(candidate, font=face) <= width:
                line = candidate
                continue
            if line:
                lines.append(line)
                line = ""
            for char in word:
                if line and draw.textlength(line + char, font=face) > width:
                    lines.append(line)
                    line = ""
                line += char
        if line:
            lines.append(line)
    return lines


def write(draw, x, y, label, width, *, size=28, color=INK, bold=False, max_lines=3):
    face = font(size, bold)
    lines = wrap(draw, label, face, width)
    while len(lines) > max_lines and size > 15:
        size -= 1
        face = font(size, bold)
        lines = wrap(draw, label, face, width)
    for line in lines:
        draw.text((x, y), line, fill=color, font=face)
        y += size + 9
    return y


@lru_cache(maxsize=1)
def background():
    image = ImageOps.colorize(Image.linear_gradient("L").resize(SIZE), "#193b32", "#081915")
    draw = ImageDraw.Draw(image)
    for x in range(42, 720, 40):
        for y in range(47, 1280, 40):
            draw.ellipse((x, y, x + 2, y + 2), fill="#376052")
    return image


def bubble(draw, box, label, incoming):
    x, y, right, bottom = box
    color = "#20483e" if incoming else "#316448"
    draw.rounded_rectangle(box, radius=22, fill=color)
    write(draw, x + 18, y + 15, label, right - x - 36, size=25)


def split_inbox(draw, items, revealed):
    for column, label in enumerate(("Incoming", "Team chat")):
        x = 71 + 298 * column
        draw.rounded_rectangle((x, 390, x + 280, 1036), radius=31, fill=DARK, outline=EDGE, width=3)
        draw.rounded_rectangle((x + 14, 408, x + 266, 483), radius=19, fill=CARD)
        write(draw, x + 28, 427, label, 225, size=25, bold=True)
    for index, item in enumerate(items[:revealed]):
        x = 88 + 298 * (index // 2)
        y = 519 + 174 * (index % 2)
        bubble(draw, (x, y, x + 245, y + 144), item, index // 2 == 0)


def inbox(draw, items, revealed):
    box = (90, 382, 630, 1064)
    draw.rounded_rectangle(box, radius=46, fill=DARK, outline=EDGE, width=4)
    draw.rounded_rectangle((109, 401, 611, 493), radius=29, fill=CARD)
    draw.ellipse((133, 421, 178, 466), fill=ACCENT)
    draw.line((144, 444, 151, 451, 167, 433), fill=DARK, width=4)
    write(draw, 192, 431, "Team inbox", 380, size=28, bold=True)
    for index, item in enumerate(items[:revealed]):
        y = 526 + index * 123
        if y + 116 > box[3]:
            break
        left, right = (130, 533) if index % 2 == 0 else (196, 591)
        bubble(draw, (left, y, right, y + 107), item, index % 2 == 0)


def listing(draw, items, revealed):
    draw.rounded_rectangle((76, 382, 644, 1030), radius=42, fill=DARK, outline=EDGE, width=3)
    draw.rounded_rectangle((96, 402, 624, 695), radius=30, fill="#285749")
    draw.ellipse((450, 422, 530, 502), fill="#83c795")
    for x, base, height, width in ((121, 663, 157, 115), (227, 663, 221, 127),
                                    (345, 663, 188, 122), (452, 663, 134, 125)):
        draw.rounded_rectangle((x, base - height, x + width, base), radius=8, fill="#18362e")
        for dx in range(16, width - 16, 25):
            for dy in range(14, height - 12, 27):
                draw.rounded_rectangle((x + dx, base - height + dy, x + dx + 9, base - height + dy + 11),
                                       radius=2, fill="#82b99b")
    title_end = write(draw, 114, 726, items[0], 485, size=33, bold=True, max_lines=2)
    for index, item in enumerate(items[1:revealed]):
        row = max(793, title_end + 5) + index * 62
        draw.rounded_rectangle((113, row, 609, row + 51), radius=16, fill=CARD)
        write(draw, 136, row + 8, item, 448, size=26, max_lines=1)


def cards(draw, items, revealed, *, handoff=False):
    for index, item in enumerate(items[:revealed]):
        row = 399 + index * 147
        if handoff and index:
            draw.line((122, row - 27, 122, row + 9), fill=ACCENT, width=4)
        draw.rounded_rectangle((78, row, 642, row + 126), radius=27, fill=CARD, outline=EDGE, width=2)
        draw.ellipse((103, row + 35, 155, row + 87), fill=ACCENT)
        if handoff:
            write(draw, 120, row + 46, str(index + 1), 32, size=22, color=DARK, bold=True)
        else:
            draw.line((116, row + 61, 125, row + 70, 141, row + 51), fill=DARK, width=4)
        write(draw, 177, row + 30, item, 428, size=30, bold=True)


def call_to_action(draw, items, revealed):
    draw.rounded_rectangle((80, 407, 640, 1018), radius=44, fill=CARD, outline=EDGE, width=3)
    draw.rounded_rectangle((119, 454, 273, 608), radius=39, fill=ACCENT)
    draw.line((148, 526, 196, 480, 244, 526), fill=DARK, width=11, joint="curve")
    draw.rounded_rectangle((158, 526, 233, 572), radius=9, outline=DARK, width=7)
    for index, item in enumerate(items[:revealed]):
        y = 652 + index * 86
        write(draw, 124, y, item, 470, size=33 if index == 0 else 25, bold=index == 0)


def render_cards(directory: Path, scene, brand, position, total):
    items = scene["items"]
    count = max(1, len(items))
    for index in range(count):
        image = background().copy()
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((68, 70, 112, 114), radius=12, fill=ACCENT)
        draw.line((77, 94, 90, 82, 103, 94), fill=DARK, width=4, joint="curve")
        write(draw, 130, 77, brand.upper(), 458, size=26, bold=True)
        write(draw, 70, 156, scene["headline"], 580, size=54, bold=True, max_lines=3)
        draw.rounded_rectangle((71, 347, 172, 354), radius=4, fill=ACCENT)
        layout = scene["layout"]
        if layout == "inbox":
            split_inbox(draw, items, index + 1)
        elif layout == "chat":
            inbox(draw, items, index + 1)
        elif layout == "listing":
            listing(draw, items, index + 1)
        elif layout == "cta":
            call_to_action(draw, items, index + 1)
        else:
            cards(draw, items, index + 1, handoff=layout == "handoff")
        write(draw, 72, 1130, "WORKFLOW DEMO", 490, size=20, bold=True, color=MUTED)
        for segment in range(total):
            x = 74 + segment * 37
            draw.rounded_rectangle((x, 1178, x + 25, 1184), radius=3,
                                   fill=ACCENT if segment <= position else EDGE)
        image.save(directory / f"frame-{index}.png")
    return [f"frame-{index}.png" for index in range(count)]



def write_motion_manifest(directory, frames, duration):
    """Ease each newly revealed card into place and preserve readable hold time."""
    frame_time = 0.04
    transition_frames = 9
    hold = min(0.28, duration / (len(frames) * 3))
    elapsed = 0.0
    manifest = []

    def add(frame, seconds):
        manifest.extend((f"file '{frame}'", f"duration {seconds:.6f}"))

    for index, (before, after) in enumerate(zip(frames, frames[1:])):
        add(before, hold)
        elapsed += hold
        with Image.open(directory / before) as previous, Image.open(directory / after) as target:
            area = ImageChops.difference(previous, target).getbbox()
            if not area:
                continue
            patch = target.crop(area)
            for frame in range(1, transition_frames + 1):
                fraction = frame / transition_frames
                eased = 1 - (1 - fraction) ** 3
                moved = previous.copy()
                moved.paste(patch, (area[0], area[1] + round(24 * (1 - eased))))
                name = f"reveal-{index}-{frame}.png"
                Image.blend(previous, moved, eased).save(directory / name, compress_level=2)
                add(name, frame_time)
                elapsed += frame_time
    add(frames[-1], duration - elapsed)
    manifest.append(f"file '{frames[-1]}'")
    (directory / "frames.txt").write_text("\n".join(manifest) + "\n")
