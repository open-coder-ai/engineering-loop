"""The interpreter and file-word rules of the specs-repo rules of the loop gate's judge."""
import gate_folders
import gate_judge_specs_code
import gate_opened
import gate_person_settings
import gate_records
import gate_records_inside
import gate_trust
import loop_paths
import os
import person_step
import re
from gate_base import (
    EXPANSION, SPECS_FILES, STATE_FILES,
)
from gate_gitrepo import (
    folder_record_error, hooks_folders, known, nearest_folder,
)
from gate_once import once, reading
from gate_judge_specs_names import PYTHON_WRITE, PYTHON_STRING, held_state_files


PLAIN_WRITE = (" Where the script writes only the project's files: write them with the Write or Edit tool, or give "
               "open() each path as one plain string and do nothing else in the script."
               " Beside it only git diff, status or log pass: run tests as their own call.")


class JudgeSpecsWords:
    """The interpreter and file-word rules of the specs-repo rules of the loop gate's judge."""

    def inline_writes(self, text, folder):
        """Return the refusal for an interpreter command (its words, heredocs and what is piped in) writing a guarded
        file."""
        key = ("inline", text, folder, self.start, reading())
        return list(once(key, lambda: self.inline_reached(text, folder)))

    def inline_reached(self, text, folder):
        """Return inline_writes' answer, looked up afresh."""
        read = gate_judge_specs_code.written_paths(text)  # a script read in full: only what it opens to write
        read = gate_opened.paths(text) if read is None else read  # likewise where every write is a plain open()
        literals = gate_trust.written_words(text) if read is None else read
        how = "an interpreter's code writes it"
        reached = [path for path in (os.path.realpath(os.path.join(folder, literal)) for literal in literals)
                   if not gate_trust.at_root(path) and gate_trust.in_plugin(path, above=True)]
        refused = gate_trust.plugin_refusal(reached, folder, how)
        if refused and read is None and not gate_trust.in_plugin(reached[0]):  # a folder above it, perhaps only named
            refused = [refused[0] + PLAIN_WRITE]
        return list(dict.fromkeys(self.specs_files(literals, folder, how)
                                  + gate_trust.protected(literals, folder, how, known, hooks_folders)
                                  + gate_person_settings.code_refusal(text, literals, folder, how, self.start)
                                  + refused))

    def words_reach(self, program, args, folder):
        """Return the refusal for a cp, mv, ln, install, rsync or rm whose words reach a run's own files.

        No option grammar: every word, option value and glob match (gate_folders.words_of, named) that is a folder
        above a run's file, or the file itself, counts as writing it; so does a glob whose literal start can reach one,
        and any file name among the words put in any folder among them; brace words are expanded first, and a word a
        substitution builds counts from its literal start, as a glob does. A copy (cp, ln, install, rsync without a
        --remove or --del option) only reads a file its plain operands name before the last one that holds no $ or
        backtick. A glob or built word is matched against every run the settings know, not only its nearest folder.
        A run's files are looked up where the loop keeps them, never by walking a folder.
        """
        args = gate_records_inside.without_excludes(program, args)
        expanded = [word for arg in args for word in gate_folders.braces(arg)]
        built = {word: gate_folders.glob_start(word, folder, gate_folders.BUILT)
                 for word in gate_folders.words_of(expanded) if EXPANSION.search(word)}
        words = [word for word in gate_folders.words_of(expanded) if not EXPANSION.search(word)]
        places = [nearest_folder(folder, os.path.expanduser(word)) for word in words]
        places += [nearest_folder(folder, start) for start in built.values() if start]
        if built or any(gate_folders.GLOB.search(word) for word in words):
            places += gate_folders.known_specs()
        files = list(dict.fromkeys(path for where in dict.fromkeys(places)
                                   for _, project, run in self.state_runs(where)
                                   for path in gate_folders.run_files(project, run)))
        if folder_record_error():  # no recorded folder can be told: a folder that holds a state file is one
            files += [file for word in words for path in gate_folders.named(word, folder) if os.path.isdir(path)
                      for file in held_state_files(path)]
        plain = [word for word in expanded if word[:1] != "-"]
        plain = plain[:max((index for index, word in enumerate(plain) if not EXPANSION.search(word)), default=0) + 1]
        copies = program in ("cp", "ln", "install") or program == "rsync" and not any(
            word.startswith(("--remove", "--del")) for word in args)
        hits = []
        for word in words + list(built):
            read_only = copies and word in plain[:-1]
            for path in gate_folders.named(word, folder) if word not in built else []:
                real = os.path.normcase(os.path.realpath(path))
                hits += [file for file in gate_folders.reaches(path, files) if not (read_only and file == real)]
            start = built[word] if word in built else gate_folders.glob_start(word, folder)
            hits += gate_folders.starts(start or "\0", gate_records_inside.apart(word, folder, files)) \
                if start and not read_only else []
        found = self.specs_files(list(dict.fromkeys(hits)), folder, program) if hits else []
        folders = [path for word in words for path in gate_folders.named(word, folder) if os.path.isdir(path)]
        names = {os.path.basename(word.rstrip("/\\")) for word in words}
        landed = [os.path.join(place, name) for place in folders for name in names
                  if name.rstrip(" .").casefold() in (*STATE_FILES, *SPECS_FILES, "item.json", "run-log.jsonl")]
        return list(dict.fromkeys(found + (self.specs_files(landed, folder, program) if landed else [])))

    def python_state(self, code, folder):
        """Return the refusal for python -c code that writes a state file by a path with a folder (best effort)."""
        if not PYTHON_WRITE.search(code):
            return []
        literals = [text for text in PYTHON_STRING.findall(code)
                    if re.split(r"[/\\]", text)[-1].rstrip(" .").casefold()
                    in (*STATE_FILES, gate_records.ACCEPT_RECORD, "item.json", "run-log.jsonl",
                           gate_records.SANDBOXES,
                           loop_paths.LOCAL_REMOTES, loop_paths.CHECKOUT_RECORD, gate_records.SEEN,
                           gate_records.BASELINE, gate_records.SEEN_DIR)
                    or text.rstrip(" .").casefold().endswith((*gate_records.RECORDS, gate_records.MARK))
                    or person_step.GRANT_DIR in text]
        return self.specs_files(literals, folder, "python -c opens it for writing")
