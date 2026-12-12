"""Refuse Python modes that remove the existing evidence assertions."""
import sys


def require_assertions(module_assertions_enabled):
    # This must be an explicit check: an assert here would remove the protection.
    # Each caller supplies its own compile-time state. Interpreter flags alone
    # miss a module explicitly compiled with optimize=1/2 in normal Python.
    if module_assertions_enabled is not True or not __debug__ or sys.flags.optimize:
        raise RuntimeError(
            'Evidence auditing requires Python assertions. '
            'Run without -O, -OO or PYTHONOPTIMIZE.'
        )
