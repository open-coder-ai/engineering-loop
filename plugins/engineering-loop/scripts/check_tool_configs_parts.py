"""Compare the counted parts of a changed config file for check_tool_configs.py."""
import fnmatch
import re

import check_dependencies
from check_dependencies import CannotCheck
from check_tool_configs_meaning import meaning

HOOK_ID = re.compile(r"^\s*-\s*id:\s*(\S+)", re.MULTILINE)
NO_OP = re.compile(r"\s*(?:|:|true|exit\s+0|echo\b[^&|;<>$`()\n]*)\s*")  # the whole script does nothing
INI_HEADER = re.compile(r"\[(.+)\]")  # as configparser reads a header: at the start of a line, text after it ignored


def dotted(data, name):
    """Return the value at a dotted key path of parsed TOML or JSON, or None when absent."""
    for key in name.split("."):
        if not isinstance(data, dict) or key not in data:
            return None
        data = data[key]
    return data


def ini_parts(text, patterns):
    """Return {section: its lines} for the sections a 'section' or 'section#key' pattern names (a key's value lines)."""
    rules, found, current, kept = [], {}, None, False
    for pattern in patterns:
        section, _, key = pattern.partition("#")
        rules.append((section, key.casefold()))
    for raw in text.splitlines():
        line = raw.strip()
        header = INI_HEADER.match(raw)
        if header:
            current = header.group(1)
            keys = [key for section, key in rules if fnmatch.fnmatchcase(current, section)]
            if not keys:
                current = None
                continue
            found[current] = []
            current_keys = None if "" in keys else set(keys)
            kept = False
        elif current is not None and line and not line.startswith(("#", ";")):
            if raw[:1] in " \t":
                if kept:
                    found[current].append(line)
                continue
            name = re.split(r"[=:]", line, maxsplit=1)[0].strip().casefold()
            kept = current_keys is None or name in current_keys
            if kept:
                found[current].append(line)
    return found


def counted_parts(rule, text, path):
    """Return the counted parts of a shared file as comparable values."""
    if text is None:
        return {}
    if "toml" in rule:
        data = check_dependencies.parse_toml(text)
        return {name: dotted(data, name) for name in rule["toml"]}
    if "json" in rule:
        data = check_dependencies.parse_json(text)
        if not isinstance(data, dict):
            raise CannotCheck(f"{path} is not a JSON object")
        found = {name: dotted(data, name) for name in rule["json"]}
        scripts = data.get("scripts")
        checks = rule.get("noop_scripts", [])
        found["scripts.*"] = ({name: value for name, value in scripts.items()
                               if any(fnmatch.fnmatchcase(name, pattern) for pattern in checks)}
                              if isinstance(scripts, dict) else None)
        return found
    if "ini" in rule:
        return ini_parts(text, rule["ini"])
    return {"hooks": frozenset(HOOK_ID.findall(text))}


def script_changes(before, after):
    """Return what happened to the check scripts: one edited or removed, or a new one that does nothing."""
    old, new = before.get("scripts.*") or {}, after.get("scripts.*") or {}
    found = []
    for name in sorted(set(old) | set(new)):
        if name in old and new.get(name) == old[name]:
            continue
        if name in new and no_op(new[name]):
            found.append(f"scripts.{name} (now does nothing)")
        elif name in old:
            found.append(f"scripts.{name}")
    return found


def no_op(value):
    """Say whether a script value does nothing and exits 0 as a whole: true, :, exit 0, or a lone echo."""
    return isinstance(value, str) and NO_OP.fullmatch(value) is not None


def what_changed(rule_old, rule_new, status, old_path, new_path, old, new):
    """Return a short phrase for what changed in a listed file, or '' when nothing that counts did."""
    if status in "RC":
        return f"{'renamed' if status == 'R' else 'copied'} from {old_path}"
    if old == new:
        return ""
    if rule_new == "name" or rule_old == "name":
        if old is None or new is None:
            return "added" if old is None else "deleted"
        return "" if meaning(new_path, old) == meaning(new_path, new) else "changed"
    rule = rule_new or rule_old
    before = counted_parts(rule, check_dependencies.text_of(old, old_path) if old is not None else None, old_path)
    after = counted_parts(rule, check_dependencies.text_of(new, new_path) if new is not None else None, new_path)
    if "removed_ids" in rule:
        gone = sorted(before.get("hooks", frozenset()) - after.get("hooks", frozenset()))
        return "removed hook " + ", ".join(gone) if gone else ""
    names = sorted(key for key in set(before) | set(after) if key != "scripts.*" and before.get(key) != after.get(key))
    names += script_changes(before, after)
    return "changed " + ", ".join(names) if names else ""
