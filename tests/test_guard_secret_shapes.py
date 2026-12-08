"""Tests for the loop's own secret shapes (secret_patterns_extra.json) and the base64 decoding of the secret check."""
import base64
import hashlib
import os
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
                         f"mosquitto_pub -h h -u u -P {v('r', 10)} -t t -m m", f'CMD ["tool", "--{pw}", "{v("N1")}"]',
                         f"args: [--{pw}, {v('N2', 12)}]", f"--db-{pw} {v('N3', 10)}", f"--admin-{pw} {v('N4', 10)}",
                         f"mongosh -p{v('N5', 10)} db", f"zip -P{v('N6', 10)} a.zip f",
                         f'cli --{pw} "blue {v("N7", 6)} words"', f"docker exec -it db mongosh -u a -p {v('N8')}",
                         f"/opt/mssql-tools/bin/sqlcmd -S s -U sa -P {v('N9')}", f"sudo -u mongod mongosh -p {v('O1')}",
                         f"tool --{pw} {v('O2', 14)}==", f"tool --{pw} {v('O3', 7)}.{v('O4', 7)}",
                         f"tool --{pw} !{v('O5', 12)}", f"kubectl exec db -- mongosh -u a -p {v('O6')}"],
        "quote inside": [f'{pw} = "ab{q}{v("s", 11)}"', f'"{pw}": "it{q}s-{v("t", 10)}!"',
                         f"{pw}: '{v('u', 6)}\"{v('w', 6)}'", f'DB_{pw.upper()}="{v("x", 6)}{e}{v("y", 6)}"',
                         f"db_passwd = '{v('z', 4)}\"{v('A', 9)}'", f'{pw}="{q}{v("B", 13)}"',
                         f'DB_{pw.upper()}="abcdef{e}{v("B1", 10)}"'],
        "escaped json": [f'body = "{{{e}{pw}{e}: {e}{v("C", 16)}{e}}}"',
                         f'"{{{e}user{e}:{e}a{e},{e}{pw}{e}:{e}{v("D")}{e}}}"',
                         f'{e}db_{pw}{e}: {e}{v("E", 12)}{e}', f'{e}passwd{e}:{e}{v("F", 20)}{e}',
                         f'log("{{{e}{pw}{e}: {e}{v("G", 8)}\\n{v("H", 8)}{e}}}")',
                         '"{\\\\' + e + pw + '\\\\' + e + ': \\\\' + e + v("G1", 14) + '\\\\' + e + '}"'],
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
              "args = ['zip -r a.zip d', 'ssh -P 2222 host']", f'CMD ["tool", "--{pw}", "$PW"]',
              f'args: [--{pw}, "${{PW}}"]', f'["--{pw}-file", "/run/x"]', f"--db-{pw}-file x", f"--no-{pw} prompt",
              f"--admin-{pw} ADMIN_PW", "mongosh -p$PW db", "zip -P$ZIP_PW a.zip f", f'--{pw} "<your {pw} here>"',
              f'--{pw} "${{PW}} 1"']
    stripe = [f"{sk}...", f"{sk}" + "x" * 24, f"{sk}YOUR_KEY", f"{sk}<key>", f"{sk}" + "0" * 24,
              f"{sk}abcdefghijklmnopqrstuvwx", f"{sk}${{STRIPE}}", f"{sk}123456789012345678901234",
              f"{sk}your_secret_key_here", f"{sk}" + "X" * 30, f"{sk}{{{{ key }}}}", f"{sk}abcdef1234567890ABCDEF",
              sk + "YourStripe" + "SecretKeyHere", sk + "51H" + "x" * 23, sk + "1234567890" + "abcdefghij",
              sk + "your_key_" + "1234567890", sk + "REPLACE_ME", sk + "0" * 23 + "1", sk + "<your_test_key>",
              sk + "${STRIPE_TEST_KEY}", sk + "*" * 24, sk + "XXXX" * 6, "mock_" + sk + "fixture_loader",
              sk + "key_goes_here_" + "123", "def risk" + "_test_portfolio2024allocations(): pass",
              "task" + "_test_runner_config_v2_0123456789abcdef", "disk" + "_test_" + value("dk", 24),
              "pk" + "_test_" + value("pk1", 24), "ask" + "_test_" + value("ak", 24),
              "brk" + "_test_" + value("bk", 24),
              sk + "\u2026", sk + "{{ stripe_key }}", "STRIPE_KEY=" + sk + "abcdefghij" + "klmnopqrstuvwxyz"]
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


def reviewed():
    """Return the reviewer's ordinary lines from round 1 (tests/fixtures/secret_shapes_ordinary.txt): none is reported."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "secret_shapes_ordinary.txt")
    with open(path, encoding="utf-8") as handle:
        return handle.read().splitlines()


def reviewed_2():
    """Return the reviewer's ordinary lines of round 2 that main does not report (secret_shapes_ordinary_2.txt)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "secret_shapes_ordinary_2.txt")
    with open(path, encoding="utf-8") as handle:
        return handle.read().splitlines()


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
        lines, theirs, second = ordinary(), reviewed(), reviewed_2()
        self.assertGreaterEqual(len(lines), 200)
        self.assertEqual(len(theirs), 110)
        self.assertEqual(len(second), 453)
        self.assertEqual([line for line in lines + theirs + second if reported(line)], [])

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
        self.assertEqual(secrets.decoded_runs("x " + b64("plain text here, nothing more"), extra, [100]),
                         ["plain text here, nothing more"])

    def test_a_file_decodes_at_most_its_budget_and_a_decoding_is_read_with_both_patterns(self):
        extra = guard_scan.data("secret_patterns_extra.json")
        self.assertEqual(extra["base64_file_budget"], 2 ** 20)
        hidden, filler = b64("pass" + "word = " + repr(value("P", 16))), b64("ordinary text " * 220)[:4092]
        for count, found in ((255, True), (256, False)):
            text = "\n".join([filler + f"{n:04d}" for n in range(count)] + [hidden]) + "\n"
            self.assertEqual(bool(secrets.secret_lines(guard_scan.ChangedFile("a.txt", None, text))), found, count)
        self.assertTrue(reported("sk" + "_test_" + value("Q")))
        self.assertTrue(reported(b64("key = " + "sk" + "_test_" + value("Q"))))

    def test_the_word_test_folds_every_letter_that_the_pattern_reads_as_one_of_its_words(self):
        for line in (f"cli --pa\u017fsword {value('R', 10)}", f"\u017fqlcmd -P {value('S', 10)}",
                     f"Z\u0130P -P {value('T', 10)} a.zip f", f"--PA\u017f\u017fWORD {value('U', 10)}"):
            self.assertTrue(reported(line), line[:8])
        letters = set("".join(guard_scan.data("secret_patterns_extra.json")["needs"])) - set("_")
        missed = [hex(point) for point in range(0x80, 0x10000) for letter in letters
                  if re.fullmatch("(?i)" + letter, chr(point)) and secrets.folded(chr(point)) != letter]
        self.assertEqual(missed, [])


class Contractions(unittest.TestCase):
    """A quoted value with a contraction followed by a capital or `_` is a message, not a password; the rest is read."""

    def test_a_contraction_message_is_not_reported_and_a_quoted_secret_beside_it_is(self):
        pw = "pass" + "word"
        for line in (f'{pw}: "Can\'tBeEmpty!"', f'{pw}: "can\'t_be_blank_min_12"', f'{pw} = "it\'s_too_short_8"'):
            self.assertFalse(reported(line), line)
        self.assertTrue(reported(f'{pw} = "ab\'{value("C1", 14)}"'))


class Windows(unittest.TestCase):
    """A line over 8192 characters is read in windows: a long value across a window end is found, a window start is
    not a line start."""

    def test_a_quoted_or_escaped_value_of_300_characters_is_found_wherever_it_sits(self):
        pw, e, long = "pass" + "word", "\\" + '"', (value("W1", 60) * 5)[:299] + "7"
        for sample in (f'{pw} = "ab\'{long}"', f"{e}{pw}{e}: {e}{long}{e}"):
            for offset in range(7700, 8300, 37):
                self.assertTrue(reported("a " * (offset // 2) + sample), (sample[:6], offset))

    def test_a_window_start_inside_a_word_is_not_read_as_the_start_of_the_line(self):
        flag = "--" + "pass" + "word " + value("W2", 12)
        self.assertTrue(reported("a" * 7935 + " " + flag))
        self.assertFalse(reported("a" * 7935 + "x" + flag))


class Speed(unittest.TestCase):
    """Every new alternative is linear: the time on a hostile line grows with its length, not faster."""

    def test_hostile_lines_grow_linearly_and_a_key_at_their_end_is_reported(self):
        # A growth check, not a wall-clock limit, so a slow shared runner (which slows both sizes) cannot fail it:
        # linear work at 4x the length takes about 4x the time, a quadratic one 16x. Best of 2 at each size.
        pw, sk = "pass" + "word", "sk" + "_test_"
        tail = " " + sk + value("O")

        def best(unit, size):
            """Return the shortest of 2 timed checks of a line of `size` characters of `unit` and a key at its end."""
            line, times = (unit * (size // len(unit) + 1))[:size - len(tail)] + tail, []
            for _ in range(2):
                start = time.process_time()
                self.assertTrue(reported(line), unit[:8])
                times.append(time.process_time() - start)
            return min(times)

        units = (sk + "a", f"--{pw} ", "mongosh -p ", "mongo -p ", "zip -P a", "`zip ", "'mongo ' ", f'{pw}="\'',
                 f"\\\"{pw}\\\":\\\"", "A" * 15 + " ", f'{pw}="' + "\\a" * 7, "x" * 4097 + " ", b64(f"{pw}=") + " ")
        for unit in units:
            small, large = best(unit, 2 ** 17), best(unit, 2 ** 19)
            self.assertLess(large, 8 * max(small, 0.01), f"{unit[:8]}: {large:.2f} s at 4x, {small:.2f} s at 1x")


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
