"""Read the packages a diff adds to the dependency manifests, and the notes about them."""
import os
import posixpath
import stat

import loop_md
import loop_paths
from check_dependencies_files import (
    bytes_at_revision,
    bytes_in_worktree,
    manifest_move_info,
    parse_go_mod,
    python_name,
    text_of,
)
from check_dependencies_json import (
    NON_REGISTRY_SPEC,
    RUNTIME_SECTIONS,
    bundled_names,
    package_json_sections,
    package_json_specs,
    parse_package_json,
)
from check_dependencies_names import (
    MAX_MANIFESTS_PER_RUN,
    MAX_NAME_CHARS,
    MAX_TOTAL_MANIFEST_BYTES,
    CannotCheck,
    NotChecked,
    manifest_kind,
    shown,
    unparsed_manifest_reason,
)
from check_dependencies_requirements import parse_requirements
from check_dependencies_toml import cargo_dependencies, parse_pyproject, parse_toml
from check_sizing import is_test


def parse_dependencies(path, text, notes=None, sources=None):
    """Return the package names a manifest declares, parsed by its own format."""
    kind = manifest_kind(path)
    text = text.removeprefix("\ufeff")
    if kind is None:
        raise CannotCheck(f"{path} is not a dependency manifest")
    if kind == "package.json":
        found = parse_package_json(text)
    elif kind == "requirements":
        found = parse_requirements(text, notes, path, sources)
    elif kind == "pyproject.toml":
        found = parse_pyproject(text, notes, path, sources)
    elif kind == "go.mod":
        found = parse_go_mod(text, notes, path)
    elif kind == "cargo.toml":
        found = cargo_dependencies(parse_toml(text), notes, path, sources)
    else:
        raise CannotCheck(f"{path} is not a supported format")
    for name in found:
        if len(name) > MAX_NAME_CHARS:
            raise CannotCheck(f"{path} has a package name over {MAX_NAME_CHARS} characters: {name[:60]}")
    return found


def read_manifest_pair(repo, base, head, path, old_path=None):
    """Return the old and new manifest bytes at the two revisions being compared."""
    old_data = bytes_at_revision(repo, base, old_path or path)
    new_data = bytes_at_revision(repo, head, path) if head else bytes_in_worktree(repo, path)
    return old_data, new_data


def manifest_additions(path, old_data, new_data, notes=None):
    """Return package names added between two manifest byte strings."""
    if new_data is None:
        return set()
    old_text = text_of(old_data, path) if old_data is not None else ""
    new_text = text_of(new_data, path)
    old_sources, new_sources = {}, {}
    old = parse_dependencies(path, old_text, notes, old_sources) if old_data is not None else set()
    new = parse_dependencies(path, new_text, notes, new_sources)
    kind = manifest_kind(path)
    if notes is not None:
        for name in sorted(new_sources):
            if not new_sources[name]:
                continue
            if old_data is None or name not in old:
                if not new_sources[name].startswith(("registry:", "source:")):
                    notes.append(f"{path}: {name} is added from a git or URL source; "
                                 "the plan names the package, not that source")
            elif new_sources[name] != old_sources.get(name):
                notes.append(f"{path}: source of {name} changed: {shown(old_sources.get(name) or 'registry', 60)} -> "
                             f"{shown(new_sources[name], 60)}")
    if kind == "package.json" and notes is not None:
        old_specs = package_json_specs(old_text) if old_data is not None else {}
        for name, spec in sorted(package_json_specs(new_text).items()):
            if not NON_REGISTRY_SPEC.match(spec):
                continue
            if name not in old_specs:
                notes.append(f"{path}: {name} is added from {spec[:80]}; the plan names the package, not that source")
            elif spec != old_specs[name]:
                notes.append(f"{path}: {name} now comes from {spec[:80]}")
    if kind == "package.json" and notes is not None:
        old_sections = package_json_sections(old_text) if old_data is not None else {}
        for name, sections in sorted(package_json_sections(new_text).items()):
            if name in old_sections and sections.intersection(RUNTIME_SECTIONS) and not (
                    old_sections[name].intersection(RUNTIME_SECTIONS)):
                notes.append(f"{path}: {name} moved into {', '.join(sorted(sections))} from "
                             f"{', '.join(sorted(old_sections[name]))}")
        old_bundled = bundled_names(old_text) if old_data is not None else set()
        for name in sorted(bundled_names(new_text) - old_bundled):
            notes.append(f"{path}: {'every dependency' if name == '*' else name} is now bundled")
    if kind in ("requirements", "pyproject.toml"):
        old = {python_name(name) for name in old}
        new = {python_name(name) for name in new}
    return new - old


READ_MANIFEST_NAMES = ("package.json", "requirements.txt", "pyproject.toml", "Cargo.toml", "go.mod")
MAX_PROBED_FOLDERS = 200


def special_manifests(repo, files):
    """Return the manifests git cannot list because they are not regular files (a FIFO, a socket), by path.

    git skips such a file whether tracked or not, so the five names read here are looked at in each changed folder.
    """
    folders = sorted({posixpath.dirname(path) for path in files} | {""})[:MAX_PROBED_FOLDERS]
    found = []
    for folder in folders:
        for name in READ_MANIFEST_NAMES:
            path = posixpath.join(folder, name)
            try:
                mode = os.lstat(os.path.join(repo, *path.split("/"))).st_mode
            except OSError:
                continue
            if not (stat.S_ISREG(mode) or stat.S_ISLNK(mode) or stat.S_ISDIR(mode)):
                found.append(path)
    return found


def check_manifests(repo, base, head, files):
    """Return the added packages, failures, checked paths and non-blocking notes for a task diff."""
    def looks_like_manifest(path):
        """Return whether a path is a dependency manifest, read or not."""
        return bool(manifest_kind(path) or unparsed_manifest_reason(path))

    dependency_files = [path for path in files if looks_like_manifest(path)]
    dropped, listing_notes, special = [], [], []
    if not head:  # an untracked file under a build-output folder is left out of the changed files
        special = [path for path in special_manifests(repo, files) if path not in files]
        code, out, error = loop_paths.run_git(repo, "ls-files", "--others", "--exclude-standard", "-z")
        if code != 0:
            listing_notes.append(f"(untracked files): git ls-files failed: {error[:80]}")
        dropped = sorted(path for path in out.split("\0") if path and path not in files and looks_like_manifest(path))
    if not dependency_files and not dropped and not listing_notes and not special:
        return [], [], [], []
    added_packages, cannot, checked = [], [], []
    notes = (listing_notes + [f"{path}: in a build-output folder, not read" for path in dropped]
             + [f"{path}: not a regular file" for path in special])
    total_bytes, attempted, limited = 0, 0, False
    try:
        renames, added_files, deleted_files = manifest_move_info(repo, base, head)
    except CannotCheck:
        renames, added_files, deleted_files = {}, set(), set()
    deleted_kinds = {manifest_kind(path) for path in deleted_files}
    for path in sorted(dependency_files):
        if is_test(path):
            notes.append(f"{path}: test directory")
            continue
        unparsed = unparsed_manifest_reason(path)
        if unparsed:
            notes.append(f"{path}: {unparsed}")
            continue
        kind = manifest_kind(path)
        if path in added_files and path not in renames and kind in deleted_kinds:
            notes.append(f"{path}: moved manifest not compared")
            continue
        if limited or attempted >= MAX_MANIFESTS_PER_RUN:
            notes.append(f"{path}: limit")
            limited = True
            continue
        attempted += 1
        try:
            old_data, new_data = read_manifest_pair(repo, base, head, path, renames.get(path))
            if head and old_data is None and loop_md.is_build_output(path):  # the worktree mode leaves these out too
                raise NotChecked("in a build-output folder, not read")
            size = (len(old_data) if old_data is not None else 0) + (len(new_data) if new_data is not None else 0)
            if total_bytes + size > MAX_TOTAL_MANIFEST_BYTES:
                notes.append(f"{path}: limit")
                limited = True
                continue
            total_bytes += size
            added = manifest_additions(path, old_data, new_data, notes)
            if new_data is not None:  # a deleted manifest adds nothing and claims nothing
                checked.append(path)
        except NotChecked as error:
            notes.append(f"{path}: {error}")
            continue
        except CannotCheck as error:
            cannot.append((path, str(error)))
            continue
        except Exception as error:  # noqa: BLE001 - a checker bug must not read as a verdict on the plan
            cannot.append((path, f"unexpected {type(error).__name__}: {error}"))
            continue
        added_packages += [(path, name) for name in sorted(added)]
    notes = list(dict.fromkeys(notes))
    checked = [path for path in checked if not any(note.startswith(path + ": ") for note in notes)]
    return added_packages, cannot, checked, notes
