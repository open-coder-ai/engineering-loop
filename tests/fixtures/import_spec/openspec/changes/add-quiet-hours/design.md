# Design: Add quiet hours

## Technical Approach
The alert sender asks the settings store before it sends.

## Architecture Decisions

### Decision: Keep times in UTC
Times are stored in UTC because people travel and the server has one clock.

### Decision: Hold alerts in the existing queue
Held alerts stay in the queue because a second store would need its own cleanup.
