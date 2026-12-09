# Backlog: Add quiet hours
<!-- Imported draft. Items in the order they should run. An ID is W and three digits. One item is one run.
     In an empty repo the first item is a skeleton: Kind skeleton, After none. -->

## M1: Add quiet hours

### W001: Settings
- After: none
- Kind: feature
- Goal: Settings: every task of this group is done.
- Must:
  - Add start and end quiet hour fields to the person's settings
  - Reject an end time equal to the start time
- Not doing: the scope of the other items
- Goals: G1 · Rules: none · Decisions: D1, D2
- Areas: none
- Human checks: none
- Size: about 2 tasks

### W002: Alert sender
- After: W001
- Kind: feature
- Goal: Alert sender: every task of this group is done.
- Must:
  - Hold an alert when the current time is inside the person's quiet hours
  - Send held alerts when the quiet hours end
- Not doing: the scope of the other items
- Goals: G1, G2 · Rules: none · Decisions: D1, D2
- Areas: none
- Human checks: none
- Size: about 2 tasks

