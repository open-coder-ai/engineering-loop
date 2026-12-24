# Draft: README text for 0.4.0

A draft. It describes 0.4.0 and goes into `README.md` only when that version is whole. Until then `README.md` is
right about what you can install.

---

# Open Coder Engineering Loop

**Ask for a change. A program checks what was built. You merge one pull request.**

A plugin for coding agents. Pre-release.

## Quick start

    /plugin marketplace add open-coder-ai/engineering-loop
    /plugin install engineering-loop@engineering-loop

    /engineering-loop:run make slugify join words with hyphens

> **Is it a stranger's code?** Take care before you use this plugin on it. Code you don't know can hold text and files made to trick tools and AI agents, not only people. The loop works in the project: it runs the project's tests and commands with your rights. Its guard stops many dangerous commands, not all of them.
> - Know where the code comes from and what it is, before you start.
> - Open it in a throwaway place, such as a container or a cloud session, not beside your own files and keys.
> - Keep this plugin up to date.

What the guard does not see is listed under [what it does not protect you against](#what-it-does-not-protect-you-against).
The full list is in `lean-limits.md`.

## What happens

1. **It says who will build.** One line: a small model for a small change, a middle model for the rest, and why. One
   word from you changes it.
2. **It builds in one go.** Nothing stops to ask you for an approval.
3. **A program checks the work.** It runs your old tests as they stood before the change. It runs the new tests twice:
   they must fail without the change and pass with it. It looks for files you did not ask for, for secrets, and for a
   new package your request did not name.
4. **It tells you what is proven.** Every sentence of your request gets one of three answers: *done, shown by* a
   named test; *not shown*, and why; or *not done*, and why. While a line is open, a program looks at its last words
   and sends them back when they leave that line out.
5. **You merge.** One pull request. The agent never merges.

With a broken old test or a secret there is no pull request. It says what is wrong and where the work is.

If your project has no tests, every line says *not shown*. That is the honest answer.

## A second reader

A fresh agent reads the change when it touches sign-in or rights, secrets, data or a public interface, or every time
if you ask (`--care`, or your settings). It is asked first for cases nobody handled. It reads; it cannot run anything.
On other changes **nobody reads the code but its author**, unless you ask.

## What it cannot do

- It does not know what you meant. A sentence understood the wrong way can be built, tested and shown that way. Read
  the pull request.
- A test that passes shows that case, not every case.
- It is a guard against mistakes, not a sandbox. See [what it does not protect you against](#what-it-does-not-protect-you-against).

## Bigger work

`--full` gives the longer path with a brief you approve, a plan, tests locked before the code, and fresh agents that
review and verify. `idea-to-pr` splits a large idea into items. Both work as before.

The full path reads files of the plugin, and Claude Code asks before it does, unless setup's `Read` rule or your own
rule for the plugin's folder is set.
