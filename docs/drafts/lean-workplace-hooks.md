# Draft: docs part for 0.4.0

## If your workplace has strict hooks

A helper is sent two lines: names and the path of a file, without any word of your request. Nothing is hidden by
that. Your request and what was found stand in files of the run, which a helper reads: in your specs repository, in
the feature's folder, under `.run/`. Your filter can look there too.

What you type, the points file, and the code that you or an agent write pass your filter as always. A helper that
writes a filtered word into code is stopped like any agent.

After a refusal the loop stops and tells you. It never tries another way.

Never put real customer data into a request.

If helpers themselves are refused, ask the person who runs the hooks to allow `engineering-loop:coder-agent` and
`engineering-loop:reader-agent` by name.
