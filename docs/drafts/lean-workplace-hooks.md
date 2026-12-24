# Draft: docs part for 0.4.0

## If your workplace has strict hooks

A helper is sent two lines: names and a file path. Nothing of your request, your code or your file names stands in a
message between agents. It is not hidden: your request and what was found stand in the run's files, under `.run/` in
the feature's folder of your specs repository. Your filter can look there.

One answer does hold words of your change: when a second reader is asked, its findings come back as its answer. It
can write no file, so that nobody else can write its findings either.

What you type, the points file and the code pass your filter as always; a helper writing a filtered word into code is
stopped like any agent. After a refusal the loop stops, tells you, and never tries another way. Never put real
customer data into a request.

If helpers are refused, ask whoever runs the hooks to allow `engineering-loop:coder-agent` and
`engineering-loop:reader-agent` by name.
