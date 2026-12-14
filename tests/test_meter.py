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
    ("datapack_describe", "datapack_describe: 3 of 3 call(s) answered;"),
    ("memory_get_all", "memory_get_all: 3 of 3 call(s) answered, 3 page(s) in all (1, 1, 1);"),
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


def _answers(monkeypatch: pytest.MonkeyPatch, outcomes: list[object]) -> None:
    """``count_memories`` answers 0, returns None (a degraded gateway) or raises, in this order."""
    from rta.memory.gateway import MemoryGateway

    queue = list(outcomes)

    async def count_memories(self: MemoryGateway, pack: str = "signals") -> int | None:
        outcome = queue.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome  # type: ignore[return-value]

    monkeypatch.setattr(MemoryGateway, "count_memories", count_memories)


@pytest.mark.parametrize(("outcomes", "line"), [
    ([0, 0, None], "datapack_describe: 2 of 5 call(s) answered; the gateway opened one conversation first"),
    ([None], "datapack_describe: 0 of 5 call(s) answered\n"),
])  # fmt: skip
def test_a_degraded_gateway_stops_and_counts_only_answered_calls(
    outcomes: list[object], line: str, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    _answers(monkeypatch, outcomes)
    assert main(["meter", "--tool", "datapack_describe", "--calls", "5"]) == 3
    out = capsys.readouterr().out
    assert line in out
    assert "stopped early: the gateway degraded" in out


def test_a_meko_error_still_prints_the_summary(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    from rta.memory.errors import TransportFailed

    _answers(monkeypatch, [0, TransportFailed("datapack_describe", "retries ran out")])
    assert main(["meter", "--tool", "datapack_describe", "--calls", "5"]) == 3
    out = capsys.readouterr().out
    assert "run id meter-test-datapack-describe-" in out
    assert "datapack_describe: 1 of 5 call(s) answered" in out
    assert "stopped early: a call failed (TransportFailed, no code)" in out


def test_the_ledger_meters_both_poll_tools_whatever_the_settings(
    monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    from rta.memory import factory

    monkeypatch.setenv("RTA_MEKO_METER_DATAPACK_DESCRIBE", "false")
    monkeypatch.setenv("RTA_MEKO_METER_MEMORY_GET_ALL", "false")
    real = factory.open_gateway
    seen = []

    def spy(*args: object, **kwargs: object):
        seen.append(kwargs["metering"])
        return real(*args, **kwargs)

    monkeypatch.setattr(factory, "open_gateway", spy)
    assert main(["meter", "--tool", "memory_get_all", "--calls", "1"]) == 0
    assert [m.unmetered() for m in seen] == [frozenset()]
