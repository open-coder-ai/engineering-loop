"""Tests that each video in docs/videos/src has its mp4, gif and poster, a gif of at most 3 MB, a fresh hash, and a
first frame that is the drawn title, not a black fade-in."""
import hashlib
import json
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VIDEOS = os.path.join(ROOT, "docs", "videos")
KIT = ("tools/make_videos.mjs", "tools/make_video_templates.mjs", "docs/assets/palette.json")
GIF_LIMIT = 3 * 1024 * 1024


def source_hash(name):
    """Return the hash tools/make_videos.mjs records for a video: its source file, then the kit's files."""
    files = [f"docs/videos/src/{name}.json", *KIT]
    data = []
    for path in files:
        with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
            data.append(handle.read())
    return hashlib.sha256("\0".join(data).encode("utf-8")).hexdigest()


def first_frame(path):
    """Return the first frame of a GIF as (width, height, list of (r, g, b) per pixel); standard library only."""
    with open(path, "rb") as handle:
        data = handle.read()
    width, height, flags = int.from_bytes(data[6:8], "little"), int.from_bytes(data[8:10], "little"), data[10]
    pos = 13
    table = [tuple(data[pos + 3 * i:pos + 3 * i + 3]) for i in range(2 << (flags & 7))] if flags & 0x80 else []
    pos += 3 * len(table)
    while data[pos] != 0x2C:  # skip extension blocks up to the first image
        pos += 2
        while data[pos]:
            pos += data[pos] + 1
        pos += 1
    local = data[pos + 9]
    pos += 10
    if local & 0x80:
        table = [tuple(data[pos + 3 * i:pos + 3 * i + 3]) for i in range(2 << (local & 7))]
        pos += 3 * len(table)
    size, pos, chunks = data[pos], pos + 1, []
    while data[pos]:
        chunks.append(data[pos + 1:pos + 1 + data[pos]])
        pos += data[pos] + 1
    bits, nbits, code_size, clear = int.from_bytes(b"".join(chunks), "little"), 0, size + 1, 1 << size
    total, out, entries, prev = len(b"".join(chunks)) * 8, [], [], None
    while nbits + code_size <= total and len(out) < width * height:
        code = (bits >> nbits) & ((1 << code_size) - 1)
        nbits += code_size
        if code == clear:
            entries, code_size, prev = [[i] for i in range(clear)] + [[], []], size + 1, None
            continue
        if code == clear + 1:
            break
        item = entries[code] if code < len(entries) else prev + prev[:1]
        out.extend(item)
        if prev is not None:
            entries.append(prev + item[:1])
            if len(entries) == 1 << code_size and code_size < 12:
                code_size += 1
        prev = item
    return width, height, [table[i] for i in out[:width * height]]


def luminance(rgb):
    """Return the relative brightness of an (r, g, b) colour, 0 to 255."""
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def names():
    """Return the video names: one per source file."""
    return sorted(f[:-5] for f in os.listdir(os.path.join(VIDEOS, "src")) if f.endswith(".json"))


class VideoTests(unittest.TestCase):
    def test_there_is_a_video(self):
        self.assertIn("how-it-works", names())
        self.assertIn("start-a-project", names())

    def test_the_install_video_is_there_and_at_most_45_seconds_long(self):
        self.assertIn("install", names())
        with open(os.path.join(VIDEOS, "src", "install.json"), encoding="utf-8") as handle:
            total = sum(scene["seconds"] for scene in json.load(handle)["scenes"])
        self.assertTrue(20 <= total <= 35, f"install is {total} s")

    def test_a_run_is_a_video(self):
        self.assertIn("a-run", names())

    def test_each_video_has_its_files(self):
        for name in names():
            for ext in ("mp4", "gif", "png"):
                self.assertTrue(os.path.isfile(os.path.join(VIDEOS, f"{name}.{ext}")), f"{name}.{ext} is missing")

    def test_each_gif_is_at_most_3_mb(self):
        for name in names():
            size = os.path.getsize(os.path.join(VIDEOS, f"{name}.gif"))
            self.assertLessEqual(size, GIF_LIMIT, f"{name}.gif is {size} bytes")

    def test_each_source_hash_is_recorded_and_fresh(self):
        with open(os.path.join(VIDEOS, "hashes.json"), encoding="utf-8") as handle:
            recorded = json.load(handle)
        for name in names():
            self.assertIn(name, recorded, f"{name} has no recorded hash: run node tools/make_videos.mjs {name}")
            self.assertEqual(recorded[name]["source"], source_hash(name),
                             f"{name}.json or the kit changed: run node tools/make_videos.mjs {name}")

    def test_each_video_is_at_most_45_seconds(self):
        for name in names():
            with open(os.path.join(VIDEOS, "src", f"{name}.json"), encoding="utf-8") as handle:
                total = sum(scene["seconds"] for scene in json.load(handle)["scenes"])
            self.assertLessEqual(total, 45, f"{name} is {total} s")

    def test_each_gif_opens_on_its_drawn_title_not_a_black_frame(self):
        with open(os.path.join(ROOT, "docs", "assets", "palette.json"), encoding="utf-8") as handle:
            palette = json.load(handle)
        paper = tuple(int(palette["paper"][i:i + 2], 16) for i in (1, 3, 5))
        for name in names():
            _, _, pixels = first_frame(os.path.join(VIDEOS, f"{name}.gif"))
            mean = sum(luminance(p) for p in pixels) / len(pixels)
            ink = sum(1 for p in pixels if luminance(p) > 180) / len(pixels)
            self.assertTrue(mean > luminance(paper) + 6 or ink > 0.005,
                            f"{name}.gif opens on a blank frame (mean {mean:.1f}, text pixels {ink:.4f})")


if __name__ == "__main__":
    unittest.main()
