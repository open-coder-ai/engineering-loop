# Setup: the machine check

Part of `engineering-loop:setup`, step 0.1.

`onboard.py doctor` prints what this machine needs (platform, python, git, gh sign-in, network, the plugin's version
against the marketplace, whether the loop's own git reads the remotes), each line a pass or the one fix; `run`
makes the same checks first and stops, making nothing, on a fix its answers need. `onboard.py doctor --fix` is a
person's step: run it only at the app's permission prompt, whose text names each package (python3, git, gh, only
the ones that failed); it installs nothing else, and prints the one line when sudo needs a password. When gh is
signed in, git has no gh credential helper and the fetch line does not pass, the same Allow also runs
`gh auth setup-git` (never a typed command). The loop's own git uses gh's sign-in for github.com by itself.
When the person finds that gh's own sign-in report and `doctor` disagree, tell them what the quick start says under
`doctor`: `doctor` makes a real call, the one setup makes, and that call decides.
