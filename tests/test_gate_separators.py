"""A lone slash that only separates fields is not the root folder; as a file argument, or to any other program, it is."""
import unittest

from test_gate_plugin_root import PluginRoot

HOME = "is the loop's home or a folder above it"


class Separators(PluginRoot):
    """Through the gate's own judge, on a loop branch of a known repo."""

    for _name in [name for name in dir(PluginRoot) if name.startswith("test_")]:  # not this class's tests
        locals()[_name] = None
    del _name

    def test_a_separator_of_a_text_tool_is_not_a_folder(self):
        for command in ("find . -name index.html | cut -d/ -f2,3 | sort | uniq -c", "cut -d / -f1 f", "cut -d'/' -f1 f",
                        "cut --delimiter=/ -f1 f", "cut --delimiter / -f1 f", "cut -sd/ -f1 f", "cut -f1 -d / f",
                        "ls | tr / _", "ls | tr '/' '-'", "ls | tr -d /", "ls | tr -s '/'", "awk -F/ '{print $2}' f",
                        "awk -F / '{print $2}' f", "sort -t/ -k2 f", "sort -t / -k2 f", "sort --field-separator=/ f",
                        "IFS=/ read a b", "IFS='/' read -r a b <<< x/y", "paste -sd/ f", "paste -d / a b",
                        "paste --delimiters=/ a b", "column -s/ -t f", "column -t -s / f", "join -t / a b"):
            self.assertEqual(self.bash(command), "", command)

    def test_a_slash_as_a_file_or_to_another_program_is_still_the_root(self):
        for command in ("cut -d/ -f1 /", "cut -d / -f1 /", "cut -f1 /", "cut -d x /", "sort -t/ /", "sort /", "sort -o / f",
                        "sort -t x -T / f", "paste -d / /", "paste /", "column -s/ /", "column /",
                        "join -t / / b", "wc -l /", "tr a b | cat /", "node shots.js d out / /coding/", "python3 walk.py /",
                        "cat /", "cut -d/ -f1 f; du -a x; cat /", "find / -name x | cut -d/ -f2", "cp -r / backup",
                        "tar -cf x.tar /", "IFS=/ cat /", "grep -r x /", "rg x /",
                        "sort -o -t /", "cut -f -d /", "cut -d/ -- -d /"):
            self.assertIn(HOME, self.bash(command), command)


del PluginRoot

if __name__ == "__main__":
    unittest.main()
