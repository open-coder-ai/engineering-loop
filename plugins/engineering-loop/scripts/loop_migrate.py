"""Move a project folder of a specs repo from layout 1 (project/, NNN-slug/) to layout 2; a dry run unless --apply."""
import argparse
import hashlib
import os
import re
import sys
import uuid

import loop_features
import loop_paths
from loop_md import console_replace, write_atomic
from loop_paths import Failed, NotSet, run_git

LEGACY = "project"
ITEM_TOKEN = re.compile(r"\bW\d{3}\b")
ITEM_ID = re.compile(r"^W\d{3}\Z")
HEADING = re.compile(r"^###\s+(\S+?):?(?:\s+(.*))?$")
MILESTONE = re.compile(r"^##\s+(M\d+)\b")
BRANCH = re.compile(r"\bProject branch:\s*`?(project/([a-z0-9]+(?:-[a-z0-9]+)*))`?(?=[\s·,;]|$)")
NO_APPROVAL = "0" * 64  # a legacy feature had no approval of its own; no real hash equals this
DOCUMENTS = ("brief.md", "rules.md", "decisions.md", "preflight.md", "human-checks.md", "design.md")
RECORD_KINDS = ("lock", "stop")
KNOWN_FILES = (loop_paths.SETTINGS, loop_paths.CLAIM, "project-verify.md", loop_paths.LOCK, loop_paths.RECORD_LOCK,
               loop_paths.IGNORE)
STEPS = ("move the project folder into its split", "move the spec folders into features", "write the layout marker")


def read(path):
    """Return a file's text; a missing file is ''."""
    return loop_features.read_text(path)


def sha256_of(path):
    """Return the sha256 of a file's bytes."""
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def slug(text, longest=40):
    """Return the words of a Goal as a hyphenated name: its first sentence, whole words, at most longest characters."""
    sentence = re.split(r"[.!?](?:\s|$)", text.strip())[0]
    name = ""
    for word in re.sub(r"[^a-z0-9]+", " ", sentence.lower()).split():
        longer = f"{name}-{word}" if name else word
        if len(longer) > longest:
            break
        name = longer
    return name


def backlog_items(text):
    """Return [[id, title, milestone, lines]] for a layout-1 backlog's items; a malformed or repeated id refuses."""
    items, milestone, current = [], None, None
    for line in text.splitlines():
        heading = HEADING.match(line)
        if heading:
            current = [heading.group(1).rstrip(":"), (heading.group(2) or "").strip(), milestone, []]
            items.append(current)
        elif re.match(r"^#{1,2}\s", line):
            current = None
            found = MILESTONE.match(line)
            milestone = found.group(1) if found else milestone if line.startswith("## ") else None
        elif current is not None:
            current[3].append(line)
    for item in items:
        while item[3] and not item[3][-1].strip():
            item[3].pop()
        if not ITEM_ID.match(item[0]):
            raise Failed(f"backlog.md: '{item[0]}' is not an item id (W and three digits); fix it, then migrate")
    ids = [item[0] for item in items]
    for each in sorted({one for one in ids if ids.count(one) > 1}):
        raise Failed(f"backlog.md: {each} is used more than once; fix it, then migrate")
    return items


def goal_of(item):
    """Return the text of an item's Goal line, '' when it has none."""
    found = next((re.match(r"^- Goal:\s*(.*)$", line) for line in item[3] if re.match(r"^- Goal:", line)), None)
    return found.group(1) if found else ""


def rewrite(text, mapping, label, strict):
    """Return the text with each item id replaced by its feature name; with strict, an id with no name refuses."""
    unknown = []

    def swap(found):
        """Return the name of the item an id stands for."""
        if found.group(0) in mapping:
            return mapping[found.group(0)]
        unknown.append(found.group(0))
        return found.group(0)
    done = ITEM_TOKEN.sub(swap, text)
    if strict and unknown:
        raise Failed(f"{label} names {', '.join(sorted(set(unknown)))}, which backlog.md does not hold; "
                     "fix it, then migrate")
    return done


def feature_text(name, item, mapping, strict, legacy=False):
    """Return the feature.md for an item: its backlog block with the ids replaced, and its milestone as a field."""
    token, title, milestone, lines = item
    body = [rewrite(line, mapping, f"{token}", strict) for line in lines]
    head = [f"# Feature: {name}", f"<!-- migrated from {token}" + (f": {title.replace('--', '- -')}" if title else "")
            + " -->"]
    if milestone and not any(re.match(r"^- Milestone:", line) for line in body):
        head.append(f"- Milestone: {milestone}")
    if legacy:
        head.append(f"- Legacy: {token}")
    return "\n".join(head + body) + "\n"


def stub_text(name, old):
    """Return the feature.md of a single run's spec folder: it names the folder, the spec is in spec.md."""
    return (f"# Feature: {name}\n<!-- migrated from the layout-1 spec folder {old}; the spec is in spec.md -->\n"
            "- Kind: feature\n- Goal: see spec.md\n")


def records_of(paths):
    """Return the paths of the driver's lock, hash record, stop file and sessions folder for a layout-1 project."""
    tag = hashlib.sha256(paths["folder"].encode("utf-8")).hexdigest()[:10]
    base = os.path.join(loop_paths.home(), "project-run", f"{paths['project']}-{tag}")
    return {"lock": base + ".lock", "record": base + ".state.json", "stop": base + ".stop",
            "sessions": base + "-sessions"}


def refuse_running(paths, status, finished):
    """Refuse when a driver, a session, a stop or a claim shows the project is in progress or cannot be told apart."""
    found = records_of(paths)
    for kind in RECORD_KINDS:
        if os.path.exists(found[kind]):
            raise Failed(f"a driver {kind} file exists ({found[kind]}); finish or stop the project first, and remove "
                         "a stale one yourself; migration never rewrites a run's driver state")
    if os.path.isdir(found["sessions"]) and os.listdir(found["sessions"]):
        raise Failed(f"a session folder is in use ({found['sessions']}); finish or stop the project first")
    if os.path.exists(found["record"]) and not finished:
        raise Failed(f"a driver record exists ({found['record']}) but the project is not finished; "
                     "finish or stop it first, and remove a stale record yourself")
    if status.get("session") or status.get("runs"):
        raise Failed("status.json shows a session or a run claim; finish or stop the project first")


def refuse_worktrees(paths):
    """Refuse when any work tree, the production clone included, has a project/ or loop/ branch checked out."""
    code, out, error = run_git(paths["production"], "worktree", "list", "--porcelain")
    if code != 0:
        raise Failed(f"cannot list the work trees of {paths['production']}: {error}")
    here = os.path.normcase(os.path.realpath(paths["production"]))
    for block in out.split("\n\n"):
        where = re.search(r"^worktree (.+)$", block, re.MULTILINE)
        branch = re.search(r"^branch refs/heads/((?:project|loop)/\S+)$", block, re.MULTILINE)
        if not (where and branch):
            continue
        if os.path.normcase(os.path.realpath(where.group(1))) == here:
            raise Failed(f"the production clone {where.group(1)} has {branch.group(1)} checked out: a run may be in "
                         "progress there (a single run has no other sign); finish or stop it, and check out the "
                         "default branch, first")
        raise Failed(f"{branch.group(1)} is checked out in the work tree {where.group(1)}; finish or stop it first")


def refuse_unsafe_folder(paths):
    """Refuse a folder with links, a folder of an unknown kind, or work git has not recorded; check the upstream."""
    folder = paths["folder"]
    for root, dirs, names in os.walk(folder):
        for name in dirs + names:
            if os.path.islink(os.path.join(root, name)):
                raise Failed(f"{os.path.join(root, name)} is a symbolic link; remove it, then migrate")
    for name in sorted(os.listdir(folder)):
        if os.path.isdir(os.path.join(folder, name)) and not name.startswith(".") and name != LEGACY \
                and not loop_paths.SPEC_FOLDER.match(name):
            raise Failed(f"{os.path.join(folder, name)} is a folder this migration does not know (layout 1 has "
                         "project/ and NNN-slug/ only); move it out, then migrate")
    if not loop_features.in_git(paths):
        return
    code, out, error = run_git(paths["specs"], "status", "--porcelain", "--", folder)
    if code != 0 or out.strip():
        raise Failed(f"{folder} has changes git has not committed; commit or remove them first"
                     + (f": {error}" if code else ""))
    if loop_features.has_upstream(paths):
        loop_features.fetch(paths)
        behind = run_git(paths["specs"], "rev-list", "--count", "HEAD..@{u}")[1]
        if behind.strip() != "0":
            raise Failed(f"the specs repo is {behind.strip()} commit(s) behind its upstream; pull it, then migrate")


def read_status(folder):
    """Return the project's status.json as a dict, None when it has none; an unreadable one refuses."""
    path = os.path.join(folder, "status.json")
    if not os.path.exists(path):
        return None
    try:
        status = loop_features.read_json(path)
    except NotSet as error:
        raise Failed(str(error)) from error
    if not isinstance(status.get("items"), dict):
        raise Failed(f"{path} has no items; it cannot be told from a run in progress")
    return status


def refuse_half_migrated(paths):
    """Refuse a folder an earlier migration left half done: no marker, but a split (split.md) is already there."""
    folder = paths["folder"]
    splits = sorted(loop_paths.child_dirs(folder, loop_paths.SPLIT_FILE))
    if os.path.exists(os.path.join(folder, loop_paths.LAYOUT)) or not splits:
        return
    where = f"git -C {paths['specs']}"
    raise Failed(
        f"{folder} is half migrated: it has {', '.join(splits)} (split.md) but no {loop_paths.LAYOUT}; an earlier "
        "migration stopped part-way. Nothing is guessed. To go back to before it: "
        f"1. {where} status --short -- {folder}   (remove what is untracked there by hand, keep nothing of the "
        f"migration); 2. {where} log --oneline --grep 'specs layout 2' -- {folder}   (the migration's commits, "
        f"newest first); 3. {where} revert --no-edit <newest>^..<oldest>   (one new commit that undoes them; "
        "no reset); then migrate again. Or finish it by hand and write the marker "
        f"({loop_paths.LAYOUT_LINE!r} in {loop_paths.LAYOUT}).")


def split_name(paths, project):
    """Return the split's name: the slug of the Project branch line of preflight.md (and of brief.md when it says)."""
    named = {}
    for document in ("preflight.md", "brief.md"):
        found = BRANCH.search(read(os.path.join(project, document)))
        if found:
            named[document] = found.group(2)
    if "preflight.md" not in named:
        raise Failed(f"{os.path.join(project, 'preflight.md')} has no 'Project branch: project/[name]' line; "
                     "the split is named from it")
    if len(set(named.values())) > 1:
        raise Failed(f"preflight.md and brief.md name different project branches ({named}); fix one, then migrate")
    name = named["preflight.md"]
    if not loop_paths.valid_split_name(name):
        raise Failed(f"the project branch project/{name} cannot be a split name (up to 40 lowercase letters, digits, "
                     "single hyphens; not reserved, not starting with digits and a hyphen)")
    return name


def given_names(args):
    """Return {item id: name} from the --name W001=name options; a malformed one refuses."""
    found = {}
    for each in args.name or ():
        token, equals, name = each.partition("=")
        if not (equals and ITEM_ID.match(token) and name):
            raise Failed(f"--name {each!r} is not W001=feature-name")
        found[token] = name
    return found


def plan_names(items, given, accept):
    """Return [(item, name or None, source, problem)]: the name given, or proposed from the Goal, and what is wrong."""
    for token in given:
        if token not in {item[0] for item in items}:
            raise Failed(f"--name {token}: backlog.md has no such item")
    rows, used = [], {}
    for item in items:
        if item[0] in given:
            name, source = given[item[0]], "given"
        else:
            name, source = slug(goal_of(item)), "proposed"
        problem = None
        if not loop_paths.FEATURE_NAME.match(name):
            problem = f"{name!r} is not a feature name (3 to 48 lowercase letters, digits, single hyphens)"
        elif loop_paths.reserved_name(name):
            problem = f"{name} is reserved by the layout"
        elif name in used:
            problem = f"{name} is also the name of {used[name]}"
        elif source == "proposed" and not accept:
            problem = "not chosen: give it with --name or accept the proposals with --accept-proposed-names"
        used.setdefault(name, item[0])
        rows.append((item, name, source, problem))
    return rows


def check_free(paths, names, split):
    """Refuse a name that is a split's or that a pushed loop/ branch already uses."""
    for name in names:
        if name == split:
            raise Failed(f"{name} is the name of the split; a feature and a split never share a name")
        if loop_features.pushed_branch(paths, name):
            raise Failed(f"the branch loop/{name} exists on origin from an earlier run; choose another name")


def inspect(paths, args):
    """Return the plan for the project folder, or None when there is nothing to do; refuse what is ambiguous."""
    folder, project = paths["folder"], os.path.join(paths["folder"], LEGACY)
    refuse_unsafe_folder(paths)
    refuse_worktrees(paths)
    specs = sorted(loop_paths.spec_folders(folder).values())
    status = read_status(project) if os.path.isdir(project) else None
    plan = {"split": None, "kind": None, "items": [], "legacy": [], "singles": [], "documents": [], "notes": []}
    if os.path.isdir(project):
        plan["split"] = split_name(paths, project)
        finished = bool(status) and all(isinstance(entry, dict) and entry.get("state") in loop_features.FINAL
                                        for entry in status["items"].values())
        refuse_running(paths, status or {}, finished)
        if status and not finished:
            waiting = sorted(name for name, entry in status["items"].items() if entry.get("state")
                             not in loop_features.FINAL)
            raise Failed(f"the project is in progress (not finished: {', '.join(waiting)}); finish or stop it first")
        plan["kind"] = "finished" if status else "unstarted"
    else:
        refuse_running(paths, {}, False)
    inside = os.path.exists(os.path.join(folder, "project-verify.md"))
    if plan["kind"] == "unstarted" and inside:
        raise Failed("project-verify.md exists but the project has no status.json; nothing says which it is")
    if plan["kind"] == "finished" and not inside:
        raise Failed("the project is finished (every item merged, failed or parked) but has no project-verify.md; "
                     "run finish first")
    if plan["kind"] == "finished" and not read(os.path.join(project, "backlog.md")):
        raise Failed("a finished project has no backlog.md; its features cannot be written")
    if plan["kind"] == "unstarted":
        plan_unstarted(paths, args, plan, project)
    if plan["kind"] == "finished":
        plan_finished(paths, plan, project, status, specs)
    else:
        plan_singles(plan, specs, paths)
    return plan


def plan_unstarted(paths, args, plan, project):
    """Fill the plan of a project that has not started: one feature per backlog item and the documents to rewrite."""
    text = read(os.path.join(project, "backlog.md"))
    if not text:
        raise Failed(f"{project} has no backlog.md; it cannot be told which items to migrate")
    items = backlog_items(text)
    rows = plan_names(items, given_names(args), args.accept_proposed_names)
    plan["items"] = [{"id": item[0], "title": item[1], "name": name, "source": source, "problem": problem,
                      "item": item} for item, name, source, problem in rows]
    mapping = {row["id"]: row["name"] for row in plan["items"]}
    for name in ("brief.md", "rules.md", "decisions.md", "preflight.md", "human-checks.md", "design.md"):
        rewrite(read(os.path.join(project, name)), mapping, name, True)
        if ITEM_TOKEN.search(read(os.path.join(project, name))):
            plan["documents"].append(name)
    plan["documents"] += sorted(f"checks/{name}" for name in (os.listdir(os.path.join(project, "checks"))
                                if os.path.isdir(os.path.join(project, "checks")) else ())
                                if name.endswith(".md") and ITEM_TOKEN.search(
                                    read(os.path.join(project, "checks", name))))
    for name in plan["documents"]:
        rewrite(read(os.path.join(project, name)), mapping, name, True)
    for row in plan["items"]:
        feature_text(row["name"], row["item"], mapping, True)
    if any(row["problem"] is None for row in plan["items"]) or not plan["items"]:
        check_free(paths, [row["name"] for row in plan["items"] if row["problem"] is None], plan["split"])


def plan_finished(paths, plan, project, status, specs):
    """Fill the plan of a finished project: its item folders become features of its split, the others single runs."""
    approval = os.path.join(project, loop_paths.APPROVAL_FILE)
    items = {item[0]: item for item in backlog_items(read(os.path.join(project, "backlog.md")))}
    if status.get("branch") not in (None, f"project/{plan['split']}"):
        raise Failed(f"status.json says the branch is {status.get('branch')} but preflight.md says "
                     f"project/{plan['split']}")
    claimed = {entry.get("spec"): token for token, entry in status["items"].items() if entry.get("spec")}
    for name in specs:
        old = loop_paths.read_item(os.path.join(paths["folder"], name))
        if old is None:
            plan["singles"].append(name)
            continue
        entry = status["items"].get(old["item"])
        if entry is None or entry.get("spec") != name:
            raise Failed(f"{name}/item.json names {old['item']} but status.json does not say it ran there")
        if old["base"] != f"project/{plan['split']}":
            raise Failed(f"{name}/item.json has the base {old['base']}, not project/{plan['split']}")
        if not os.path.isfile(approval) or sha256_of(approval) != old["approval"]:
            raise Failed(f"{name}/item.json carries an approval that is not the one in project/approval.json")
        if old["item"] not in items:
            raise Failed(f"{name}/item.json names {old['item']}, which backlog.md does not hold")
        plan["legacy"].append((name, old["item"]))
    for name in sorted(set(claimed) - {name for name, _ in plan["legacy"]}):
        raise Failed(f"status.json says an item ran in {name}, but there is no such spec folder with an item.json")
    check_legacy_names(plan, [name for name, _ in plan["legacy"]] + plan["singles"])


def check_legacy_names(plan, names):
    """Refuse a legacy folder name that cannot be a feature name; names are kept verbatim, never changed."""
    for name in names:
        if not loop_paths.FEATURE_NAME.match(name) or loop_paths.reserved_name(name) or name == plan["split"]:
            raise Failed(f"the spec folder {name} cannot keep its name as a feature (3 to 48 lowercase letters, "
                         "digits, single hyphens); a feature's name is also its branch loop/[name], so nothing "
                         "renames it for you")


def plan_singles(plan, specs, paths):
    """Fill the plan of a folder with no project/: every spec folder is a single run; one with item.json refuses."""
    for name in specs:
        if loop_paths.read_item(os.path.join(paths["folder"], name)) is not None:
            raise Failed(f"{name}/item.json says it is an item of a project, but there is no project/ folder "
                         "or the project has not run; nothing says where it belongs")
        plan["singles"].append(name)
    check_legacy_names(plan, plan["singles"])


def describe(plan, paths):
    """Return the lines of the plan, as a dry run prints them."""
    lines = [f"layout 1 -> layout 2 for {paths['folder']}"]
    if plan["split"]:
        lines.append(f"- project/ -> {plan['split']}/  ({plan['kind']} project)")
    for row in plan["items"]:
        mark = f"[{row['source']}]" + (f"  <- {row['problem']}" if row["problem"] else "")
        lines.append(f"- {row['id']} ({row['title']}) -> {plan['split']}/{row['name'] or '?'}/feature.md  {mark}")
    if plan["items"]:
        lines.append("- approval: not carried over; backlog.md is gone, so approve the split and its features again")
    lines += [f"- ids in {name} become feature names" for name in plan["documents"]]
    lines += [f"- {old} -> {plan['split']}/{old}/  (feature {old}, was {token}; item.json rewritten)"
              for old, token in plan["legacy"]]
    lines += [f"- {old} -> single/{old}/  (a single run; feature {old})" for old in plan["singles"]]
    if plan["kind"] == "finished":
        lines.append(f"- {plan['split']} is marked 'legacy: yes' in split.md; the driver does not run it again")
    lines.append("- .layout written last; one commit per step, pushed once at the end")
    return lines


def move(paths, source, target):
    """Move a folder or file with git mv when git tracks it, else a plain rename; the target's parent must exist."""
    if loop_features.in_git(paths) and run_git(paths["specs"], "ls-files", "--", source)[1].strip():
        loop_paths.must(paths, "move a folder", "mv", source, target)
    else:
        os.rename(source, target)


def commit(paths, message):
    """Commit everything this migration changed in the project folder, when the specs repo is a git repository."""
    if not loop_features.in_git(paths):
        return
    only = [paths["folder"], f":(exclude){os.path.join(paths['folder'], loop_paths.LOCK)}"]
    loop_paths.must(paths, "stage the migration", "add", "-A", "--", *only)
    if run_git(paths["specs"], "diff", "--cached", "--quiet", "--", *only)[0] != 0:
        loop_paths.must(paths, "commit the migration", "commit", "-q", "-m", message, "--", *only)


def step_project(paths, plan):
    """Step 1: project/ becomes the split; an unstarted project's backlog becomes one feature.md per item."""
    if not plan["split"]:
        return
    folder, split = paths["folder"], os.path.join(paths["folder"], plan["split"])
    move(paths, os.path.join(folder, LEGACY), split)
    mapping = {row["id"]: row["name"] for row in plan["items"]}
    write_atomic(os.path.join(split, loop_paths.SPLIT_FILE),
                 "kind: project\n" + ("legacy: yes\n" if plan["kind"] == "finished" else ""))
    if plan["kind"] == "finished":
        move(paths, os.path.join(folder, "project-verify.md"), os.path.join(split, "project-verify.md"))
        return
    for row in plan["items"]:
        where = {**paths, "folder": split}
        os.makedirs(os.path.join(split, row["name"]))
        loop_paths.write_claim(where, row["name"], uuid.uuid4().hex)
        write_atomic(os.path.join(split, row["name"], loop_paths.FEATURE_FILE),
                     feature_text(row["name"], row["item"], mapping, True))
    for name in plan["documents"]:
        path = os.path.join(split, name)
        write_atomic(path, rewrite(read(path), mapping, name, True))
    os.remove(os.path.join(split, "backlog.md"))


def step_specs(paths, plan):
    """Step 2: item folders of a finished project go to its split, single runs to the split single; names kept."""
    folder, split = paths["folder"], os.path.join(paths["folder"], plan["split"] or "")
    items = {item[0]: item for item in backlog_items(read(os.path.join(split, "backlog.md")))} if plan["legacy"] else {}
    mapping = {token: name for name, token in plan["legacy"]}
    content = loop_paths.approved_content(os.path.join(split, loop_paths.APPROVAL_FILE)) if plan["legacy"] else None
    for old, token in plan["legacy"]:
        target = os.path.join(split, old)
        move(paths, os.path.join(folder, old), target)
        loop_paths.write_item(target, {"feature": old, "base": f"project/{plan['split']}", "split_content": content,
                                       "feature_content": NO_APPROVAL})
        write_atomic(os.path.join(target, loop_paths.FEATURE_FILE),
                     feature_text(old, items[token], mapping, False, legacy=True))
    if plan["singles"]:
        single = os.path.join(folder, "single")
        os.makedirs(single)
        write_atomic(os.path.join(single, loop_paths.SPLIT_FILE), "kind: single\n")
        for old in plan["singles"]:
            move(paths, os.path.join(folder, old), os.path.join(single, old))
            write_atomic(os.path.join(single, old, loop_paths.FEATURE_FILE), stub_text(old, old))


def step_marker(paths, plan):
    """Step 3: write the layout marker (with the claim and the ignore file, when they are new) and commit it."""
    loop_features.prepare(paths)


def apply(paths, plan, args):
    """Apply the plan step by step, one commit per step, then push once; a step that fails stops it, pushing nothing."""
    bad = [row for row in plan["items"] if row["problem"]]
    if bad:
        raise Failed("; ".join(f"{row['id']}: {row['problem']}" for row in bad))
    lock = loop_features.lock_folder(paths)
    done = []
    try:
        for label, step in zip(STEPS, (step_project, step_specs, step_marker)):
            try:
                if label != STEPS[2]:
                    step(paths, plan)
                    commit(paths, f"{paths['project']}: specs layout 2, {label}")
                else:
                    step(paths, plan)
            except (OSError, NotSet, Failed) as error:
                where = f"; done and committed locally: {', '.join(done)}" if done else ""
                raise Failed(f"stopped at the step '{label}': {error}{where}; nothing was pushed, and git status "
                             "and git log show where it stopped") from error
            done.append(label)
    finally:
        os.remove(lock)
    if loop_features.in_git(paths) and loop_features.has_upstream(paths):
        loop_features.push(paths, "the layout 2 migration")
        done.append("pushed")
    return done


def main(argv=None):
    """Print the migration plan; with --apply do it. Exit 0 when done, planned or nothing to do, 2 when refused."""
    console_replace()
    parser = argparse.ArgumentParser(prog="loop_migrate.py", description=__doc__)
    parser.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    parser.add_argument("--specs", help="use this specs repo for this call instead of the saved one")
    parser.add_argument("--apply", action="store_true", help="do it; without it the plan is printed, nothing changes")
    parser.add_argument("--name", action="append", metavar="W001=feature-name",
                        help="the name of a backlog item as a feature (repeatable)")
    parser.add_argument("--accept-proposed-names", action="store_true",
                        help="use the names proposed from each item's Goal for the items --name does not name")
    args = parser.parse_args(argv)
    try:
        paths = loop_paths.locate(args.repo, args.specs)
        refuse_half_migrated(paths)
        if paths["layout"] == 2:
            print(f"nothing to do: {paths['folder']} is laid out as layout 2 already")
            return 0
        if paths["layout"] is None:
            print(f"nothing to do: {paths['folder']} holds no project/ or NNN-slug/ folder")
            return 0
        plan = inspect(paths, args)
        print("\n".join(describe(plan, paths)))
        if loop_features.in_git(paths) and loop_features.has_upstream(paths):
            print("(git fetch was run on the specs repo to check it is current; nothing else was touched)")
        if not args.apply:
            print("dry run: nothing changed; run again with --apply to do it")
            return 0
        done = apply(paths, plan, args)
        print(f"migrated: {', '.join(done)}")
        return 0
    except (NotSet, Failed) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
