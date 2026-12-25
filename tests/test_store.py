"""Event store checks that need no database: settings, file checks, migrations, CLI errors."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import re
import sys
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

from rta.cli import main
from rta.config import DatabaseTarget, amp_host_port, load_settings
from rta.store import StoreError, StoreNotConfigured, read_world
from rta.store.db import advisory_key, connect, conninfo, describe, migrations
from rta.store.loader import ENVELOPE, LABEL_FIELDS, MAX_ASN, _asn_ok, _snapshot
from tests.dbguard import explicit_settings, is_local_url, local_conninfo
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
        ("AMP_ADDRESS", "amp.example.test,:5432"),  # a host list with an empty (socket) host
        ("AMP_ADDRESS", "/var/run/postgresql:5432"),  # a socket directory
        ("AMP_ADDRESS", ":5432"),
        ("AMP_ADDRESS", "db.example.test:\u00b2"),  # a superscript two: isdigit(), but not for int()
        ("AMP_ADDRESS", "db.example.test:\uff15\uff14\uff13\uff12"),  # full-width 5432
        ("RTA_DATABASE_SCHEMA", "rta; drop table x"),
        ("RTA_DATABASE_SCHEMA", "1rta"),
        ("RTA_DATABASE", "sqlite"),
    ],
)
def test_unsafe_database_settings_are_refused(
    name: str, value: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    if name.startswith("AMP_"):
        monkeypatch.setenv("RTA_DATABASE", "amp")  # AMP entries are checked when AMP is used
    monkeypatch.setenv(name, value)
    assert main(["config"]) == 2
    out = capsys.readouterr().out
    assert name in out
    assert value not in out


def test_amp_ports_are_ascii_digits() -> None:
    assert amp_host_port("db.example.test:5432") == ("db.example.test", 5432)
    assert amp_host_port("db.example.test:\u00b2") is None
    assert amp_host_port("db.example.test:\uff15\uff14\uff13\uff12") is None


def test_old_amp_entries_do_not_block_other_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The AMP spike accepts any sslmode; such an entry must not stop commands that do not use AMP.
    secrets = tmp_path / "spike.env"
    secrets.write_text("AMP_ADDRESS=db.example.test:5433\nAMP_SSLMODE=prefer\n", encoding="utf-8")
    monkeypatch.setenv("RTA_ENV_FILE", str(secrets))
    assert main(["config"]) == 0
    monkeypatch.setenv("RTA_DATABASE", "amp")
    assert main(["config"]) == 2
    assert "AMP_SSLMODE" in capsys.readouterr().out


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
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    # No real connection: the driver is stubbed to fail with a message naming a host, an address
    # and the password, as libpq's messages do.
    # The stub also logs through psycopg's logger, as the driver does at debug and warning level.
    driver = logging.getLogger("psycopg")

    def refuse(*args: object, **kwargs: object) -> None:
        detail = f'connection to server at "db.example.test" (192.0.2.7), port 5432 failed: {PASSWORD}'
        driver.debug("connection attempt: %s", detail)
        driver.warning("error ignored in cleanup: %s", detail)
        raise psycopg.OperationalError(detail)

    level = driver.level
    driver.setLevel(logging.NOTSET)  # as before any store command ran: the store must quiet it
    try:
        monkeypatch.setattr(psycopg, "connect", refuse)
        monkeypatch.setenv("RTA_DATABASE_URL", f"postgresql://rta:{PASSWORD}@db.example.test:5432/rta")
        caplog.set_level(logging.DEBUG)
        assert main(["store", "status"]) == 2
    finally:
        driver.setLevel(level)
    out, err = capsys.readouterr()
    assert "could not connect" in out
    for secret in (PASSWORD, "db.example.test", "192.0.2.7"):
        assert secret not in out
        assert secret not in err
        assert secret not in caplog.text
        assert not [r for r in caplog.records if secret in r.getMessage()]


def test_every_connection_sends_keepalives(monkeypatch: pytest.MonkeyPatch) -> None:
    # A live run can go many minutes between two statements (docs/live-showcase-runbook.md).
    given: dict[str, object] = {}

    def refuse(*args: object, **kwargs: object) -> None:
        given.update(kwargs)
        raise psycopg.OperationalError("stop here")

    monkeypatch.setattr(psycopg, "connect", refuse)
    monkeypatch.setenv("RTA_DATABASE_URL", "postgresql://rta@db.example.test/rta")
    with pytest.raises(StoreError, match="could not connect"):
        connect(load_settings())
    names = {"keepalives", "keepalives_idle", "keepalives_interval", "keepalives_count", "tcp_user_timeout"}
    assert names <= set(given)
    assert given["keepalives"] == 1
    assert given["keepalives_idle"] == 60
    known = {option.keyword.decode() for option in psycopg.pq.Conninfo.get_defaults()}
    assert names <= known  # libpq has every one of them
    # What the URL says is not overridden.
    given.clear()
    monkeypatch.setenv("RTA_DATABASE_URL", "postgresql://rta@db.example.test/rta?keepalives_idle=20")
    with pytest.raises(StoreError, match="could not connect"):
        connect(load_settings())
    assert names - set(given) == {"keepalives_idle"}


def test_amp_refuses_inherited_routing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTA_DATABASE", "amp")
    monkeypatch.setenv("AMP_ADDRESS", "amp.example.test:5433")
    monkeypatch.setenv("AMP_PASSWORD", PASSWORD)
    assert conninfo(load_settings())["host"] == "amp.example.test"
    for name in ("PGHOSTADDR", "PGSERVICE"):
        with monkeypatch.context() as patch:
            patch.setenv(name, "192.0.2.10" if name == "PGHOSTADDR" else "prod")
            with pytest.raises(StoreNotConfigured, match=name):
                conninfo(load_settings())


def test_a_directory_argument_is_never_echoed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pasted = f"postgresql://rta:{PASSWORD}@db.example.test/rta"
    for command in (["store", "load", pasted], ["store", "bench", "--load", pasted]):
        assert main(command) == 2
        out = capsys.readouterr().out
        assert "World directory" in out
        assert PASSWORD not in out
        assert "db.example.test" not in out


def test_world_ids_are_checked_and_never_echoed(capsys: pytest.CaptureFixture[str]) -> None:
    pasted = f"postgresql://rta:{PASSWORD}@db.example.test/rta"
    for command in (
        ["store", "bench", pasted],
        ["store", "drop", pasted],
        ["store", "drop", "seed-0\n"],  # the pattern must match the whole id, not a prefix
    ):
        assert main(command) == 2
        out = capsys.readouterr().out
        assert "world id" in out
        assert PASSWORD not in out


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
    # confirmed_at records when a run confirmed a pattern, or an identifier it shares; that is agent output.
    for name in LABEL_FIELDS - {"confirmed_at"}:
        assert not re.search(rf"\b{name}\b", code), name
    counts = {
        m.name: sum("confirmed_at" in line.split("--")[0] for line in m.sql.splitlines())
        for m in migrations()
    }
    assert counts == {"initial": 2, "shared_identifiers": 2}  # lines: the columns, their CHECKs, a key


def test_advisory_keys_are_stable_signed_64_bit() -> None:
    assert advisory_key("migrate") == advisory_key("migrate")
    assert advisory_key("migrate") != advisory_key("world:seed-0")
    assert -(2**63) <= advisory_key("migrate") < 2**63


# ----- reading world files --------------------------------------------------------------------


def test_reads_a_valid_world(tmp_path: Path) -> None:
    world = read_world(small_world(tmp_path, seed=107))
    assert world.seed == 107
    assert world.default_world_id == "seed-107"
    assert [e["event_id"] for e in world.events] == ["ev-00001", "ev-00002"]


def test_ground_truth_files_are_never_opened(tmp_path: Path) -> None:
    # Garbage in labels.jsonl and campaigns.json changes nothing: they are not read.
    directory = small_world(tmp_path, extra_files={"labels.jsonl": b"\xff not json", "campaigns.json": b"{"})
    assert len(read_world(directory).events) == 2


@pytest.mark.parametrize(
    ("channel", "payload"),
    [
        ("login", {"is_attack": True}),
        ("support", {"analyst_confirmed": True}),
        ("support", {"metadata": {"is_attack": True}}),  # nested
        ("transaction", {"note": "campaign W1-01"}),
    ],
)
def test_payload_fields_outside_the_published_shape_are_refused(
    tmp_path: Path, channel: str, payload: dict
) -> None:
    events = [event("ev-00001", 0, "C0001", channel, "x", payload)]
    with pytest.raises(StoreError, match="refusing to load") as error:
        read_world(write_world(tmp_path / "w", [account("C0001")], events))
    assert "is_attack" not in str(error.value)  # unexpected names are counted, not echoed


@pytest.mark.parametrize(
    ("channel", "field", "value"),
    [
        ("transaction", "amount_eur", "unknown"),
        ("transaction", "amount_eur", True),
        ("login", "mfa_prompts_count", 1.5),
        ("support", "transcript", [{"is_attack": True}]),
        ("device", "action", None),
        ("transaction", "amount_eur", 10**400),  # too large for a double
        ("login", "mfa_prompts_count", 2**60),
        ("transaction", "amount_eur", 1e300),  # finite, but beyond the exact range of a double
    ],
)
def test_payload_types_are_checked(tmp_path: Path, channel: str, field: str, value: object) -> None:
    events = [event("ev-00001", 0, "C0001", channel, "x", {field: value})]
    with pytest.raises(StoreError, match=f"payload field {field} must be"):
        read_world(write_world(tmp_path / "w", [account("C0001")], events))


def test_numbers_are_checked_before_rounding(tmp_path: Path) -> None:
    # 2**53 + 1 as a decimal token: it rounds to 2**53, inside the range, if checked after parsing.
    directory = write_world(
        tmp_path / "w", [account("C0001")], [event("ev-00001", 0, "C0001", "transaction", "x")]
    )
    events = directory / "events.jsonl"
    row = json.loads(events.read_text(encoding="utf-8"))
    row["payload"]["amount_eur"] = 1.5
    text = json.dumps(row, separators=(",", ":")).replace("1.5", "9007199254740993.0") + "\n"
    events.write_text(text, encoding="utf-8", newline="\n")
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    manifest["sha256"]["events.jsonl"] = hashlib.sha256(text.encode()).hexdigest()
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(StoreError, match="payload field amount_eur must be"):
        read_world(directory)


def _replace_events(directory: Path, text: str) -> None:
    """Write ``text`` as events.jsonl and update the manifest digest to match."""
    data = text.encode("utf-8")
    (directory / "events.jsonl").write_bytes(data)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    manifest["sha256"]["events.jsonl"] = hashlib.sha256(data).hexdigest()
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


# A huge exponent, 2**53 plus a fraction too small for 28 significant digits, and an exponent
# beyond what Decimal can hold. None may pass, and none may escape as a decimal exception.
EXTREME_NUMBERS = [
    "1e1000000",
    "-1e1000000",
    "9007199254740992.00000000000000000000001",
    "1e999999999999999999999",
]


@pytest.mark.parametrize("token", EXTREME_NUMBERS)
def test_extreme_numbers_in_a_file_are_refused(
    tmp_path: Path, token: str, capsys: pytest.CaptureFixture[str]
) -> None:
    events = [event("ev-00001", 0, "C0001", "transaction", "x", {"amount_eur": 1.5})]
    directory = write_world(tmp_path / "w", [account("C0001")], events)
    text = (directory / "events.jsonl").read_text(encoding="utf-8")
    _replace_events(directory, text.replace('"amount_eur":1.5', f'"amount_eur":{token}'))
    with pytest.raises(StoreError, match="payload field amount_eur must be"):
        read_world(directory)
    assert main(["store", "load", str(directory)]) == 2  # reported, not a traceback
    assert "must be num" in capsys.readouterr().out


@pytest.mark.parametrize("token", EXTREME_NUMBERS)
def test_extreme_numbers_in_hand_built_rows_are_refused(tmp_path: Path, token: str) -> None:
    events = [event("ev-00001", 0, "C0001", "transaction", "x", {"amount_eur": 1.5})]
    world = read_world(write_world(tmp_path / "w", [account("C0001")], events))
    row = world.event_rows[0]
    assert '"amount_eur":1.5' in row[-1]
    forged = dataclasses.replace(world, event_rows=((*row[:-1], row[-1].replace("1.5", token)),))
    with pytest.raises(StoreError, match=r"payload field amount_eur must be num\?; refusing to load"):
        _snapshot(forged)


@pytest.mark.parametrize(
    ("asn", "message"),
    [
        # A boolean is not an envelope scalar, so the envelope check refuses it before the asn check.
        (True, "non-scalar envelope value"),
        (-1, f"asn must be an integer from 0 to {MAX_ASN}"),
        (2**31, f"asn must be an integer from 0 to {MAX_ASN}"),
        (4_200_000_000, f"asn must be an integer from 0 to {MAX_ASN}"),
    ],
)
def test_asns_the_column_cannot_hold_are_refused_in_hand_built_rows(
    tmp_path: Path, asn: object, message: str
) -> None:
    events = [event("ev-00001", 0, "C0001", "login", "login")]
    world = read_world(write_world(tmp_path / "w", [account("C0001")], events))
    row = list(world.event_rows[0])
    row[ENVELOPE.index("asn")] = asn
    with pytest.raises(StoreError, match=f"{message}.*refusing to load"):
        _snapshot(dataclasses.replace(world, event_rows=(tuple(row),)))
    assert not _asn_ok(asn)  # the asn check refuses it too, should the envelope check change


def test_the_asn_check_accepts_exactly_the_integer_column() -> None:
    assert _asn_ok(0)
    assert _asn_ok(MAX_ASN)
    assert MAX_ASN == 2**31 - 1


SURROGATE, NUL = "\ud800", "a\x00b"  # neither can be stored as PostgreSQL text


@pytest.mark.parametrize(
    ("part", "field", "value"),
    [
        ("account", "home_city", NUL),
        ("account", "email_hash", SURROGATE),
        ("account", "known_devices", ["fp-1", SURROGATE]),
        ("account", "payees", [NUL]),
        ("envelope", "ua_family", SURROGATE),
        ("envelope", "session_id", NUL),
        ("payload", "agent_id", NUL),
        ("payload", "transcript", ["Customer: hello", SURROGATE]),
        ("payload", "caller_number_hash", SURROGATE),
    ],
)
def test_unstorable_text_in_a_file_is_refused(
    tmp_path: Path, part: str, field: str, value: object, capsys: pytest.CaptureFixture[str]
) -> None:
    owner = account("C0001")
    row = event("ev-00001", 0, "C0001", "support", "support_contact")
    {"account": owner, "envelope": row, "payload": row["payload"]}[part][field] = value
    directory = write_world(tmp_path / "w", [owner], [row])  # JSON escapes: \ud800 and \u0000
    with pytest.raises(StoreError, match=f"{field} holds text that cannot be stored") as error:
        read_world(directory)
    assert "refusing to load" in str(error.value)
    assert main(["store", "load", str(directory)]) == 2  # reported, not a traceback
    out = capsys.readouterr().out
    assert "cannot be stored" in out
    assert "\x00" not in out
    assert SURROGATE not in out
    assert "ud800" not in out


def test_unstorable_generator_version_is_refused(tmp_path: Path) -> None:
    directory = small_world(tmp_path)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    manifest["generator_version"] = SURROGATE
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(StoreError, match="generator_version holds text that cannot be stored"):
        read_world(directory)


def _forge(world, part: str, value: str):
    """A hand-built copy of ``world`` with ``value`` in one place the file checks never saw."""
    if part == "account":
        account_id, _, *rest = world.account_rows[0]  # home_country
        return dataclasses.replace(world, account_rows=((account_id, value, *rest),))
    if part == "device":
        return dataclasses.replace(world, device_rows=((world.device_rows[0][0], value),))
    if part == "payee":
        return dataclasses.replace(world, payee_rows=((world.account_rows[0][0], value),))
    row = world.event_rows[0]
    if part == "envelope":
        at = ENVELOPE.index("ua_family")
        return dataclasses.replace(world, event_rows=((*row[:at], value, *row[at + 1 :]),))
    payload = json.loads(row[-1])
    payload["transcript"] = ["Customer: hello", value]
    return dataclasses.replace(world, event_rows=((*row[:-1], json.dumps(payload)),))


@pytest.mark.parametrize("part", ["account", "device", "payee", "envelope", "transcript"])
@pytest.mark.parametrize("value", [SURROGATE, NUL])
def test_unstorable_text_in_hand_built_rows_is_refused(tmp_path: Path, part: str, value: str) -> None:
    owner = account("C0001")
    row = event("ev-00001", 0, "C0001", "support", "support_contact")
    world = read_world(write_world(tmp_path / "w", [owner], [row]))
    with pytest.raises(StoreError, match="cannot be stored") as error:
        _snapshot(_forge(world, part, value))
    message = str(error.value)
    assert "refusing to load" in message
    assert "\x00" not in message
    assert value not in message


def test_an_unreadable_file_is_reported_without_its_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = write_world(tmp_path / f"secret-{PASSWORD}", [account("C0001")], [])

    real = Path.is_file

    def denied(self: Path) -> bool:  # as for a link into a directory this user cannot read
        if self.name == "events.jsonl":
            raise PermissionError(13, "Permission denied", str(self))
        return real(self)

    monkeypatch.setattr(Path, "is_file", denied)
    assert main(["store", "load", str(directory)]) == 2
    out, err = capsys.readouterr()
    assert "cannot be read" in out
    assert PASSWORD not in out + err


def test_input_values_are_not_echoed(tmp_path: Path) -> None:
    secret = "postgresql://u:hunter2@db.example.test"
    extra = event("ev-00001", 0, "C0001", "login", "login")
    extra[secret] = 1
    stranger = event("ev-00001", 0, secret, "login", "login")
    for number, row in enumerate((extra, stranger)):
        with pytest.raises(StoreError) as error:
            read_world(write_world(tmp_path / f"w{number}", [account("C0001")], [row]))
        assert "hunter2" not in str(error.value)


def test_an_extra_envelope_field_is_refused(tmp_path: Path) -> None:
    accounts = [account("C0001")]
    events = [event("ev-00001", 0, "C0001", "login", "login", campaign_id="K1")]
    with pytest.raises(StoreError, match=r"unexpected field\(s\)"):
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
        ({"channel": ["login"]}, "unknown channel"),
        ({"ts": "2026-11-02 00:00:00"}, "ts must be"),
        ({"ts": "2026-02-30T00:00:00Z"}, "ts must be"),
        ({"account_id": "C9999"}, "not in accounts"),
        ({"asn": "64500"}, "asn must be"),
        ({"asn": True}, "asn must be"),
        ({"asn": 4_200_000_000}, "asn must be"),  # beyond the integer column
        ({"asn": -1}, "asn must be"),
        ({"ts": "\u0662\u0660\u0662\u0666-11-02T00:08:03Z"}, "ts must be"),  # Arabic-Indic digits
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


@pytest.mark.parametrize("digits", [400, 5000])  # 5000 digits passes Python's int parsing limit
def test_a_huge_number_is_reported_without_a_traceback(
    tmp_path: Path, digits: int, capsys: pytest.CaptureFixture[str]
) -> None:
    events = [event("ev-00001", 0, "C0001", "transaction", "x", {"amount_eur": 0})]
    directory = write_world(tmp_path / "w", [account("C0001")], events)
    text = (directory / "events.jsonl").read_text(encoding="utf-8")
    data = text.replace('"amount_eur":0', '"amount_eur":' + "9" * digits).encode()
    (directory / "events.jsonl").write_bytes(data)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    manifest["sha256"]["events.jsonl"] = hashlib.sha256(data).hexdigest()
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert main(["store", "load", str(directory)]) == 2
    out = capsys.readouterr().out
    assert "must be num" in out or "is not JSON" in out
    assert "9" * 50 not in out


def test_deeply_nested_json_is_reported_without_a_traceback(tmp_path: Path) -> None:
    directory = small_world(tmp_path)
    data = ("[" * 100_000 + "]" * 100_000 + "\n").encode()
    (directory / "events.jsonl").write_bytes(data)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    manifest["sha256"]["events.jsonl"] = hashlib.sha256(data).hexdigest()
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(StoreError, match="is not JSON"):
        read_world(directory)


@pytest.mark.parametrize("seed", [-1, 2**63])
def test_seeds_outside_the_stored_range_are_refused(tmp_path: Path, seed: int) -> None:
    with pytest.raises(StoreError, match="seed outside"):
        read_world(small_world(tmp_path, seed=seed))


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


# ----- test database safety -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "env", "local"),
    [
        ("postgresql://rta@localhost:5432/rta", {}, False),  # a name: the resolver decides
        ("postgresql://rta@127.0.0.1/rta", {}, True),
        ("postgresql://rta@[::1]/rta", {}, True),
        ("postgresql:///rta?host=/tmp/pg", {}, True),
        ("postgresql:///rta", {}, sys.platform != "win32"),  # default: a socket, or localhost on Windows
        ("postgresql://rta@db.example.test/rta", {}, False),
        ("postgresql://rta@localhost,db.example.test/rta", {}, False),
        ("postgresql://rta@localhost/rta?hostaddr=192.0.2.10", {}, False),
        ("postgresql://rta@localhost/rta?hostaddr=127.0.0.1", {}, True),  # pinned to loopback
        ("postgresql://rta@localhost/rta", {"PGHOSTADDR": "192.0.2.10"}, False),
        ("postgresql:///rta", {"PGHOST": "db.example.test"}, False),
        # An explicit empty value is not filled from the environment, as in libpq.
        ("host=db.example.test hostaddr=''", {"PGHOSTADDR": "127.0.0.1"}, False),
        ("postgresql://rta@db.example.test/rta?hostaddr=", {"PGHOSTADDR": "127.0.0.1"}, False),
        ("postgresql:///rta?host=", {"PGHOST": "db.example.test"}, sys.platform != "win32"),
        ("postgresql://rta@localhost/rta?service=prod", {}, False),
        ("postgresql://rta@localhost/rta", {"PGSERVICE": "prod"}, False),
        ("not a url at all ===", {}, False),
    ],
)
def test_database_tests_run_only_on_this_machine(url: str, env: dict[str, str], local: bool) -> None:
    assert is_local_url(url, env) is local


def test_the_checked_route_is_pinned() -> None:
    pinned = local_conninfo("postgresql://rta@127.0.0.1:5432/rta", {})
    assert pinned is not None
    params = conninfo_to_dict(pinned)
    assert (params["host"], params["hostaddr"]) == ("127.0.0.1", "")  # PGHOSTADDR cannot fill it in
    by_address = conninfo_to_dict(
        local_conninfo("postgresql://rta@localhost/rta?hostaddr=127.0.0.1", {}) or ""
    )
    assert (by_address["host"], by_address["hostaddr"]) == ("127.0.0.1", "127.0.0.1")


def test_database_test_settings_ignore_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTA_MEKO_MODE", "not-a-mode")
    monkeypatch.setenv("RTA_DATABASE", "amp")
    monkeypatch.setenv("RTA_DATABASE_SCHEMA", "from_environment")
    settings = explicit_settings(
        {
            "RTA_DATABASE": "url",
            "RTA_DATABASE_URL": "postgresql://localhost/x",
            "RTA_DATABASE_SCHEMA": "named",
        }
    )
    assert settings.database is DatabaseTarget.URL
    assert settings.database_schema == "named"
