"""Patch a name of check_tests_locked where it is used: the script is split, and each module looks a name up."""
import contextlib
import sys
from unittest import mock


def binding_modules(name):
    """Return the loaded check_tests_locked modules that hold a global of this name: its owner and every importer."""
    return [module for key, module in list(sys.modules.items())
            if (key == "check_tests_locked" or key.startswith("check_tests_locked_")) and name in vars(module)]


@contextlib.contextmanager
def patch_locked(name, *given, **configure):
    """Replace the name in every check_tests_locked module that holds it, with one value or mock, like patch.object."""
    modules = binding_modules(name)
    if not modules:
        raise AttributeError(f"no check_tests_locked module holds {name}")
    new = given[0] if given else mock.MagicMock(**configure)
    with contextlib.ExitStack() as stack:
        for module in modules:
            stack.enter_context(mock.patch.object(module, name, new))
        yield new
