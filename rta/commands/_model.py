"""Options shared by the commands that run model agents (``rta run``, ``rta eval``), and building
their ``ModelClient``. A helper module (its name starts with ``_``), not a command."""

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
        help="a model call whose retries ran out fails the run instead of falling back to the rules"
        " (the protocol's setting for tuning and reported runs)",
    )  # fmt: skip
    group.add_argument(
        "--model-cache", choices=("run", "shared", "off"), default="run",
        help="answers kept under data/generated/model-cache: run (default) = a stopped run resumes with"
        " its own answers; shared = runs share answers to identical inputs (development only);"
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
    (setting names only, never values)."""
    from pydantic import ValidationError

    from rta.detect.model_client import ModelClient

    try:
        return ModelClient.from_settings(
            strict=args.no_fallback, parallel=args.parallel, cache_mode=args.model_cache
        )
    except ValidationError as exc:
        names = sorted({str(err["loc"][0]) for err in exc.errors() if err.get("loc")})
        print(f"Invalid model settings: {', '.join(names) or 'see the settings files'}")
    except (OSError, ValueError, KeyError) as exc:
        print(f"Could not read the model pin (rta/detect/model_pin.json): {type(exc).__name__}")
    return None
