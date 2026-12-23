"""Tests that each video in docs/videos/src has its mp4, gif and poster, a gif of at most 3 MB, a fresh hash, and a
first frame that is the drawn title, not a black fade-in."""
import hashlib
import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VIDEOS = os.path.join(ROOT, "docs", "videos")
KIT = ("tools/make_videos.mjs", "tools/make_video_templates.mjs", "docs/assets/mould.mjs",
       "docs/assets/palette.json")
GIF_LIMIT = 3 * 1024 * 1024
sys.path.insert(0, os.path.join(ROOT, "tools"))
import capture_onboard


def read_json(path):
    """Return the parsed JSON file at a path under the repository root."""
    with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
        return json.load(handle)


def captures_used(name):
    """Return the sorted keys of the captured outputs a video's lines show: an onboard capture's name, or
    "gate: <command>" for a line the gate refuses."""
    scenes = read_json(f"docs/videos/src/{name}.json")["scenes"]
    lines = [line for scene in scenes for line in scene.get("lines", [])]
    return sorted({line["capture"] if "capture" in line else f"gate: {line['gate']}"
                   for line in lines if "capture" in line or "gate" in line})


def source_hash(name):
    """Return the hash tools/make_videos.mjs records for a video: its source file, then the kit's files, then the
    captured output of each onboard command and gate refusal its lines show (docs/videos/captured.json)."""
    files = [f"docs/videos/src/{name}.json", *KIT]
    data = []
    for path in files:
        with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
            data.append(handle.read())
    keys = captures_used(name)
    digest = hashlib.sha256("\0".join(data).encode("utf-8")).hexdigest()
    if keys:
        kept = read_json("docs/videos/captured.json")
        digest = hashlib.sha256("\0".join([digest, *(kept[key] for key in keys)]).encode("utf-8")).hexdigest()
    return digest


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

    def test_each_gif_on_the_pages_links_to_its_own_mp4_with_a_caption(self):
        """A GIF has no controls: it links to its own mp4 (the blob page, not a raw link; whether GitHub plays it there is
        unmeasured) with a caption."""
        caption = "\u25b6 Full video: click to open it."
        pattern = re.compile(r'<a href="([^"]+)\.mp4"><img src="([^"]+)\.gif"[^>]*></a></p>\n\n(.*)')
        for page in ("README.md", "docs/videos.md", "docs/quick-start.md"):
            with open(os.path.join(ROOT, *page.split("/")), encoding="utf-8") as handle:
                text = handle.read()
            gifs = re.findall(r'<img src="([^"]+\.gif)"', text)
            self.assertTrue(gifs, page)
            found = pattern.findall(text)
            self.assertEqual(len(found), len(gifs), f"{page}: a GIF is not wrapped in a link to an mp4")
            for mp4, gif, line in found:
                self.assertEqual(mp4, gif, f"{page}: {gif} links to another video")
                self.assertEqual(line, caption, f"{page}: {gif} has no caption under it")

    def test_each_source_hash_is_recorded_and_fresh(self):
        with open(os.path.join(VIDEOS, "hashes.json"), encoding="utf-8") as handle:
            recorded = json.load(handle)
        for name in names():
            self.assertIn(name, recorded, f"{name} has no recorded hash: run node tools/make_videos.mjs {name}")
            self.assertEqual(recorded[name]["source"], source_hash(name),
                             f"{name}.json or the kit changed: run node tools/make_videos.mjs {name}")

    def test_a_captured_line_names_a_real_capture_and_has_no_typed_output(self):
        for name in names():
            for scene in read_json(f"docs/videos/src/{name}.json")["scenes"]:
                for line in scene.get("lines", []):
                    if "capture" in line:
                        self.assertIn(line["capture"], capture_onboard.capture.__doc__, f"{name}: {line['capture']}")
                        self.assertNotIn("gate", line, f"{name}: a capture line is also a gate line")
                    if "capture" in line or "gate" in line:
                        self.assertNotIn("out", line, f"{name}: a captured line carries typed output")

    def test_the_kept_capture_is_what_the_commands_print_now(self):
        """A changed doctor or setup message fails here until `node tools/make_videos.mjs` records it again."""
        kept = read_json("docs/videos/captured.json")
        used = {key for name in names() for key in captures_used(name)}
        self.assertEqual(used - set(kept), set(), "a video shows an output that captured.json lacks")
        live = capture_onboard.capture()
        for key in sorted(used):
            now = capture_onboard.gate_refusal(key[6:]) if key.startswith("gate: ") else live[key]
            self.assertEqual(capture_onboard.masked(kept[key]), capture_onboard.masked(now),
                             f"{key} prints something else now: run node tools/make_videos.mjs")

    def test_the_comparison_ignores_what_differs_between_machines_and_nothing_else(self):
        kept = read_json("docs/videos/captured.json")["doctor"]
        other = (kept.replace("platform: Linux runs it", "platform: Windows runs it")
                 .replace("`python3` (this is python 3.13.18)", "`py -3` (this is python 3.9.1)")
                 .replace("git version 2.43.0", "git version 2.47.1.windows.1")
                 .replace("version 0.3.34 is", "version 0.9.9 is"))
        self.assertNotEqual(kept, other)
        self.assertEqual(capture_onboard.masked(kept), capture_onboard.masked(other))
        mac = kept.replace("git version 2.43.0", "git version 2.39.5 (Apple Git-154)")
        self.assertEqual(capture_onboard.masked(kept), capture_onboard.masked(mac))
        fix = kept.replace("doctor: pass: platform: Linux runs it", "doctor: fix: platform: this system cannot run it")
        self.assertEqual(capture_onboard.masked(kept), capture_onboard.masked(fix))
        self.assertNotEqual(capture_onboard.masked(kept), capture_onboard.masked(kept.replace("gh is signed in as demo",
                                                                                           "gh is not signed in")))
        self.assertEqual(capture_onboard.masked("~\\my-app-specs"), capture_onboard.masked("~/my-app-specs"))

    def test_the_kept_captures_hold_no_path_model_session_or_personal_name(self):
        text = json.dumps(read_json("docs/videos/captured.json"))
        self.assertIsNone(re.search(r"/home|/tmp|opus|sonnet|haiku|fable|session_|claude-|[A-Z]:\\\\", text, re.I), text)
        for key, value in read_json("docs/videos/captured.json").items():
            self.assertNotIn(os.path.expanduser("~"), value, key)
            for name in (os.environ.get("USER", ""), os.environ.get("USERNAME", "")):
                if len(name) > 2:
                    self.assertNotIn(name, value, key)

    def test_the_kit_refuses_a_scene_whose_mark_is_near_the_top_of_the_frame(self):
        with open(os.path.join(ROOT, "tools", "make_video_templates.mjs"), encoding="utf-8") as handle:
            kit = handle.read()
        self.assertIn("const ABOVE = 36, BELOW = 503;", kit)
        self.assertIn("b.top<${ABOVE}||b.bottom>${BELOW}", kit)
        with open(os.path.join(ROOT, "tools", "make_videos.mjs"), encoding="utf-8") as handle:
            self.assertIn("window.fits()", handle.read())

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
            width, height, pixels = first_frame(os.path.join(VIDEOS, f"{name}.gif"))
            mean = sum(luminance(p) for p in pixels) / len(pixels)
            ink = sum(1 for p in pixels if luminance(p) > 180) / len(pixels)
            edge = [pixels[y * width + width - 1] for y in range(height)]
            self.assertLess(max(luminance(p) for p in edge), 60, f"{name}.gif has a bright line at its right edge")
            self.assertTrue(mean > luminance(paper) + 6 or ink > 0.005,
                            f"{name}.gif opens on a blank frame (mean {mean:.1f}, text pixels {ink:.4f})")


def read(path):
    """Return the text of a file under the repository root."""
    with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
        return handle.read()


class VideoPageTests(unittest.TestCase):
    ORDER = ["how-it-works", "install", "start-a-project", "a-run", "check-and-merge"]

    def test_the_videos_are_the_five_in_the_page_order(self):
        self.assertEqual(sorted(self.ORDER), names())

    def test_the_page_links_each_video_in_order_as_a_gif_wrapped_in_a_link_to_its_mp4(self):
        text = read("docs/videos.md")
        found = re.findall(r'<a href="videos/([^"]+)\.mp4"><img src="videos/([^"]+)\.gif" width="100%"', text)
        self.assertEqual(found, [(n, n) for n in self.ORDER])
        headings = re.findall(r"^## (.+)$", text, re.M)
        self.assertEqual(len(headings), len(self.ORDER))

    def test_every_link_and_picture_on_the_page_resolves(self):
        for target in re.findall(r'(?:\]\(|src="|href=")([^)"\s]+)', read("docs/videos.md")):
            self.assertTrue(os.path.isfile(os.path.join(ROOT, "docs", target)), target)

    def test_the_readme_links_the_four_process_videos_to_their_sections(self):
        text, page = read("README.md"), read("docs/videos.md")
        anchors = {a.lower().replace(" ", "-") for a in re.findall(r"^## (.+)$", page, re.M)}
        links = re.findall(r"\]\(docs/videos\.md#([^)]+)\)", text)
        self.assertEqual(links, ["install", "start-a-project", "a-run", "check-and-merge"])
        for link in links:
            self.assertIn(link, anchors)

    def test_the_quick_start_shows_the_install_and_start_videos_at_the_top_of_their_sections(self):
        text = read("docs/quick-start.md")
        for name, heading in (("install", "**1. Install"), ("start-a-project", "**2. Start")):
            gif = f'<p><a href="videos/{name}.mp4"><img src="videos/{name}.gif" width="100%"'
            self.assertEqual(text.count(gif), 1, name)
            self.assertEqual(text.index(gif) < text.index(heading) < text.index(gif) + 300, True, name)

    def test_the_docs_index_lists_the_videos_page(self):
        self.assertIn("(videos.md)", read("docs/README.md"))


if __name__ == "__main__":
    unittest.main()
