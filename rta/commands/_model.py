"""Options shared by the commands that run model agents (``rta run``, ``rta eval``, ``rta reported``),
and building their ``ModelClient``. A helper module (its name starts with ``_``), not a command.

Both commands include tuning runs (``rta run`` runs the tuning worlds only, except on its live path,
which also takes the development worlds; ``rta eval`` fits every arm on them before its development
worlds, with the same client), and the protocol disables the rules-only fallback in tuning and
reported runs. So the client is always strict: a call whose retries ran out fails the run, which
resumes from the cached answers when started again, except on the live path and in ``rta reported``
(the reported runs on FakeMeko), where every run and repeat has a new run id and starts with no
cached answers (docs/live-runs.md, docs/reported-runs.md).
``--no-fallback`` is kept so that the commands written with it still parse; it changes nothing."""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from rta.detect.model_client import ModelClient

DEFAULT_PARALLEL = 4


def add_model_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("model agents (docs/model-mode.md)")
    group.add_argument(
        "--parallel", type=_positive, default=DEFAULT_PARALLEL,
        help=f"model calls at a time (default {DEFAULT_PARALLEL}); decisions are those of a sequential run",
    )  # fmt: skip
    group.add_argument(
        "--no-fallback", action="store_true",
        help="always on: a model call whose retries ran out fails the run, never falls back to the"
        " rules (the protocol's setting for tuning and reported runs); kept for older commands",
    )  # fmt: skip
    group.add_argument(
        "--model-cache", choices=("run", "shared", "off"), default="run",
        help="answers kept under data/generated/model-cache: run (default) = a stopped run resumes with"
        " its own answers (not a live run or rta reported: each run there has a new run id and finds"
        " none); shared = runs share answers to"
        " identical inputs (development only);"
        " off = keep nothing",
    )  # fmt: skip


def _positive(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        value = 0
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be a whole number of at least 1, got {text!r}")
    return value


def client_from_args(args: argparse.Namespace) -> ModelClient | None:
    """The model client the options describe, or None after reporting why it cannot be built
    (setting names only, never values). Always strict: no rules-only fallback (module docstring)."""
    from pydantic import ValidationError

    from rta.detect.model_client import ModelClient

    try:
        return ModelClient.from_settings(strict=True, parallel=args.parallel, cache_mode=args.model_cache)
    except ValidationError as exc:
        names = sorted({str(err["loc"][0]) for err in exc.errors() if err.get("loc")})
        print(f"Invalid model settings: {', '.join(names) or 'see the settings files'}")
    except (OSError, ValueError, KeyError) as exc:
        print(f"Could not read the model pin (rta/detect/model_pin.json): {type(exc).__name__}")
    return None
