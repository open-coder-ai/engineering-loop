# Intake step 4a: shared contracts

4a. **Shared contracts (optional).** After the decisions, ask once whether two or more features will build, call or
   read the same data entity or interface (an endpoint, a function, a command, an event, a file format). "No" skips
   the step and writes nothing (no `contracts.md`, no `Contracts:` line in a feature file). Otherwise fill
   `project-contracts.md` as `contracts.md`: only what two or more features share goes in; a detail one feature owns
   alone stays that feature's. Each contract has an example of its input, output and errors, and none contradicts a
   decision (one that does is changed here, with the person). A machine-readable description goes in `contracts/`
   and `contracts.md` names it. Each feature that builds or uses a contract gets a `Contracts:` line (a feature
   with Areas `api` or `data` always has it; `none` is an answer); the feature that builds one is the one named in
   the table.
