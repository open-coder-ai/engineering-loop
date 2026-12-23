"""Tests that each video in docs/videos/src has its mp4 of at most 3 MB, a fresh hash, and a card of real text that
says its title and length and links to it."""
import hashlib
import json
import os
import re
import sys
import unittest
from xml.etree import ElementTree

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VIDEOS = os.path.join(ROOT, "docs", "videos")
KIT = ("tools/make_videos.mjs", "tools/make_video_templates.mjs", "docs/assets/mould.mjs",
       "docs/assets/palette.json")
MP4_LIMIT, CARD_LIMIT = 3 * 1024 * 1024, 20_000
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
            for ext in ("mp4", "svg"):
                self.assertTrue(os.path.isfile(os.path.join(VIDEOS, f"{name}.{ext}")), f"{name}.{ext} is missing")

    def test_each_mp4_is_at_most_3_mb_and_each_card_is_small(self):
        for name in names():
            for ext, limit in (("mp4", MP4_LIMIT), ("svg", CARD_LIMIT)):
                size = os.path.getsize(os.path.join(VIDEOS, f"{name}.{ext}"))
                self.assertLessEqual(size, limit, f"{name}.{ext} is {size} bytes")

    def test_no_gif_and_no_poster_is_left_behind(self):
        self.assertEqual([f for f in os.listdir(VIDEOS) if f.endswith((".gif", ".png"))], [])

    def test_each_card_on_the_pages_links_to_its_own_mp4_with_no_caption_under_it(self):
        """A card is a picture: it links to its own mp4 (the blob page, not a raw link; whether GitHub plays it there is
        unmeasured). The card says to watch it, so no line under it says so again."""
        pattern = re.compile(r'<a href="([^"]+)\.mp4"><img src="([^"]+)\.svg"[^>]*></a></p>\n')
        for page in ("README.md", "docs/videos.md", "docs/quick-start.md"):
            with open(os.path.join(ROOT, *page.split("/")), encoding="utf-8") as handle:
                text = handle.read()
            gifs = re.findall(r'<img src="([^"]*videos/[^"]+\.svg)"', text)
            self.assertTrue(gifs, page)
            found = pattern.findall(text)
            self.assertEqual(len(found), len(gifs), f"{page}: a card is not wrapped in a link to an mp4")
            for mp4, gif in found:
                self.assertEqual(mp4, gif, f"{page}: {gif} links to another video")
            self.assertNotIn("Full video", text, page)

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

    def test_each_card_says_its_videos_title_and_length_in_real_text(self):
        for name in names():
            scenes = read_json(f"docs/videos/src/{name}.json")["scenes"]
            with open(os.path.join(VIDEOS, f"{name}.svg"), encoding="utf-8") as handle:
                code = handle.read()
            drawing = ElementTree.fromstring(code)
            self.assertEqual(drawing.get("width"), "838", name)
            words = [element for element in drawing.iter() if element.tag.endswith("}text")]
            said = ["".join(element.itertext()) for element in words]
            seconds = int(sum(scene["seconds"] for scene in scenes))
            title = scenes[0].get("card", scenes[0])["text"]
            self.assertEqual(said, [scenes[0]["eyebrow"], title, f"Watch, {seconds} seconds"], name)
            for element in words:  # as shown in an 838 px column, one unit a pixel
                least = 14 if element.get("class") == "label" else 17
                self.assertGreaterEqual(int(element.get("font-size")), least, name)
            self.assertIn("<circle ", code, f"{name}: no play sign")
            for banned in ("foreignObject", "<image", "@import", "href=", "https://"):
                self.assertNotIn(banned, code, name)


def read(path):
    """Return the text of a file under the repository root."""
    with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
        return handle.read()


class VideoPageTests(unittest.TestCase):
    ORDER = ["how-it-works", "install", "start-a-project", "a-run", "check-and-merge"]

    def test_the_how_it_works_card_does_not_repeat_the_picture_above_it(self):
        first = read_json("docs/videos/src/how-it-works.json")["scenes"][0]
        self.assertEqual((first["card"]["text"], first["card"]["gold"]), ("How it works", "works"))
        self.assertEqual(first["text"], "One idea. One plan. One pull request.")

    def test_the_videos_are_the_five_in_the_page_order(self):
        self.assertEqual(sorted(self.ORDER), names())

    def test_the_page_links_each_video_in_order_as_a_card_wrapped_in_a_link_to_its_mp4(self):
        text = read("docs/videos.md")
        found = re.findall(r'<a href="videos/([^"]+)\.mp4"><img src="videos/([^"]+)\.svg" width="100%"', text)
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
            gif = f'<p><a href="videos/{name}.mp4"><img src="videos/{name}.svg" width="100%"'
            self.assertEqual(text.count(gif), 1, name)
            self.assertEqual(text.index(gif) < text.index(heading) < text.index(gif) + 300, True, name)

    def test_the_docs_index_lists_the_videos_page(self):
        self.assertIn("(videos.md)", read("docs/README.md"))


if __name__ == "__main__":
    unittest.main()
