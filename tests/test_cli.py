from __future__ import annotations

import argparse
import os
import shutil
import types
from pathlib import Path

import pytest

import rta.commands
from rta import __version__
from rta.cli import main
from rta.commands import command_modules, register_all
from rta.memory import QuotaLedger

FAKE_KEY = "mko_tkn_test-not-a-real-key"
REPO_ROOT = Path(__file__).resolve().parents[1]


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_every_command_module_registers_a_command_named_after_it() -> None:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers()
    register_all(commands)
    names = [module.__name__.rsplit(".", 1)[1] for module in command_modules()]
    assert {"config", "store", "usage"} <= set(names)
    assert list(commands.choices) == names  # one each, in name order


def test_a_command_module_without_register_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    helper = types.ModuleType("rta.commands.helper")
    monkeypatch.setattr(rta.commands, "command_modules", lambda: [helper])
    with pytest.raises(RuntimeError, match=r"rta\.commands\.helper has no register\(\)"):
        main(["config"])


def test_config_in_fake_mode_succeeds_without_secrets(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["config"]) == 0
    out = capsys.readouterr().out
    assert "fake" in out
    assert "MEKO_API_KEY           missing" in out


def test_config_never_prints_the_key(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MEKO_API_KEY", FAKE_KEY)
    monkeypatch.setenv("RTA_MEKO_MODE", "live")
    assert main(["config"]) == 2  # datapacks are still missing
    out = capsys.readouterr().out
    assert FAKE_KEY not in out
    assert "MEKO_API_KEY           set" in out
    assert "needs: RTA_DATAPACK_SIGNALS, RTA_DATAPACK_PATTERNS" in out


def test_invalid_value_is_reported_by_name_only(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    secret_looking = "not-a-uuid-but-maybe-secret"
    monkeypatch.setenv("RTA_DATAPACK_SIGNALS", secret_looking)
    assert main(["config"]) == 2
    out = capsys.readouterr().out
    assert "RTA_DATAPACK_SIGNALS" in out
    assert secret_looking not in out


def test_unknown_mode_is_rejected(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RTA_MEKO_MODE", "turbo")
    assert main(["config"]) == 2
    assert "RTA_MEKO_MODE" in capsys.readouterr().out


def test_copied_env_example_works_in_fake_mode(capsys: pytest.CaptureFixture[str]) -> None:
    # A judge's first step: copy .env.example to .env and run the CLI.
    shutil.copy(REPO_ROOT / ".env.example", Path(".env"))
    assert main(["config"]) == 0
    assert "./.env                 found" in capsys.readouterr().out


def test_custom_mcp_url_shows_host_only(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RTA_MEKO_MCP_URL", "https://proxy.example/mcp?token=hunter2")
    assert main(["config"]) == 0
    out = capsys.readouterr().out
    assert "https://proxy.example (custom)" in out
    assert "hunter2" not in out


def test_unreadable_settings_file_is_reported_without_traceback(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad = tmp_path / "bad.env"
    bad.write_bytes(b"MEKO_API_KEY=\xff\xfe\xfa\n")
    monkeypatch.setenv("RTA_ENV_FILE", str(bad))
    assert main(["config"]) == 2
    assert "Could not read a settings file" in capsys.readouterr().out


def test_malformed_mcp_url_is_reported_by_name_only(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RTA_MEKO_MCP_URL", "https://[x/mcp?token=hunter2")
    assert main(["config"]) == 2
    out = capsys.readouterr().out
    assert "Invalid settings: RTA_MEKO_MCP_URL" in out
    assert "hunter2" not in out


def test_whitespace_key_is_reported_missing_consistently(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MEKO_API_KEY", "   ")
    monkeypatch.setenv("RTA_MEKO_MODE", "live")
    assert main(["config"]) == 2
    out = capsys.readouterr().out
    assert "MEKO_API_KEY           missing" in out
    assert "needs: MEKO_API_KEY," in out


def test_ipv6_mcp_host_keeps_its_brackets(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RTA_MEKO_MCP_URL", "http://[::1]:8080/mcp")
    assert main(["config"]) == 0
    assert "http://[::1] (custom)" in capsys.readouterr().out


def test_usage_reports_an_unreadable_ledger(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    ledger = tmp_path / "ledger" / "meko-ledger.jsonl"  # RTA_LEDGER_FILE in conftest
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text("not json\n", encoding="utf-8")
    assert main(["usage"]) == 2
    assert "cannot read" in capsys.readouterr().out


def test_usage_reports_the_ledger(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    assert main(["usage"]) == 0
    assert "(no calls yet)" in capsys.readouterr().out
    ledger = QuotaLedger(Path(os.environ["RTA_LEDGER_FILE"]))
    ledger.reserve("memory_search")
    ledger.reserve("conversation_add_message")
    assert main(["usage"]) == 0
    out = capsys.readouterr().out
    assert "memory_search          1       0    2500" in out
    assert "turns                  1       0    9000" in out
    ledger.reserve_pool("study", ledger.clock().strftime("%Y-%m"), {"memory_search": 100})
    assert main(["usage"]) == 0
    assert "memory_search          1     100    2500" in capsys.readouterr().out
