# The README's demo

The animation on the [README](../README.md) is a real terminal capture, not a mock-up. `docs/assets/demo.json` holds the
output of three real commands (`onboard.py doctor`, `onboard.py status` and `dry_run.py start`), run on Linux in a
throwaway folder. Three things were replaced in it, and `demo.json` says so: the folder's path, the dry run's sandbox path
and the GitHub login. The dry run's output is cut after its first lines.

`docs/assets/demo.svg` shows each line in turn and loops; where animation is off or unsupported, and for
`prefers-reduced-motion`, all of it shows at once. `docs/assets/demo-static.svg` is the still version.

To capture again and redraw (the capture needs `git` and a signed-in `gh`; the redraw needs nothing):

```
python3 tools/make_demo.py capture
python3 tools/make_demo.py render
python3 tools/make_demo.py check
```

The picture above the demo, `docs/assets/answer-once.png`, is drawn from `docs/assets/answer-once.json` by the same
renderer as the other figures (`node docs/assets/engineering-loop.mjs answer-once`).

## Screen video

<!-- SCREEN VIDEO SLOT: paste a GitHub-hosted mp4 link, or an embedded video, on the line below this comment. -->

**Slot: not recorded yet.** A screen video of a real Claude Code run needs the owner's screen. When it exists, put its
link or embedded video here and in the README's slot.
