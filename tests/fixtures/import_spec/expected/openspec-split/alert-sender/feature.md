# Feature: alert-sender
<!-- Imported item: Alert sender. Confirm the name: the loop runs by it. -->
- After: settings
- Kind: feature
- Goal: Alert sender: every task of this group is done.
- Must:
  - Hold an alert when the current time is inside the person's quiet hours
  - Send held alerts when the quiet hours end
- Not doing: the scope of the other features
- Goals: G1, G2 · Rules: none · Decisions: D1, D2
- Areas: none
- Human checks: none
- Size: about 2 tasks
