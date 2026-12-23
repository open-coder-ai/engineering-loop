# Build: a full task (test author and implementer in separate sessions)

3. **Tests first.** Start `engineering-loop:test-author-agent`. The tests stay uncommitted, so once you have run them
   and recorded the red runs, record them and lock the record:
   `python "[plugin scripts path]/check_tests_locked.py" record --manifest
   [spec-folder]/.run/handoff/T[nn]/handover.json`, then
   `python "[plugin scripts path]/check_tests_locked.py" lock [spec-folder] --task T[nn] --manifest
   [spec-folder]/.run/handoff/T[nn]/handover.json`.
4. **Code.** Start a fresh `engineering-loop:implementer-agent`, and give it the full path of `evidence.md`.
