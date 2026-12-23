"""Tests that each video in docs/videos/src has its mp4 of at most 3 MB, a fresh hash, and two moving pictures of real
text (wide, and narrow for phones) that pages show in its place."""
import hashlib
import json
import os
import re
import sys
import unittest
from pathlib import Path
from xml.etree import ElementTree

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VIDEOS = os.path.join(ROOT, "docs", "videos")
KIT = ("tools/make_videos.mjs", "tools/make_video_templates.mjs", "tools/make_video_svg.mjs", "docs/assets/mould.mjs",
       "docs/assets/palette.json")
MP4_LIMIT, SVG_LIMIT = 3 * 1024 * 1024, 20_000
FORMS = {"": "838", "-narrow": "358"}
LINGER, FADE = 2, 0.35  # as in tools/make_video_svg.mjs: the last scene stands longer, and the title fades in again
SVG = "{http://www.w3.org/2000/svg}"
DOWNLOAD = "[Download this video (mp4)](videos/{}.mp4?raw=true)"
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
            for file in (f"{name}.mp4", f"{name}.svg", f"{name}-narrow.svg"):
                self.assertTrue(os.path.isfile(os.path.join(VIDEOS, file)), f"{file} is missing")

    def test_each_mp4_is_at_most_3_mb_and_each_picture_is_small(self):
        for name in names():
            for file, limit in ((f"{name}.mp4", MP4_LIMIT), (f"{name}.svg", SVG_LIMIT),
                                (f"{name}-narrow.svg", SVG_LIMIT)):
                size = os.path.getsize(os.path.join(VIDEOS, file))
                self.assertLessEqual(size, limit, f"{file} is {size} bytes")

    def test_no_gif_and_no_poster_is_left_behind(self):
        self.assertEqual([f for f in os.listdir(VIDEOS) if f.endswith((".gif", ".png"))], [])

    def test_each_page_shows_the_moving_picture_with_its_narrow_form_and_an_alt_that_names_the_steps(self):
        for page in ("README.md", "docs/videos.md", "docs/quick-start.md"):
            text = read(page)
            shown = PICTURE.findall(text)
            self.assertTrue(shown, page)
            self.assertEqual(len(shown), len(re.findall(r'<img src="[^"]*videos/[^"]+"', text)), page)
            for narrow, wide, alt in shown:
                self.assertEqual(narrow, wide, f"{page}: {wide} has another video's narrow form")
                for scene in read_json(f"docs/videos/src/{wide}.json")["scenes"]:
                    self.assertIn(scene.get("head", scene.get("text")), alt, f"{page}: {wide}")

    def test_no_page_links_an_mp4_but_by_the_download_line(self):
        """GitHub shows only "View raw" for a video file in a repository, so a link to one is a dead end."""
        pages = ["README.md"] + [path.relative_to(ROOT).as_posix() for path in Path(ROOT, "docs").rglob("*.md")]
        self.assertIn("docs/quick-start.md", pages)
        for page in pages:
            text = read(page)
            if page == "docs/videos.md":
                for name in names():
                    self.assertEqual(text.count(DOWNLOAD.format(name)), 1, name)
                    text = text.replace(DOWNLOAD.format(name), "")
            self.assertEqual(re.findall(r'(?:\]\(|href="|src=")[^)"\s]*\.mp4[^)"\s]*', text), [], page)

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

    def test_each_scene_is_in_both_pictures_with_its_seconds(self):
        for name in names():
            scenes = read_json(f"docs/videos/src/{name}.json")["scenes"]
            seconds = [scene["seconds"] for scene in scenes]
            total = sum(seconds) + LINGER + FADE
            for form in FORMS:
                code, groups = picture(name, form)
                self.assertEqual([float(g.get("data-seconds")) for g in groups[:-1]], seconds, name + form)
                for i, scene in enumerate(scenes):
                    self.assertIn(letters(scene.get("head", scene.get("text"))), said(groups[i]), name + form)
                    self.assertIn(f".s{i}{{animation:k{i} {round(total, 2):g}s linear infinite}}", code, name + form)
                    if i:  # it appears when the scenes before it have had their seconds
                        start = round(100 * sum(seconds[:i]) / total, 3)
                        self.assertIn(f"@keyframes k{i}{{0%,{start:g}%{{opacity:0}}", code, name + form)

    def test_the_two_forms_hold_the_same_words(self):
        for name in names():
            wide, narrow = ([said(group) for group in picture(name, form)[1]] for form in FORMS)
            self.assertEqual(wide, narrow, name)

    def test_reduced_motion_shows_one_still_list_of_the_steps(self):
        for name in names():
            scenes = read_json(f"docs/videos/src/{name}.json")["scenes"]
            for form in FORMS:
                code, groups = picture(name, form)
                self.assertIn("@media (prefers-reduced-motion:reduce){.sc,.bar{display:none}.still{display:inline}}",
                              code, name + form)
                self.assertEqual(groups[-1].get("class"), "still", name + form)
                for scene in scenes[1:]:
                    self.assertIn(letters(scene["head"]), said(groups[-1]), name + form)

    def test_the_pictures_are_real_text_at_real_size_and_load_nothing(self):
        for name in names():
            for form, width in FORMS.items():
                code, _ = picture(name, form)
                drawing = ElementTree.fromstring(code)
                self.assertEqual(drawing.get("width"), width, name + form)
                for element in drawing.iter(f"{SVG}text"):  # one unit a pixel at this width
                    least = 14 if element.get("class") == "label" else 17
                    self.assertGreaterEqual(int(element.get("font-size")), least, name + form)
                for banned in ("<script", "<animate", "foreignObject", "<image", "@import", "href=", "https://"):
                    self.assertNotIn(banned, code, name + form)


def letters(text):
    """Return a text without its spaces, as lines broken at different places hold the same letters."""
    return "".join(text.split())


def said(group):
    """Return the letters of a group's words, in order."""
    return letters("".join("".join(element.itertext()) for element in group.iter(f"{SVG}text")))


def picture(name, form):
    """Return a video's moving picture: its text, and its groups (each scene in order, then the still list)."""
    code = read(f"docs/videos/{name}{form}.svg")
    groups = [g for g in ElementTree.fromstring(code).findall(f"{SVG}g")
              if g.get("class") == "still" or g.get("data-seconds")]
    return code, groups


PICTURE = re.compile(r'<picture><source media="\(max-width: 600px\)" srcset="(?:docs/)?videos/([\w-]+)-narrow\.svg">'
                     r'<img src="(?:docs/)?videos/([\w-]+)\.svg" width="100%" alt="([^"]+)"></picture>\n')


def read(path):
    """Return the text of a file under the repository root."""
    with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
        return handle.read()


class VideoPageTests(unittest.TestCase):
    ORDER = ["how-it-works", "install", "start-a-project", "a-run", "check-and-merge"]

    def test_the_how_it_works_still_list_does_not_repeat_the_picture_above_it(self):
        first = read_json("docs/videos/src/how-it-works.json")["scenes"][0]
        self.assertEqual((first["card"]["text"], first["card"]["gold"]), ("How it works", "works"))
        self.assertEqual(first["text"], "One idea. One plan. One pull request.")

    def test_the_videos_are_the_five_in_the_page_order(self):
        self.assertEqual(sorted(self.ORDER), names())

    def test_the_page_shows_each_video_in_order_with_its_download_line_under_it(self):
        text = read("docs/videos.md")
        self.assertEqual([wide for _, wide, _ in PICTURE.findall(text)], self.ORDER)
        self.assertEqual(re.findall(r"\[Download this video \(mp4\)\]\(videos/([\w-]+)\.mp4", text), self.ORDER)
        headings = re.findall(r"^## (.+)$", text, re.M)
        self.assertEqual(len(headings), len(self.ORDER))

    def test_every_link_and_picture_on_the_page_resolves(self):
        for target in re.findall(r'(?:\]\(|src="|srcset="|href=")([^)"\s]+)', read("docs/videos.md")):
            self.assertTrue(os.path.isfile(os.path.join(ROOT, "docs", target.removesuffix("?raw=true"))), target)

    def test_the_target_of_every_video_link_and_picture_on_every_page_is_a_file(self):
        """A link that leads nowhere is how a video came to show only "View raw": each target is checked, not only
        that the picture loads."""
        for page, folder in (("README.md", ""), ("docs/quick-start.md", "docs"), ("docs/videos.md", "docs")):
            targets = re.findall(r'(?:\]\(|src="|srcset="|href=")([^)"\s#]*videos[^)"\s#]*)', read(page))
            self.assertTrue(targets, page)
            for target in targets:
                self.assertTrue(os.path.isfile(os.path.join(ROOT, folder, target.removesuffix("?raw=true"))),
                                f"{page}: {target}")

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
            shown = f'<img src="videos/{name}.svg" width="100%"'
            self.assertEqual(text.count(shown), 1, name)
            end = text.index("</picture>", text.index(shown))
            self.assertEqual(end < text.index(heading) < end + 100, True, name)

    def test_the_docs_index_lists_the_videos_page(self):
        self.assertIn("(videos.md)", read("docs/README.md"))


if __name__ == "__main__":
    unittest.main()
