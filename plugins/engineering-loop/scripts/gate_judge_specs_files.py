"""The state-file write rules of the specs-repo rules of the loop gate's judge."""
import gate_folders
import gate_layout2
import gate_has_project
import gate_records
import gate_trust
import loop_paths
import os
import person_step
from gate_base import (
    SPECS_FILES, STATE_FILES, STATE_REFUSAL,
)
from gate_gitrepo import (
    folder_record_error, name_in_use, nearest_folder, plain_name, specs_projects, state_file,
)
from gate_judge_specs_names import spec_run_log, state_parent


class JudgeSpecsFiles:
    """The state-file write rules of the specs-repo rules of the loop gate's judge."""

    def specs_files(self, paths, folder, how="a shell write", above=None):
        """Return the refusal for a write to a run's engineering-loop.md or .production-key, or to its state files.

        A path counts under its own name and under the name of the file it resolves to (a symbolic link), by case,
        and with trailing dots and spaces dropped; an existing file that is a hard link to a state file counts too.
        """
        found = []
        for token in paths:
            token = plain_name(token)
            path = os.path.realpath(os.path.join(folder, token))
            where = nearest_folder(folder, token)
            for place in dict.fromkeys((os.path.abspath(os.path.join(folder, token)), path)):
                ref = gate_records.ref_file(place, above=how in ("rm", "mv") if above is None else above)
                if ref and self.project_mode(ref[0]):
                    names = gate_has_project.load("gate_project_names")
                    found += names.refusal(f"{how} on {ref[1]}, where git keeps its refs")
                    break
            runs = self.state_runs(where)
            for place in dict.fromkeys((os.path.abspath(os.path.join(folder, token)), path)):
                found += gate_layout2.grant_refusal(place, how)
                found += gate_layout2.specs_git_refusal(place, gate_folders.known_specs(), how)
                found += gate_layout2.account_refusal(place, how)
            found += name_in_use(path, [project for _, project, _ in runs] + specs_projects(path))
            for name in dict.fromkeys((os.path.basename(token).casefold(), os.path.basename(path).casefold())):
                if name in SPECS_FILES:
                    if any(os.path.dirname(os.path.dirname(path)) == specs or gate_layout2.split_settings(path, project)
                           for specs, project, run in runs if run):
                        found.append(f"specs repo: {name} of a project is not changed during a run.")
                elif name == "repos.json" and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: repos.json holds the person's links from production repos to specs "
                                 f"repos; loop_paths.py set writes it, an agent never does ({how}).")
                elif name == loop_paths.FOLDER_MODE and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} holds the folders chosen for folder mode and the specs folder "
                                 f"each names; loop_paths.py set --folder writes it, an agent never does ({how}).")
                elif name == loop_paths.LOCAL_REMOTES and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} lists the local paths git may use as a remote (its hooks run "
                                 f"on this machine); the driver writes it, an agent never does ({how}).")
                elif name == loop_paths.CHECKOUT_RECORD \
                        and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} lists the verify checkouts the driver made (git runs in them "
                                 f"as the person); verify_checkout.py writes it, an agent never does ({how}).")
                elif name == gate_records.SANDBOXES and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} is the record of the sandboxes the person's own dry-run "
                                 f"command made; dry_run.py writes it, an agent never does ({how}).")
                elif name == gate_records.ACCEPT_RECORD \
                        and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} holds the close-review rows a person accepted; only a "
                                 f"person's close_review.py accept-finding writes it, no session does ({how}).")
                elif name.removesuffix(".lock") == gate_records.SEEN \
                        and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} holds the hook's own counts of the calls it saw: the plugin's "
                                 f"hook writes it, and a write by a command or a file tool is refused ({how}).")
                elif os.path.dirname(path) == os.path.realpath(os.path.join(loop_paths.home(), gate_records.SEEN_DIR)):
                    found.append(f"loop settings: {gate_records.SEEN_DIR}/ marks the repos whose git settings the gate "
                                 f"has read, so a deleted baseline is not a first sight; no session writes it ({how}).")
                elif name.removesuffix(".lock") == gate_records.BASELINE \
                        and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} holds the protected git settings the gate first saw in each "
                                 f"repo; only a person's accept-config step writes it, no session does ({how}).")
                elif name in person_step.GRANT_NAMES \
                        and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} is the grant a person gives at the app's permission prompt "
                                 f"for their own step; only the plugin's hook writes it, no session does ({how}).")
                elif name.endswith((*gate_records.RECORDS, gate_records.MARK)):
                    if gate_records.home_record(path, loop_paths.home()):
                        refusal = STATE_REFUSAL.format(name=name, how=how)
                        found.append(refusal.replace("specs repo: ", "driver record: ", 1))
                elif name == "run-log.jsonl" and spec_run_log(path):
                    found.append(STATE_REFUSAL.format(name=name, how=how))  # any spec folder: only the hook writes it
                elif name in (*STATE_FILES, "item.json", "run-log.jsonl"):
                    if any(state_file(path, project, name) for _, project, _ in runs):
                        found.append(STATE_REFUSAL.format(name=name, how=how))
                    elif name in (*STATE_FILES, "item.json") and state_parent(path) and folder_record_error():
                        found.append(f"{folder_record_error()} ({how} on {name})")
            found += [line for _, project, run in runs for place in dict.fromkeys((os.path.abspath(
                os.path.join(folder, token)), path)) for line in gate_layout2.own_folder(place, project, run, how)]
            if not found:
                try:
                    stat = os.stat(path)
                    linked = stat.st_nlink > 1 and (stat.st_dev, stat.st_ino) in self.protected_ids(where)
                except OSError:
                    linked = False
                if linked:
                    found.append(STATE_REFUSAL.format(name=os.path.basename(token), how=how))
        state = (*STATE_FILES, *SPECS_FILES, "item.json", "run-log.jsonl")
        found += gate_trust.unreadable_links(paths, how, state)
        return list(dict.fromkeys(found))
