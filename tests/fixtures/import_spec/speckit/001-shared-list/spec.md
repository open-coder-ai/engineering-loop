# Feature Specification: Shared shopping list

**Feature Branch**: `001-shared-list`
**Created**: 2026-11-20
**Status**: Draft
**Input**: User description: "Two people keep one shopping list and see each other's changes."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Keep one list (Priority: P1)

A person adds and removes items on a list they own.

**Why this priority**: nothing else works without a list.

**Independent Test**: add two items, remove one, reload; one item is left.

**Acceptance Scenarios**:

1. **Given** an empty list, **When** the person adds "milk", **Then** the list shows "milk".
2. **Given** a list with "milk", **When** the person removes it, **Then** the list is empty.

### User Story 2 - Share the list (Priority: P2)

The owner invites one other person, who then sees the same items.

**Why this priority**: sharing is the point of the product.

**Independent Test**: invite a second account and read the list from it.

**Acceptance Scenarios**:

1. **Given** a list, **When** the owner invites a person by email, **Then** that person can open the list.
2. **Given** a shared list, **When** either person adds an item, **Then** the other sees it after a refresh.

### Edge Cases

- What happens when two people remove the same item at once?

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST let a person add and remove items.
- **FR-002**: System MUST let the owner share a list with one other person.
- **FR-003**: System MUST sign people in by [NEEDS CLARIFICATION: sign-in method not stated - email link, password?]

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A person adds an item in under five seconds.

## Assumptions

- Phone apps are out of scope for the first version.
- People have a stable connection.
