# Contracts: [project]
<!-- Optional: written at intake only for what two or more features share: a data entity or an interface that more
     than one feature creates, calls or reads. A detail one feature owns alone stays in that feature. With no
     contracts.md in the split, nothing in the loop changes. An ID is C and digits only. An entity is named by its
     "### [entity]" heading. A feature names what it builds or uses on its `Contracts:` line (C1, C2, an entity
     name, or none). The "Builds" column and the "Created by" line each name one feature of the split.
     A contract may instead point to a machine-readable file in contracts/ beside this file (an interface
     description, a schema, SQL): that file is then the contract and the section only names it. The file is part
     of what the person approves, like this one. A contract needs an example for each of Input, Output and Errors:
     one real value, not a description. A contract never contradicts a row of decisions.md. -->

## Data model
### [entity]
- Created by: [feature]
- Fields:
  | Field | Type | Required | Refers to |
  | --- | --- | --- | --- |
  | [name] | [type] | [yes or no] | [another entity.field, or none] |
- Example: [one real record]

## Interfaces
| ID | Name | Kind | Called by | Builds |
| --- | --- | --- | --- | --- |
| C1 | [name] | [HTTP endpoint, function, command, event or file format] | [features, or who] | [feature] |

## C1: [name]
- Input: [fields and types]. Example: [one real value]
- Output: [fields and types]. Example: [one real value]
- Errors: [each failure and what the caller gets]. Example: [one real value]
- File: [contracts/name, when a machine-readable file is the contract; else none]
