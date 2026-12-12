"""Patch a name of preflight where it is used: preflight is split into modules, and each looks a name up itself."""
import contextlib
import sys
from unittest import mock

PREFLIGHT_MODULES = ("preflight", "preflight_base", "preflight_context", "preflight_files", "preflight_probe",
                     "preflight_repo", "preflight_rules", "preflight_token", "preflight_launch", "preflight_commands",
                     "preflight_agent")


class PatchPreflight(contextlib.ExitStack):
    """One patch per loaded preflight module that holds the name, all with the same value, like patch.object does."""

    def __init__(self, name, *given, **configure):
        super().__init__()
        self.modules = [sys.modules[module] for module in PREFLIGHT_MODULES
                        if module in sys.modules and name in vars(sys.modules[module])]
        if not self.modules:
            raise AttributeError(f"no preflight module holds {name}")
        self.new = given[0] if given else mock.MagicMock(**configure)
        self.patches = [mock.patch.object(module, name, self.new) for module in self.modules]

    def start(self):
        """Start every patch and return the value they put in place."""
        for patch in self.patches:
            self.enter_context(patch)
        return self.new

    def stop(self):
        """Stop every patch."""
        self.close()

    def __enter__(self):
        return self.start()


def patch_preflight(name, *given, **configure):
    """Return the patch of the name in every preflight module that holds it (a context manager with start and stop)."""
    return PatchPreflight(name, *given, **configure)
