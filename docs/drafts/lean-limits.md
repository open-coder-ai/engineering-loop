# Draft: what it does not protect you against

For `README.md` and `docs/`, with 0.4.0. The full lists stay [`SECURITY.md`](../../SECURITY.md) and
[`docs/gate-layers.md`](../gate-layers.md); this is the short form in plain words, with nothing they do not say.

## What it does not protect you against

The loop has a guard. It reads each command and file change before it happens, and stops the known wrong ones: a
forced push, a push to your main branch, skipping your git checks. It is built for an agent that makes mistakes.

- **An agent that tries to get around it.** The guard reads text. A command hidden inside a script, built while it
  runs, or started by another program is not seen. It is not a sandbox.
- **Tools it is not told about.** A tool that writes files and is not on the guard's list is not checked.
- **Your tests and your code.** They run on your machine, as you. They can read your files and use your network and
  your sign-ins.
- **Every secret.** A secret split into parts or encoded can pass.
- **Text that tries to steer the agent.** An issue, a comment or a file can carry instructions. The loop treats them
  as things to read and cleans some hidden text. That lowers the risk; it does not remove it.
- **You, or someone at your keyboard.** The guard does not stop a person, and git hooks can be switched off.
- **GitHub.** Protect your main branch there. The loop's checks run on your machine.
- **The plugin itself.** Installing it runs code from this repository's main branch. Releases are not signed.
  Read what changed before you update.
