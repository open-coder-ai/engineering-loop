# Delta for Notifications

## ADDED Requirements

### Requirement: Quiet hours setting
The system SHALL let a person choose a start and an end time for quiet hours.

#### Scenario: Valid hours
- GIVEN a signed-in person
- WHEN they save quiet hours of 22:00 to 07:00
- THEN the setting is kept

#### Scenario: Equal times
- GIVEN a signed-in person
- WHEN they save the same start and end time
- THEN the setting is refused

### Requirement: Hold alerts
The system MUST hold an alert while the person's quiet hours are on.

#### Scenario: Alert at night
- GIVEN quiet hours of 22:00 to 07:00
- WHEN an alert is due at 23:00
- THEN it is sent at 07:00

## REMOVED Requirements

### Requirement: Always send at once
(Replaced by quiet hours.)
