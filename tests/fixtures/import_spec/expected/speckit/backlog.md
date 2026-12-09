# Backlog: Shared shopping list
<!-- Imported draft. Items in the order they should run. An ID is W and three digits. One item is one run.
     In an empty repo the first item is a skeleton: Kind skeleton, After none. -->

## M1: Shared shopping list

### W001: Setup
- After: none
- Kind: feature
- Goal: Setup: the tasks of this phase are done.
- Must:
  - Create the project layout from the plan
  - Add the test runner and a first passing test
- Not doing: the scope of the other items
- Goals: G1 · Rules: none · Decisions: D1, D2, D3, D4, D5, D6
- Areas: none
- Human checks: none
- Size: about 2 tasks

### W002: Foundational
- After: W001
- Kind: feature
- Goal: Foundational: the tasks of this phase are done.
- Must:
  - Create the database schema for lists and items
  - Add the base error handling
- Not doing: the scope of the other items
- Goals: G1 · Rules: none · Decisions: D1, D2, D3, D4, D5, D6
- Areas: none
- Human checks: none
- Size: about 2 tasks

### W003: Keep one list
- After: W002
- Kind: feature
- Goal: A person adds and removes items on a list they own.
- Must:
  - Independent test: add two items, remove one, reload; one item is left.
  - Given an empty list, When the person adds "milk", Then the list shows "milk".
  - Given a list with "milk", When the person removes it, Then the list is empty.
- Not doing: the scope of the other items
- Goals: G1 · Rules: none · Decisions: D1, D2, D3, D4, D5, D6
- Areas: none
- Human checks: none
- Size: about 3 tasks

### W004: Share the list
- After: W003
- Kind: feature
- Goal: The owner invites one other person, who then sees the same items.
- Must:
  - Independent test: invite a second account and read the list from it.
  - Given a list, When the owner invites a person by email, Then that person can open the list.
  - Given a shared list, When either person adds an item, Then the other sees it after a refresh.
- Not doing: the scope of the other items
- Goals: G2 · Rules: none · Decisions: D1, D2, D3, D4, D5, D6
- Areas: none
- Human checks: none
- Size: about 2 tasks

