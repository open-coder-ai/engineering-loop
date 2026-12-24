# A model with a tool that can do too much
model-tool-power | CWE-269 | OWASP LLM03:2026 Excessive Agency, read 2026-12-24
How they get in: they steer the model, which already holds a tool that runs anything or acts for everyone.
Build so: give narrow tools for the task only, each acting with the signed-in user's rights, checked in code. Ask a person before an action that sends, pays, deletes or cannot be undone.
Attack test: the model asks to delete another user's order, to call a tool not listed, to send money unconfirmed: all refused by code. Reading the user's own orders without asking passes.
Reviewer asks: is every tool the model can call narrow, checked against the user's rights, and confirmed by a person if it cannot be undone?
In plain words: a tricked assistant could delete, send or spend things that are yours.
