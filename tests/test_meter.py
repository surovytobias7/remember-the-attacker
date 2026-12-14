"""`rta meter` (the owner's isolated metering test, L8): it runs on FakeMeko, and every refusal
comes before any Meko call. No live call is ever made here."""

from __future__ import annotations

import pytest

from rta.cli import main

LIVE_ENV = {
    "RTA_MEKO_MODE": "live",
    "MEKO_API_KEY": "not-a-real-key",
    "RTA_DATAPACK_SIGNALS": "00000000-0000-4000-8000-000000000001",
    "RTA_DATAPACK_PATTERNS": "00000000-0000-4000-8000-000000000002",
}


@pytest.mark.parametrize(("tool", "line"), [
    ("datapack_describe", "datapack_describe: 3 call(s) answered;"),
    ("memory_get_all", "memory_get_all: 3 call(s) answered, 3 page(s) in all (1, 1, 1);"),
])  # fmt: skip
def test_runs_on_fakemeko(tool: str, line: str, capsys) -> None:
    assert main(["meter", "--tool", tool, "--calls", "3"]) == 0
    out = capsys.readouterr().out
    assert line in out
    assert "FakeMeko: nothing went to Meko" in out


def _no_gateway(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("a refused test must not open a gateway")

    monkeypatch.setattr("rta.memory.factory.open_gateway", refuse)


@pytest.mark.parametrize(("argv", "env", "message"), [
    (["--calls", "0"], {}, "--calls is 1 to 50"),
    (["--calls", "51"], {}, "--calls is 1 to 50"),
    (["--live-confirm"], {}, "--live-confirm is for RTA_MEKO_MODE=live"),
    ([], {"RTA_MEKO_MODE": "replay"}, "runs with RTA_MEKO_MODE=live"),
    ([], {"RTA_MEKO_MODE": "record"}, "runs with RTA_MEKO_MODE=live"),
    ([], LIVE_ENV, "confirm with --live-confirm"),
    (["--live-confirm"], LIVE_ENV, "never called from the tests"),
])  # fmt: skip
def test_refusals_come_before_any_call(
    argv: list[str], env: dict[str, str], message: str, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    _no_gateway(monkeypatch)
    assert main(["meter", "--tool", "datapack_describe", *argv]) == 2
    assert message in capsys.readouterr().out
