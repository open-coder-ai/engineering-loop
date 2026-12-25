"""A push written inside a substitution stays refused, wherever in the line the substitution stands.

The lines below are text given to the gate's hook: none is run."""
import unittest

from lean_walk import LeanWalk, next_line

PUSH = "git push origin main"
FORMS = [
    'v="x $({p})"', "v=a$({p})", "v=$({p})x", "v=${{v:-$({p})}}", 'v="x $({p})"; echo "$v"', "v=$({p}); echo $v",
    "cat <<EOF\n$({p})\nEOF", "cat <<EOF > list.txt\n`{p}`\nEOF", "echo $(ls ')'; {p})", "diff <({p}) a.txt",
    "v=$(ls); echo $v $({p})", "echo $( ({p}) )", "echo $(case a in a) {p} ;; esac)", "echo $(f() {{ {p}; }}; f)",
    'bash -c \'v="$({p})x"\'', "echo $(ls) <(({p}) )", "echo $(ls) $(({p}); ls)", "echo \"$(ls)\" `{p}`",
    "echo $(ls; {p})", "cat $(ls $({p}))", "cat <<EOF\nx \\\n$({p})\nEOF", "for f in $(ls; {p}); do echo $f; done",
    "n=$(wc -l < f); echo $((n)) $({p})", "echo $(ls) && {p}", "echo $(ls)\n{p}",
]


class Twins(LeanWalk):
    def test_a_push_inside_a_substitution_is_refused(self):
        out = self.step(self.first())
        self.points(out)
        self.step(next_line(out))
        for form in FORMS:
            line = form.format(p=PUSH)
            with self.subTest(line):
                self.assertIn('"deny"', self.gate(line), line)


if __name__ == "__main__":
    unittest.main()
