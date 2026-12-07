"""Tests for the loop's own secret shapes (secret_patterns_extra.json) and the base64 decoding of the secret check."""
import base64
import hashlib
import re
import sys
import time
import unittest

from guard_fixtures import GitCase, added, guard_scan, hits

sys.path.insert(0, __import__("helpers").SCRIPTS)
from guard_checks import secrets  # noqa: E402

CHECK = "secrets/credential-pattern"


def value(seed, size=24):
    """Return a made-up mixed-case value with a digit, assembled at run time from a hash."""
    text = re.sub(r"[^A-Za-z0-9]", "", base64.b64encode(hashlib.sha256(seed.encode()).digest() * 4).decode())
    return text[:size - 1] + "7"


def b64(text, urlsafe=False):
    """Return the base64 text of a string."""
    return (base64.urlsafe_b64encode if urlsafe else base64.b64encode)(text.encode()).decode()


def shapes():
    """Return {shape: [made-up lines]}: at least five per shape, each built at run time from parts."""
    sk, rk, pw, v = "sk" + "_test_", "rk" + "_test_", "pass" + "word", value
    q, e = "'", "\\" + '"'
    return {
        "stripe test": [f'STRIPE_KEY = "{sk}{v("a")}"', f"key: {rk}{v('b')}", f"stripe = Stripe('{sk}{v('c', 32)}')",
                        f"export STRIPE={sk}51{v('d', 99)}", f"restricted = {rk}{v('e', 40)}",
                        f"  {sk}{v('f', 16)}"],
        "cli password": [f"mytool --{pw} {v('g', 10)}", f"cli --{pw} '{v('h', 12)}' --user admin",
                         f"run --passwd {v('i', 8)}!", f'login -{pw} "{v("j", 14)}"', f"app --{pw}\t{v('k', 9)}",
                         f"mongosh -u admin -p {v('l', 12)} db", f"mongodump --host h -p '{v('m')}'",
                         f"rabbitmqadmin -u guest -p {v('n', 10)} list queues", f"sqlcmd -S srv -U sa -P {v('o')}",
                         f"zip -P {v('p', 10)} out.zip a.txt", f"unzip -P {v('q', 10)} out.zip",
                         f"mosquitto_pub -h h -u u -P {v('r', 10)} -t t -m m"],
        "quote inside": [f'{pw} = "ab{q}{v("s", 11)}"', f'"{pw}": "it{q}s-{v("t", 10)}!"',
                         f"{pw}: '{v('u', 6)}\"{v('w', 6)}'", f'DB_{pw.upper()}="{v("x", 6)}{e}{v("y", 6)}"',
                         f"db_passwd = '{v('z', 4)}\"{v('A', 9)}'", f'{pw}="{q}{v("B", 13)}"'],
        "escaped json": [f'body = "{{{e}{pw}{e}: {e}{v("C", 16)}{e}}}"',
                         f'"{{{e}user{e}:{e}a{e},{e}{pw}{e}:{e}{v("D")}{e}}}"',
                         f'{e}db_{pw}{e}: {e}{v("E", 12)}{e}', f'{e}passwd{e}:{e}{v("F", 20)}{e}',
                         f'log("{{{e}{pw}{e}: {e}{v("G", 8)}\\n{v("H", 8)}{e}}}")'],
        "base64": [f"  value: {b64(pw + ' = ' + repr(v('I', 16)))}",
                   f"data = '{b64('AK' + 'IA' + v('J', 16).upper())}'",
                   f"blob={b64('token: gh' + 'p_' + v('K', 36))}", f"x = {b64(f'--{pw} {v(chr(76), 12)}', True)}",
                   f"cfg: {b64('-----BEGIN RSA PRIVATE ' + 'KEY-----')}", f"{b64('line one' + chr(10) + sk + v('M'))}"],
    }


def ordinary():
    """Return at least 200 ordinary lines that look close to a new shape and hold no secret."""
    pw, sk = "pass" + "word", "sk" + "_test_"
    flags = [f"--{pw}-file x", f"--{pw}-file=/run/secrets/db", f'--{pw} "$PW"', f"--{pw} $PW", f"--{pw} ${{PW}}",
             f"--{pw} <{pw}>", f"--{pw} '<your {pw}>'", f"--{pw}-stdin", f"--{pw} ${{{{ secrets.DB }}}}",
             f"--{pw} $(cat f)", f"--{pw} DB_PASSWORD", f"--{pw} db_password", f"--{pw} ***", f"--{pw} ...",
             f"--{pw} changeme", f"--{pw} flag", f"--{pw} --verbose", f"--{pw} ./secret.txt", f"--{pw} ~/pw.txt",
             f"--{pw} @file.txt", f"--{pw} your-{pw}-here", f"--{pw} example", f"--{pw} [{pw}]", f"--{pw} %PW%",
             f"--{pw} {{pw}}", f"-p {pw}"]
    lines = [f"{prefix}{flag}" for prefix in ("tool ", "  cli login ", "run.sh ") for flag in flags]
    lines += [f"the --{pw} option takes the value from a prompt", f"Pass --{pw} to set it.", f"use `--{pw}` here",
              "mongod --port 27017", "mongosh -p $MONGO_PW db", "mongosh -u u -p", "docker run -p 8080:80 img",
              "mkdir -p /tmp/x", "zip -r out.zip dir", 'unzip -P "$ZIPPW" f.zip', "sqlcmd -P $SA_PASSWORD -Q x",
              "rabbitmqadmin -p <password> list", "mosquitto_sub -P ${MQ_PW} -t t", "bcp t out f -P ***",
              'cmds = ["mongosh -p $PW db", "mongosh -u u -p", "docker run -p 8080:80 img"]',
              "args = ['zip -r a.zip d', 'ssh -P 2222 host']"]
    stripe = [f"{sk}...", f"{sk}" + "x" * 24, f"{sk}YOUR_KEY", f"{sk}<key>", f"{sk}" + "0" * 24,
              f"{sk}abcdefghijklmnopqrstuvwx", f"{sk}${{STRIPE}}", f"{sk}123456789012345678901234",
              f"{sk}your_secret_key_here", f"{sk}" + "X" * 30, f"{sk}{{{{ key }}}}", f"{sk}abcdef1234567890ABCDEF"]
    lines += [f"{prefix}{key}" for prefix in ("STRIPE_KEY=", "key: ", "Stripe('") for key in stripe]
    schema = [f'"{pw}": {{"type": "string"}}', f'"{pw}": {{"type": "string", "minLength": 12}}',
              f'\\"{pw}\\": {{\\"type\\": \\"string\\"}}', f'\\"{pw}\\": \\"\\"', f'\\"{pw}\\": \\"${{PW}}\\"',
              f'\\"{pw}\\": \\"<{pw}>\\"', f'\\"{pw}\\": \\"your-{pw}-here\\"', f'\\"{pw}\\": \\"***\\"',
              f'{pw} = "it\'s"', f'{pw}: "don\'t log it"', f'{pw} = f"{{prefix}}\'{{x}}\'"',
              f'\\"{pw}\\": \\"short1\\"', f'\\"{pw}\\": \\"lowercase.words\\"', f'{pw}_hint = "can\'t be blank"',
              f'"{pw}": "$(cat /run/pw)\'"', f'\\"{pw}\\": \\"{{{{ .Values.pw }}}}\\"']
    lines += [f"{prefix}{item}" for prefix in ("", "  ", "x = ") for item in schema]
    blobs = [hashlib.sha256(str(n).encode()).hexdigest() for n in range(6)]
    blobs += ["sha512-" + base64.b64encode(hashlib.sha512(str(n).encode()).digest()).decode() for n in range(6)]
    blobs += ["data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n" + hashlib.sha256(b"i").digest() * 20).decode(),
              b64("hello world, this is ordinary text"), b64('{"type": "string", "title": "password"}'),
              b64("password: <your password>"), b64("--password $PW"), "0123456789abcdef0123456789abcdef01234567",
              "some_long_function_name_here(argument_value)", "Zm9vYmFyYmF6cXV4cXV1eA=="]
    lines += [f"{prefix}{blob}" for prefix in ("", "integrity: ", "src=") for blob in blobs]
    return lines


def reported(line, path="src/app.py"):
    """Say whether the secret check reports a line of an added file."""
    return bool(hits(CHECK, added(path, line + "\n")))


def copied_only(line):
    """Say whether the copied pattern alone (the check before this change) matches a line."""
    return bool(guard_scan.compiled("secret_patterns.json").search(line))


class Shapes(unittest.TestCase):
    """Each new shape is reported on at least five samples the copied pattern misses; close ordinary lines are not."""

    def test_every_sample_is_reported_the_copied_pattern_alone_misses_it_and_no_close_ordinary_line_is_reported(self):
        for shape, lines in shapes().items():
            self.assertGreaterEqual(len(lines), 5, shape)
            for line in lines:
                self.assertTrue(reported(line), (shape, line[:12]))
                self.assertFalse(copied_only(line), (shape, line[:12]))
        lines = ordinary()
        self.assertGreaterEqual(len(lines), 200)
        self.assertEqual([line for line in lines if reported(line)], [])

    def test_each_new_alternative_passes_the_prefilter_and_the_extra_file_keeps_the_copied_rule(self):
        rules, extra = guard_scan.data("secret_patterns.json"), guard_scan.data("secret_patterns_extra.json")
        quick, pattern = re.compile(rules["prefilter"]), guard_scan.compiled("secret_patterns_extra.json")
        self.assertEqual(extra["prefilter"], rules["prefilter"])
        for shape, lines in shapes().items():
            for line in lines:
                self.assertTrue(quick.search(line), (shape, line[:12]))
                if shape != "base64":
                    self.assertTrue(pattern.search(line), (shape, line[:12]))

    def test_a_line_with_more_runs_than_the_cap_or_a_run_over_the_cap_is_not_decoded_past_it(self):
        extra = guard_scan.data("secret_patterns_extra.json")
        self.assertEqual((extra["base64_min"], extra["base64_max"], extra["base64_runs"]), (16, 4096, 64))
        hidden = b64("pass" + "word = " + repr(value("N", 16)))
        self.assertTrue(reported(hidden))
        self.assertFalse(reported(" ".join(["A" * 16] * 64 + [hidden])))
        self.assertTrue(reported(" ".join(["A" * 16] * 63 + [hidden])))
        self.assertFalse(reported("A" * 4096 + hidden))
        self.assertEqual(secrets.decoded_runs("x " + b64("plain text here, nothing more"), extra),
                         ["plain text here, nothing more"])


class Speed(unittest.TestCase):
    """Every new alternative is linear: a hostile line of 1 MiB is judged in well under the scan's budget."""

    def test_hostile_lines_of_one_mebibyte_are_judged_quickly_and_a_key_at_their_end_is_reported(self):
        pw, sk = "pass" + "word", "sk" + "_test_"
        tail = " " + sk + value("O")
        units = (sk + "a", f"--{pw} ", "mongosh -p ", "zip -P ", f'{pw}="\'', f"\\\"{pw}\\\":\\\"", "A" * 15 + " ",
                 f'{pw}="' + "\\a" * 7, "x" * 4097 + " ", b64(f"{pw}=") + " ")
        for unit in units:
            line = (unit * (2 ** 20 // len(unit) + 1))[:2 ** 20 - len(tail)] + tail
            start = time.monotonic()
            self.assertTrue(reported(line), unit[:8])
            self.assertLess(time.monotonic() - start, 10, unit[:8])


class Scan(GitCase):
    """Through guard_scan.py scan, a commit that adds each shape is reported once per line."""

    def test_the_scan_reports_one_sample_of_each_shape(self):
        base = self.git("rev-parse", "HEAD")
        samples = {f"s{n}.txt": lines[0] + "\n" for n, lines in enumerate(shapes().values())}
        code, out, _ = self.scan(base, self.commit(samples), "--no-header")
        self.assertEqual(out.count(CHECK), len(samples), out)
        self.assertIn(code, (0, 1))


if __name__ == "__main__":
    unittest.main()
