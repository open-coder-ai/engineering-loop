# Setup step 1: folder mode

Part of `engineering-loop:setup`.

Ask the person which folder will hold the loop's own state files (approval.json,
tests-lock.json; their specs folder, which may be outside the project folder), then run `python
"${CLAUDE_SKILL_DIR}/../../scripts/loop_paths.py" set --folder <folder> --specs-folder <specs folder>`. Show the
person the notice it prints, word for word, and tell them to keep the anchor it names: the loop's checks mean
nothing without it. Say that folder mode finds a change to their files at a stage end and refuses none when it is
written; the hook refuses only a write to the loop's own state files in the specs folder and a delete of a folder
holding them. Setup always asks for the specs folder: `set --folder <folder>` refuses without one. Also say that the guards named under *git init* (`SKILL.md` step 1) are absent in it. Then stop and report: the steps after this one need a
git repository in the production folder. In a plain folder that has folder mode recorded,
`loop_paths.py set --specs <folder>`, `loop_paths.py identity`, `loop_gate.py git-hooks status` and
`loop_gate.py git-hooks install` each exit 0, "not applicable in folder mode", and make nothing, and
`onboard.py status` says folder mode is recorded (exit 0) instead of asking about git again.
Say that folder mode is recorded and that the specs repo, the settings file and the git hooks are not set up for
a plain folder yet. Run none of them and do not work round the refusal.
