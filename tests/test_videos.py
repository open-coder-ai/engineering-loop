"""Tests that each video in docs/videos/src has its mp4, gif and poster, a gif of at most 3 MB, and a fresh hash."""
import hashlib
import json
import os
import re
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
