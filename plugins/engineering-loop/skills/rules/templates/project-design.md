# Design: [project]
<!-- Optional: written at intake only when a person operates a screen. A screen ID is S and digits only; a flow ID
     is F and digits. Every screen row has a "## S1: name" section below and the reverse. Mocks are static files
     in design/, one per screen: no script, no event-handler attribute, no external URL, no javascript: link.
     An optional design.tokens.json beside this file holds the tokens (a split: [split]/design.tokens.json); a line may
     name them. The file is UTF-8 JSON: an object, a token is an object holding $value, any $type is a string, no name
     is written twice in one object, and an alias {a.b} names a token that exists. The design reviewer reads this shape
     and nothing else of the format. -->

## Screens
| ID | Name | Who uses it | What they do there |
| --- | --- | --- | --- |
| S1 | [name] | [a row of the brief's Users] | [what they do there] |

## Flows
### F1: [name]
- Goal: [G1]
1. [S1: what the person does, then where they go next]

## Visual language
- Colour: [token name and value, or the existing design system and where its tokens live]; or tokens in design.tokens.json (color.ink)
- Type: [token name and value]; or tokens in design.tokens.json (font.body)
- Spacing: [token name and value]; or tokens in design.tokens.json (space.base)
- Radius: [token name and value]; or tokens in design.tokens.json (radius.card)
- Smallest and largest width: [for example 320 px to 1280 px]
- Theme: [light, dark or both]

## Components
| Name | Where used | States |
| --- | --- | --- |
| [name] | [S1] | [its states] |

## S1: [name]

### Purpose
[why the screen exists, in one sentence]

### Layout
[regions from top to bottom, as text]

### Controls
| Label | What it does |
| --- | --- |
| [label] | [what it does] |

### States
| State | What the screen shows |
| --- | --- |
| Loading | [what it shows, or "does not apply" with a reason] |
| Empty | [what it shows, or "does not apply" with a reason] |
| One | [what it shows, or "does not apply" with a reason] |
| Many | [what it shows, or "does not apply" with a reason] |
| Error | [what it shows, or "does not apply" with a reason] |
| No permission | [what it shows, or "does not apply" with a reason] |

### Wording
[the exact text of headings, buttons, empty and error messages]

### Mock
[design/S1-name.html, or none]
