# slugger

Turns a title into a URL slug.

    python -m slugger "Hello, World!"

prints `hello-world`: lower case, runs of anything other than letters and digits become one hyphen, no hyphen at
either end.

Tests: `python -m unittest discover -s tests`
