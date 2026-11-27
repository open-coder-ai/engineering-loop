# Proposal: Add quiet hours

## Intent
People get alerts at night. They want to choose hours in which alerts wait until morning.

## Scope
In scope:
- A quiet hours setting for each person
- Holding alerts until the quiet hours end

Out of scope:
- Different hours for different alert types
- Quiet hours for a whole team

## Approach
Store a start and an end time for each person and check them when an alert is about to be sent.
