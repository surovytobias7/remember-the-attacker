"""The sample files of ``rta shadow``: development world 102 as a bank would export it.

World 102 is the first development world that no page of this project tells a story about; it was chosen
before its result was looked at. The files stop where the world's third wave begins, which is held out on
development worlds. ``uv run python -m rta.shadow.sample`` writes them again, byte for byte, and beside them
``report.md``, the report of ``rta shadow --sample``.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from rta.detect import second
from rta.detect.pipeline import DEFAULT_CUTOFF
from rta.shadow.bank import (
    CONFIRMED_COLUMNS,
    CUSTOMER_COLUMNS,
    EVENT_COLUMNS,
    EVENTS,
    FRAUD_COLUMNS,
    METHODS,
    load,
)
from rta.shadow.compare import run
from rta.shadow.render import markdown
from rta.shadow.report import report
from rta.shadow.tables import Column

SEED = 102
FOLDER = Path(__file__).parent / "sample"
NAMES = {channel: {theirs: ours for ours, theirs in names.items()} for channel, names in EVENTS.items()}


def sample_files() -> dict[str, str]:
    """The four files, by name."""
    return export(second.read(second.NORMAL, SEED))


def sample_report() -> str:
    """The report of the files as they are in the folder."""
    names = ("confirmed", "customers", "fraud")
    bank = load(FOLDER / "events.csv", **{name: FOLDER / f"{name}.csv" for name in names})
    return markdown(report(run(bank, cutoff=DEFAULT_CUTOFF), events="events.csv", simulated=True))


def export(world: second.World) -> dict[str, str]:
    """A world up to its third wave as the four files of a shadow run."""
    short = _Short()
    times = {e["event_id"]: e["ts"] for e in world.events}
    campaigns = sorted(world.truth.campaigns, key=lambda c: c["start_ts"])
    return {
        "events.csv": _csv(EVENT_COLUMNS, (_event(e, short) for e in world.events)),
        "confirmed.csv": _csv(CONFIRMED_COLUMNS, (
            {"customer": c["victim_account_id"], "confirmed_at": c["confirmed_at"],
             "attack_from": c["start_ts"], "attack_to": c["end_ts"]}
            for c in campaigns if c["wave"] == 1 and c["analyst_confirmed"]
        )),
        "customers.csv": _csv(CUSTOMER_COLUMNS, (
            {"customer": a["account_id"], "country": a["home_country"],
             "phone": short("n", a["registered_phone_hash"]),
             "devices": "|".join(short("d", fp) for fp in a["known_devices"])}
            for a in world.accounts
        )),
        "fraud.csv": _csv(FRAUD_COLUMNS, (
            {"customer": c["victim_account_id"], "attack_from": c["start_ts"],
             "harm_at": times[c["completion"]["event_id"]]}
            for c in campaigns
        )),
    }  # fmt: skip


class _Short:
    """Short names for the world's long identifiers, numbered as they appear, to keep the files small."""

    def __init__(self) -> None:
        self._numbers: dict[str, dict[str, int]] = {}

    def __call__(self, kind: str, value: str | None) -> str:
        if value is None:
            return ""
        numbers = self._numbers.setdefault(kind, {})
        return f"{kind}{numbers.setdefault(value, len(numbers) + 1)}"


def _event(event: Mapping[str, Any], short: _Short) -> dict[str, str]:
    channel, payload = event["channel"], event["payload"]
    row = {"time": event["ts"], "customer": event["account_id"], "channel": channel}
    row["device"] = short("d", event["device_fp"])
    row["session"] = short("s", event["session_id"])
    network = event["asn_type"]
    if channel in ("login", "device"):
        row["country"] = event["geo_country"] or ""
    if network is not None:
        row["network"] = network if network in ("hosting", "vpn") else "other"
    if network == "hosting":
        row["ip"] = event["ip"]
    if channel == "login":
        kind = payload["result"]
        if kind == "success":
            row["login_method"] = payload["auth_method"] if payload["auth_method"] in METHODS else "strong"
            row["push_prompts"] = str(payload["mfa_prompts_count"] or "")
    elif channel == "device":
        kind = payload["action"]
        if kind == "phone_change":
            row["phone"] = short("n", payload["new_value_hash"])
    elif channel == "transaction":
        kind = "sepa_transfer" if payload["type"] == "instant_transfer" else payload["type"]
        row["payee"] = short("p", payload["payee_id"])
        if kind == "sepa_transfer":
            row["amount_eur"] = f"{payload['amount_eur']:.2f}"
    else:
        kind = payload["intent"] if payload["intent"] in NAMES["support"] else "general"
        row["phone"] = short("n", payload["caller_number_hash"])
    row["event"] = NAMES[channel][kind]
    return row


def _csv(columns: Sequence[Column], rows: Iterable[Mapping[str, str]]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, [c.name for c in columns], restval="", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def main() -> None:
    FOLDER.mkdir(exist_ok=True)
    for name, text in sample_files().items():
        (FOLDER / name).write_text(text, encoding="utf-8", newline="\n")
    (FOLDER / "report.md").write_text(sample_report(), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
