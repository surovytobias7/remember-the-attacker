"""The ``rta`` subcommands: one module per command, found at start-up.

A new command is a new module here with ``register(commands)`` that adds a subcommand named
after the module. Nothing else changes, so parallel branches that add commands never edit the
same file. Modules whose name starts with ``_`` are helpers, not commands.
"""

from __future__ import annotations

import argparse
import importlib
import pkgutil
from types import ModuleType

from pydantic import ValidationError

from rta.config import Settings, env_files, load_settings


def command_modules() -> list[ModuleType]:
    """Every command module, in name order (the order ``rta --help`` lists them)."""
    names = sorted(info.name for info in pkgutil.iter_modules(__path__) if not info.name.startswith("_"))
    return [importlib.import_module(f"{__name__}.{name}") for name in names]


def register_all(commands: argparse._SubParsersAction) -> None:
    for module in command_modules():
        register = getattr(module, "register", None)
        if register is None:
            raise RuntimeError(f"{module.__name__} has no register(); prefix a helper module's name with _")
        register(commands)


def settings_or_report() -> Settings | None:
    """Load the settings, or report why not (by setting name only) and return None."""
    try:
        return load_settings()
    except ValidationError as exc:
        # Report only the setting names. exc.errors() still holds the input values (a secret,
        # possibly), so nothing but each error's ``loc`` may be printed.
        names = sorted({str(err["loc"][0]) for err in exc.errors() if err.get("loc")})
        # Errors without a location come from cross-field checks, whose messages name settings
        # only; pydantic leaves the input out (hide_input_in_errors).
        names += [str(err["msg"]).removeprefix("Value error, ") for err in exc.errors() if not err.get("loc")]
        print(f"Invalid settings: {', '.join(names) if names else 'see the settings files'}")
    except (OSError, UnicodeDecodeError):
        files = ", ".join(str(path) for path in env_files() if path.exists())
        print(f"Could not read a settings file ({files}); it must be readable UTF-8 text.")
    return None
