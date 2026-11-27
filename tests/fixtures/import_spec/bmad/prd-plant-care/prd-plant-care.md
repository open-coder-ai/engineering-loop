# PRD: Plant care reminders

## Problem and users
People forget to water houseplants and lose them. A reminder at the right day would keep them alive.

| Who | What they do with it |
| --- | --- |
| Plant owner | adds plants and gets a reminder when one needs water |
| Household member | marks a plant as watered for the others |

## OKRs
- OKR-1: a plant owner sets up a first plant in under two minutes
- OKR-2: reminders arrive on the day a plant needs water [ASSUMPTION: a daily check is enough]

## Scope and non-goals
In scope: plants, reminders, a shared household.

Non-goals:
- Plant disease identification
- A shop for plants

## Invariants
- INV-1: a person sees only the plants of their own household
- INV-2: no reminder is sent between 22:00 and 07:00

## Shared nouns and seams
Plant, Household, Reminder.

## Journeys
A person adds a plant, then gets a reminder, then marks it watered.

## Epic map
- E01 Plant list: a person adds, edits and removes plants (OKR-1)
- E02 Reminders: a reminder is sent on the day a plant needs water (OKR-2)

## Deferred decisions and risks
- Which channel carries a reminder, push or email (OQ-1)
