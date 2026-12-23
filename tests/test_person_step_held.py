"""A person's grant where Windows refuses a file for a moment (PermissionError): the step waits it out, never doubles
or revives a grant, and fails closed when the file stays held. A stand-in raises the error on any system."""
import builtins
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import person_step  # noqa: E402
import person_step_lock  # noqa: E402

FOREVER = 10 ** 9


class Base(unittest.TestCase):
    """A loop folder of its own, the Windows wait switched on with no real waiting."""

    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = os.path.realpath(home.name)
        self.folder = os.path.join(self.home, person_step.GRANT_DIR)
        self.lock = os.path.join(self.folder, person_step.LOCK_NAME)
        for patch in (mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home}),
                      mock.patch.object(person_step_lock, "WINDOWS", True),
                      mock.patch.object(person_step_lock, "HELD_TRIES", 5),
                      mock.patch.object(person_step_lock, "HELD_WAIT", 0),
                      mock.patch.object(person_step_lock, "LOCK_WAIT", 0)):
            patch.start()
            self.addCleanup(patch.stop)

    def words(self, item):
        return ["unpark", "--item", item, "--repo", "."]

    def give(self, item="W002", session="s-1"):
        return person_step.write_grant("project_run.py", self.words(item), self.home, "x", "toolu_" + item, session)

    def use(self, item="W002", session="s-1", now=None):
        return person_step.use_grant("project_run.py", self.words(item), self.home, now=now,
                                     environ={person_step.SESSION_ENV: session})

    def path(self, item="W002", used=False):
        return person_step.line_path(person_step.line_digest("project_run.py", self.words(item), self.home), used)

    def live(self):
        return sorted(name for name in os.listdir(self.folder)
                      if name.endswith(".json") and not name.endswith(".used.json"))

    def held(self, module, name, match, times, between=None):
        """Patch module.name to raise PermissionError for the first `times` calls that `match`; `between` runs at each
        refusal (what another process does while this one waits). Returns the list of refusals made."""
        real, made, busy = getattr(module, name), [], []

        def stand_in(*args, **kwargs):
            if not busy and len(made) < times and match(*args):
                made.append(args)
                if between:
                    busy.append(True)  # what runs between is not refused in turn
                    try:
                        between()
                    finally:
                        busy.pop()
                raise PermissionError(13, "Permission denied")
            return real(*args, **kwargs)

        patch = mock.patch.object(module, name, stand_in)
        patch.start()
        self.addCleanup(patch.stop)
        return made


def is_path(path):
    """Match a call whose first argument is this path."""
    return lambda first, *rest: first == path


class Passing(Base):
    """A refusal that passes: every place waits it out."""

    def test_the_lock_being_made_and_removed(self):
        for name in ("open", "remove"):
            made = self.held(os, name, is_path(self.lock), 3)
            self.give()
            self.assertEqual(len(made), 3, name)
            self.assertFalse(os.path.exists(self.lock), name)

    def test_the_grant_being_written(self):
        made = self.held(os, "replace", lambda source, target: target == self.path(), 4)
        self.give()
        self.assertEqual((len(made), self.live()), (4, [os.path.basename(self.path())]))
        self.assertEqual([name for name in os.listdir(self.folder) if name.endswith(".tmp")], [])

    def test_an_earlier_grant_being_listed_read_and_deleted_leaves_one(self):
        for module, name, match in ((os, "listdir", is_path(self.folder)),
                                    (builtins, "open", is_path(self.path("W002"))),
                                    (os, "remove", is_path(self.path("W002")))):
            self.give("W002")
            made = self.held(module, name, match, 3)
            self.give("W003")
            self.assertEqual((len(made), self.live()), (3, [os.path.basename(self.path("W003"))]), name)

    def test_a_grant_being_read_and_marked_used_serves_once(self):
        places = ((builtins, "open", is_path(self.path())),
                  (os, "replace", lambda source, target: source == self.path()),
                  (builtins, "open", is_path(self.path(used=True))))
        for module, name, match in places:
            self.give()
            made = self.held(module, name, match, 4)
            self.assertIsNone(self.use(), name)
            self.assertEqual(len(made), 4, name)
            self.assertIn("no grant", self.use(), name)

    def test_a_stale_lock_and_a_dead_takeover_file(self):
        os.makedirs(self.folder)
        old = time.time() - person_step.LOCK_STALE - 5
        mutex = self.lock + ".takeover"
        for module, name, match, files in ((os, "remove", is_path(self.lock), (self.lock,)),
                                           (os, "open", is_path(mutex), (self.lock,)),
                                           (os, "rename", lambda source, target: source == mutex, (self.lock, mutex)),
                                           (os, "remove", lambda p: p.startswith(mutex + "."), (self.lock, mutex)),
                                           (os, "remove", is_path(mutex), (self.lock,))):
            for path in files:
                with open(path, "w", encoding="utf-8"):
                    pass
                os.utime(path, (old, old))
            made = self.held(module, name, match, 3)
            self.give()
            self.assertEqual((len(made), os.listdir(self.folder)), (3, [os.path.basename(self.path())]), name)


class Attacks(Base):
    """What happens during a wait never doubles, revives or lengthens a grant."""

    def test_two_sessions_each_keep_their_own_grant(self):
        self.give("W002", "s-1")
        others = []
        made = self.held(os, "replace", lambda source, target: target == self.path("W003"), 3,
                         between=lambda: others.append(self.use("W002", "s-1")))
        self.give("W003", "s-2")
        self.assertEqual((len(made), others[0]), (3, None))
        self.assertEqual(others[1:], ["no grant from the app's permission prompt is waiting"] * 2)
        self.assertEqual(self.live(), [os.path.basename(self.path("W003"))])
        self.assertIsNone(self.use("W003", "s-2"))

    def test_a_grant_another_call_used_during_the_wait_is_not_used_twice(self):
        self.give()
        others = []
        self.held(os, "replace", lambda source, target: source == self.path(), 1,
                  between=lambda: others.append(self.use()))
        self.assertIn("could not be marked used", self.use())
        self.assertEqual(others, [None])
        self.assertEqual(self.live(), [])

    def test_a_grant_written_during_the_wait_refuses_this_call(self):
        self.give()
        self.held(os, "replace", lambda source, target: source == self.path(), 1, between=self.give)
        self.assertEqual(self.use(), "the grant changed while it was read")
        self.assertIn("no grant", self.use())

    def test_a_grant_another_call_dropped_during_the_wait_is_not_revived(self):
        self.give("W002")
        self.held(os, "replace", lambda source, target: source == self.path("W002"), 1,
                  between=lambda: self.give("W003"))
        self.assertIn("could not be marked used", self.use("W002"))
        self.assertEqual(self.live(), [os.path.basename(self.path("W003"))])

    def test_a_wait_gives_a_grant_no_longer_life(self):
        record = self.give()
        clock = [record["granted_at"] + person_step.GRANT_SECONDS - 1]
        with mock.patch.object(person_step.time, "time", lambda: clock[0]):
            self.held(os, "replace", lambda source, target: source == self.path(), 2,
                      between=lambda: clock.__setitem__(0, clock[0] + 5))
            self.assertIn("not from the last 10 minutes", self.use())
        self.assertIn("no grant", self.use())

    def test_a_lock_made_during_the_wait_on_a_stale_one_is_left(self):
        os.makedirs(self.folder)
        with open(self.lock, "w", encoding="utf-8"):
            pass
        old = time.time() - person_step.LOCK_STALE - 5
        os.utime(self.lock, (old, old))
        self.held(os, "remove", is_path(self.lock), 1, between=lambda: os.utime(self.lock))  # now another's
        with mock.patch.object(person_step_lock, "LOCK_TRIES", 3), self.assertRaises(person_step.GrantError):
            self.give()
        self.assertEqual(os.listdir(self.folder), [person_step.LOCK_NAME])

    def test_grants_asked_at_once_with_a_refused_lock_leave_one(self):
        errors = []
        self.held(os, "open", is_path(self.lock), 4)

        def ask(index):
            try:
                self.give(f"W{index:03d}")
            except OSError as error:
                errors.append(error)

        with mock.patch.object(person_step_lock, "LOCK_WAIT", 0.05):
            threads = [threading.Thread(target=ask, args=(index,)) for index in range(12)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual((errors, len(self.live())), ([], 1))


class StaysHeld(Base):
    """A file held past the wait: refused, with what to do, and nothing added."""

    def refused(self):
        with self.assertRaises(person_step.GrantError) as caught:
            self.give("W003")
        self.assertIn("run the command again", str(caught.exception))

    def test_the_lock(self):
        self.held(os, "open", is_path(self.lock), FOREVER)
        self.refused()
        self.assertEqual(os.listdir(self.folder), [])

    def test_the_new_grant(self):
        self.held(os, "replace", lambda source, target: target == self.path("W003"), FOREVER)
        self.refused()
        self.assertEqual(os.listdir(self.folder), [])

    def test_an_earlier_grant_that_cannot_be_listed_read_or_deleted_gets_no_second_beside_it(self):
        for module, name, match in ((os, "listdir", is_path(self.folder)),
                                    (builtins, "open", is_path(self.path())),
                                    (os, "remove", is_path(self.path()))):
            self.give()
            with mock.patch.object(module, name, getattr(module, name)):
                self.held(module, name, match, 5)
                self.refused()
            self.assertEqual(self.live(), [os.path.basename(self.path())], name)

    def test_a_stale_lock_or_dead_takeover_file_that_cannot_be_removed(self):
        os.makedirs(self.folder)
        old = time.time() - person_step.LOCK_STALE - 5
        mutex = self.lock + ".takeover"
        for name, match, files in (("remove", is_path(self.lock), (self.lock,)),
                                   ("rename", lambda source, target: source == mutex, (self.lock, mutex))):
            for path in files:
                with open(path, "w", encoding="utf-8"):
                    pass
                os.utime(path, (old, old))
            with mock.patch.object(os, name, getattr(os, name)):
                made = self.held(os, name, match, FOREVER)
                self.refused()
                self.assertEqual(len(made), 5, name)  # one wait, not one for each try of the lock
            self.assertEqual(self.live(), [], name)

    def test_a_grant_that_cannot_be_read_or_marked_used_is_refused_and_stays(self):
        self.give()
        for module, name, match, said in (
                (builtins, "open", is_path(self.path()), "could not be read"),
                (os, "replace", lambda source, target: source == self.path(), "could not be marked used")):
            with mock.patch.object(module, name, getattr(module, name)):
                self.held(module, name, match, FOREVER)
                why = self.use()
                self.assertIn(said, why)
                self.assertIn("run the command again", why)
            self.assertEqual(self.live(), [os.path.basename(self.path())], name)
        self.assertIsNone(self.use())


class Elsewhere(Base):
    """On another system a refusal is not waited out."""

    def test_it_raises_at_once(self):
        with mock.patch.object(person_step_lock, "WINDOWS", False):
            made = self.held(os, "open", is_path(self.lock), FOREVER)
            with self.assertRaises(PermissionError):
                self.give()
        self.assertEqual(len(made), 1)


if __name__ == "__main__":
    unittest.main()
