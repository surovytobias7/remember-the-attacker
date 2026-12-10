"""Event store checks that need no database: settings, file checks, migrations, CLI errors."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import psycopg
import pytest

from rta.cli import main
from rta.config import DatabaseTarget, load_settings
from rta.store import StoreError, StoreNotConfigured, read_world
from rta.store.db import advisory_key, conninfo, describe, migrations
from rta.store.loader import LABEL_FIELDS
from tests.worlds import account, dumps_jsonl, event, synthetic, write_world

PASSWORD = "amp-test-password-not-real"


def small_world(tmp_path: Path, **kwargs) -> Path:
    accounts = [account("C0001"), account("C0002")]
    events = [
        event("ev-00001", 0, "C0001", "login", "login", {"result": "success"}),
        event("ev-00002", 5, "C0002", "transaction", "payee_add", {"payee_id": "py-1"}),
    ]
    return write_world(tmp_path / "world", accounts, events, **kwargs)


# ----- settings -------------------------------------------------------------------------------


def test_database_defaults_need_nothing_until_used() -> None:
    settings = load_settings()
    assert settings.database is DatabaseTarget.URL
    assert settings.database_schema == "rta"
    assert settings.missing_for_database() == ["RTA_DATABASE_URL"]
    assert settings.missing_for_mode() == []  # the store is optional for the rest of the app


def test_amp_target_reads_the_spike_entries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    secrets = tmp_path / "secrets.env"
    secrets.write_text(f"AMP_ADDRESS=db.example.test:5433\nAMP_PASSWORD={PASSWORD}\n", encoding="utf-8")
    monkeypatch.setenv("RTA_DATABASE", "AMP")
    settings = load_settings(secrets)
    assert settings.missing_for_database() == []
    params = conninfo(settings)
    assert params["host"] == "db.example.test"
    assert params["port"] == 5433
    assert params["user"] == "admin"
    assert params["sslmode"] == "require"
    assert params["password"] == PASSWORD
    assert PASSWORD not in repr(settings)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("AMP_SSLMODE", "disable"),
        ("AMP_SSLMODE", "prefer"),
        ("AMP_ADDRESS", "no-port.example.test"),
        ("AMP_ADDRESS", "host:99999"),
        ("RTA_DATABASE_SCHEMA", "rta; drop table x"),
        ("RTA_DATABASE_SCHEMA", "1rta"),
        ("RTA_DATABASE", "sqlite"),
    ],
)
def test_unsafe_database_settings_are_refused(
    name: str, value: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(name, value)
    assert main(["config"]) == 2
    out = capsys.readouterr().out
    assert name in out
    assert value not in out


def test_config_shows_the_database_without_values(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    url = f"postgresql://rta:{PASSWORD}@db.example.test:5432/rta"
    monkeypatch.setenv("RTA_DATABASE_URL", url)
    assert main(["config"]) == 0
    out = capsys.readouterr().out
    assert "RTA_DATABASE_URL       set" in out
    assert PASSWORD not in out
    assert "db.example.test" not in out


def test_store_commands_explain_a_missing_database(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["store", "status"]) == 2
    assert "needs: RTA_DATABASE_URL" in capsys.readouterr().out
    with pytest.raises(StoreNotConfigured):
        conninfo(load_settings())


def test_connection_failure_names_no_host_or_password(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Port 9 on the loopback address: nothing listens there, so the connection is refused fast.
    monkeypatch.setenv("RTA_DATABASE_URL", f"postgresql://rta:{PASSWORD}@127.0.0.1:9/rta?connect_timeout=3")
    assert main(["store", "status"]) == 2
    out = capsys.readouterr().out
    assert "could not connect" in out
    assert PASSWORD not in out
    assert "127.0.0.1" not in out


def test_describe_reports_categories_only() -> None:
    error = psycopg.OperationalError("connection to server at db.secret.example (10.0.0.1) failed")
    assert "secret" not in describe(error)
    assert "10.0.0.1" not in describe(error)


# ----- migrations -----------------------------------------------------------------------------


def test_migrations_are_numbered_without_gaps() -> None:
    bundled = migrations()
    assert [m.version for m in bundled] == list(range(1, len(bundled) + 1))
    assert bundled[0].name == "initial"


def test_no_table_has_a_place_for_ground_truth() -> None:
    code = "\n".join(line.split("--")[0] for m in migrations() for line in m.sql.lower().splitlines())
    for name in LABEL_FIELDS:
        assert not re.search(rf"\b{name}\b", code), name


def test_advisory_keys_are_stable_signed_64_bit() -> None:
    assert advisory_key("migrate") == advisory_key("migrate")
    assert advisory_key("migrate") != advisory_key("world:seed-0")
    assert -(2**63) <= advisory_key("migrate") < 2**63


# ----- reading world files --------------------------------------------------------------------


def test_reads_a_valid_world(tmp_path: Path) -> None:
    world = read_world(small_world(tmp_path, seed=7))
    assert world.seed == 7
    assert world.default_world_id == "seed-7"
    assert [e["event_id"] for e in world.events] == ["ev-00001", "ev-00002"]


def test_ground_truth_files_are_never_opened(tmp_path: Path) -> None:
    # Garbage in labels.jsonl and campaigns.json changes nothing: they are not read.
    directory = small_world(tmp_path, extra_files={"labels.jsonl": b"\xff not json", "campaigns.json": b"{"})
    assert len(read_world(directory).events) == 2


def test_a_label_in_a_payload_is_refused(tmp_path: Path) -> None:
    accounts = [account("C0001")]
    events = [event("ev-00001", 0, "C0001", "login", "login", {"result": "success", "is_attack": True})]
    with pytest.raises(StoreError, match="ground-truth"):
        read_world(write_world(tmp_path / "w", accounts, events))


def test_an_extra_envelope_field_is_refused(tmp_path: Path) -> None:
    accounts = [account("C0001")]
    events = [event("ev-00001", 0, "C0001", "login", "login", campaign_id="K1")]
    with pytest.raises(StoreError, match="unexpected fields"):
        read_world(write_world(tmp_path / "w", accounts, events))


def test_files_must_match_the_manifest(tmp_path: Path) -> None:
    directory = small_world(tmp_path)
    events = (directory / "events.jsonl").read_bytes()
    (directory / "events.jsonl").write_bytes(events.replace(b"payee_add", b"payee_del"))
    with pytest.raises(StoreError, match="SHA-256"):
        read_world(directory)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"channel": "fax"}, "unknown channel"),
        ({"ts": "2026-11-02 00:00:00"}, "ts must be"),
        ({"ts": "2026-02-30T00:00:00Z"}, "ts must be"),
        ({"account_id": "C9999"}, "not in accounts"),
        ({"asn": "64500"}, "asn must be"),
        ({"asn": True}, "asn must be"),
        ({"ip": 12}, "ip must be"),
        ({"payload": []}, "payload must be"),
    ],
)
def test_bad_events_are_refused(tmp_path: Path, change: dict, message: str) -> None:
    row = event("ev-00001", 0, "C0001", "login", "login")
    row.update(change)
    with pytest.raises(StoreError, match=message):
        read_world(write_world(tmp_path / "w", [account("C0001")], [row]))


def test_repeated_ids_are_refused(tmp_path: Path) -> None:
    with pytest.raises(StoreError, match="repeats an account_id"):
        read_world(write_world(tmp_path / "a", [account("C0001"), account("C0001")], []))
    twice = [event("ev-00001", 0, "C0001", "login", "login")] * 2
    with pytest.raises(StoreError, match="repeats an event_id"):
        read_world(write_world(tmp_path / "e", [account("C0001")], twice))


def test_a_directory_without_manifest_is_explained(tmp_path: Path) -> None:
    (tmp_path / "events.jsonl").write_bytes(dumps_jsonl([]))
    with pytest.raises(StoreError, match=r"manifest\.json is missing"):
        read_world(tmp_path)


def test_manifest_must_name_both_digests(tmp_path: Path) -> None:
    directory = small_world(tmp_path)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    del manifest["sha256"]["events.jsonl"]
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(StoreError, match=r"manifest\.json lacks"):
        read_world(directory)


def test_load_checks_files_before_connecting(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # No database is configured: a broken world is reported as such, not as a settings problem.
    assert main(["store", "load", str(tmp_path)]) == 2
    assert "manifest.json is missing" in capsys.readouterr().out


def test_synthetic_worlds_pass_the_checks(tmp_path: Path) -> None:
    accounts, events = synthetic(2000)
    world = read_world(write_world(tmp_path / "w", accounts, events))
    assert len(world.events) == 2000
    stamps = [e["ts"] for e in events]
    assert len(set(stamps)) < len(stamps)  # shared seconds, as the window tests need


def test_undecodable_data_is_reported(tmp_path: Path) -> None:
    directory = write_world(tmp_path / "w", [account("C0001")], [])
    (directory / "accounts.jsonl").write_bytes(b"\xff\xfe{}\n")
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    manifest["sha256"]["accounts.jsonl"] = hashlib.sha256(b"\xff\xfe{}\n").hexdigest()
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(StoreError, match="not UTF-8"):
        read_world(directory)


def test_line_separators_inside_strings_are_kept(tmp_path: Path) -> None:
    accounts = [account("C0001")]
    note = "line\u2028separator\x0cand form feed"
    events = [event("ev-00001", 0, "C0001", "support", "support_contact", {"transcript": [note]})]
    directory = write_world(tmp_path / "w", accounts, events)
    data = (json.dumps(events[0], ensure_ascii=False) + "\n").encode()
    (directory / "events.jsonl").write_bytes(data)  # raw U+2028 instead of the escaped form
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    manifest["sha256"]["events.jsonl"] = hashlib.sha256(data).hexdigest()
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert read_world(directory).events[0]["payload"]["transcript"] == [note]
