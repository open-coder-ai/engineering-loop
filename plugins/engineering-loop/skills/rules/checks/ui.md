# Checks: ui

Applies when a task changes what a person sees or operates: a page, a component, a view, a style, a command's
output text.

## Plan
- List the states of each changed view: loading, empty, one item, many items, error, no permission. Say what each shows.
- Say how a person reaches the change with a keyboard alone, and what a screen reader announces.
- Name the smallest and largest screen or terminal width it must work at.

## Tests
- A test for the empty state and the error state, not only the filled one.
- Assert what the person can see or do (text, role, enabled or disabled), not the component's internal state.
- Text that comes from data: a very long value, an empty value, and markup characters, all rendered as text.

## Code
- Every control has a name a screen reader can read, is reachable by keyboard, and shows focus.
- Text from data is rendered as text, never as markup.
- Do not signal anything by colour alone. Do not remove an outline without replacing it.
- User-facing wording follows the wording the product already uses for the same thing.

## Review
- Flag: a view with no error or empty state; a click handler on an element that cannot take focus; an image or
  icon button with no text alternative; data inserted as markup; a fixed width that cuts text off.
- Flag: a request started with no way to see it is running or that it failed.

## Verify
- Run it and look: take the main path and one failure path in the real interface (a browser test, a screenshot, or
  the command's real output) and record what was shown.
- A UI check never runs a journey that changes data against a production address, and uses test accounts only. With
  no baseline to compare against, the result is "cannot tell", never pass.
