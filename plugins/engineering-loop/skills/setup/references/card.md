# Setup step 0.2: the card, its changes, and where a larger project's specs go

Part of `engineering-loop:setup`. Nothing is made or saved before the person's yes.

**A run (not `idea-to-pr`).**
1. Run `python "[plugin scripts path]/onboard.py" card --name [feature]`. Show the person what stands between its two
   marks, whole and as it is. Its last line is the question; the points of the setup message that the card does not name go
   into the same message.
2. They change something: run the same line with the change added, one or more of `--specs [folder]` (another folder for
   the notes), `--test-command "[command]"` (`none`: no tests yet) and `--git-hooks no`. It prints only the changed lines
   and the question: show them and ask again. Exit 1: it says why that cannot be done; tell the person and ask for another
   answer. Never go on with the default by yourself.
3. Start setup only on a yes to what they saw last. Give `onboard.py run` the words the card printed after "On yes".
   A no: stop. Nothing was made.

**`idea-to-pr`.** Run `python "[plugin scripts path]/onboard.py" card --project` and show its lines. Ask where the specs go:
with gh signed in, recommend a private GitHub repo `<owner>/<project>-specs` made with gh (`--remote github`); else a clone
with an ssh remote (`--specs [clone]`). A clone whose remote is a path or `file://` is no answer.
