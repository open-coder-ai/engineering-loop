"""Stand-in for the tree id: a hash of every file the project holds that no ignore file hides."""
import hashlib
import os
import subprocess


def tree_id(repo, run=""):
    """Return the id of the working tree; a commit of it changes nothing."""
    listed = subprocess.run(["git", "-C", repo, "ls-files", "-co", "--exclude-standard"], capture_output=True,
                            text=True, check=True).stdout
    seen = hashlib.sha256()
    for name in sorted(set(listed.splitlines())):
        if os.path.isfile(os.path.join(repo, name)):
            with open(os.path.join(repo, name), "rb") as handle:
                seen.update(name.encode() + b"\0" + handle.read())
    return seen.hexdigest()
