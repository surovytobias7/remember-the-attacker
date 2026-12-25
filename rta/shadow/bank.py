"""A bank's CSV files as the detector's accounts, events and confirmed attacks, without looking ahead.

What the detector needs and a file does not have is filled with a value that raises no signal, never with a
guess that could raise one, and :attr:`Bank.blind` says what cannot be seen because of it. The one
assumption is about customers without a known device or home country in ``customers.csv``: the first device
and the first country of theirs in the events count as their own (:attr:`Bank.assumed`).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any

from rta.detect.feed import FeedItem
from rta.shadow.tables import (
    Column,
    FileProblem,
    Row,
    RowProblem,
    Skipped,
    Table,
    euros,
    moment,
    one_of,
    read,
    whole,
)

# channel -> what the file calls an event -> what the detector calls it
EVENTS: dict[str, dict[str, str]] = {
    "login": {"success": "success", "wrong_password": "fail_password", "denied_prompt": "fail_mfa"},
    "device": {
        "new_device": "new_device_seen", "session_seen": "session_seen", "password_reset": "password_reset",
        "password_change": "password_change", "second_factor_added": "mfa_enroll",
        "second_factor_removed": "mfa_remove", "phone_change": "phone_change",
        "email_change": "email_change",
    },
    "transaction": {
        "payee_added": "payee_add", "transfer": "sepa_transfer", "limit_change": "limit_change",
        "card_payment": "card_purchase",
    },
    "support": {
        "asks_second_factor_reset": "mfa_reset", "asks_phone_change": "phone_change",
        "asks_email_change": "email_change", "other": "general",
    },
}  # fmt: skip
NETWORKS = {"hosting": "hosting", "vpn": "vpn", "other": "residential"}
METHODS = {"password": "password", "strong": "password+push", "session_cookie": "session_cookie"}
WITHHELD = "withheld"
# In front of a name that stands for "the file does not say". No file can hold a NUL, so it is no real one.
NOBODYS = "\0"
LOOK_BACK = timedelta(days=7)  # of a confirmation that does not say when the attack began

_WHEN = "with its zone, as 2026-11-02T14:05:00+01:00, or without one and with --timezone"
_NUMBER = "every number in one form, as +421900123456"
EVENT_COLUMNS = (
    Column("time", f"when it happened, {_WHEN}", True),
    Column("customer", "the customer's or account's id", True),
    Column("channel", ", ".join(EVENTS), True),
    Column("event", "; ".join(f"{channel}: {', '.join(names)}" for channel, names in EVENTS.items()), True),
    Column("device", "the device's id or fingerprint"),
    Column(
        "session", "the online session's id; with device, it shows a session that moved to another device"
    ),
    Column("country", "where the login or device was, always spelled the same way, as SK"),
    Column("network", f"of the address: {', '.join(NETWORKS)} (hosting = a data centre)"),
    Column("ip", "the address; used only where network is hosting"),
    Column("login_method", "password (alone), strong (with a second factor or a passkey), session_cookie"),
    Column("push_prompts", "how many approval prompts the login sent"),
    Column("payee", "the receiving account of a payee_added or a transfer"),
    Column("amount_eur", "of a transfer, as 1234.50"),
    Column("phone", f"support: the caller's number, or {WITHHELD}; phone_change: the new number; {_NUMBER}"),
)
CONFIRMED_COLUMNS = (
    Column("customer", "whose account was taken over", True),
    Column("confirmed_at", f"when your team confirmed it, {_WHEN}; memory knows it only from then on", True),
    Column("attack_from", f"the attack's first event; empty = {LOOK_BACK.days} days before confirmed_at"),
    Column("attack_to", "the attack's last event; empty = confirmed_at"),
)
CUSTOMER_COLUMNS = (
    Column("customer", "the id, as in the events", True),
    Column("country", "the home country, spelled as in the events"),
    Column("phone", f"the registered number; {_NUMBER}"),
    Column("devices", "the devices known before the first event, with | between them", most=4000),
)
FRAUD_COLUMNS = (
    Column(
        "customer", "who was attacked; whoever is neither here nor in confirmed.csv counts as genuine", True
    ),
    Column("attack_from", f"the attack's first event, {_WHEN}", True),
    Column("harm_at", "when the money left or the customer was locked out", True),
)
TEMPLATES = {
    "events.csv": (EVENT_COLUMNS, "Past events of all customers, one per row, in any order."),
    "confirmed.csv": (CONFIRMED_COLUMNS, "Attacks your team confirmed: what memory learns from. Optional."),
    "customers.csv": (CUSTOMER_COLUMNS, "What you knew of each customer before the first event. Optional."),
    "fraud.csv": (FRAUD_COLUMNS, "Every attack of the period, to count catches and false alarms. Optional."),
}  # fmt: skip


@dataclass(frozen=True)
class Confirmation:
    number: int  # by the time of the confirmation, from 1; the feed's id is confirmed-<number>
    customer: str
    at: datetime
    began: datetime
    event_ids: tuple[str, ...]
    guessed: bool  # without attack_from: everything the customer did in the days before


@dataclass(frozen=True)
class Attack:
    customer: str
    began: int  # epoch seconds, as the detector counts them
    harm: int
    seen: bool  # the file has an event of it before the harm


@dataclass
class Bank:
    """One shadow run's input, ready to replay."""

    accounts: list[dict[str, Any]]
    # The same with the devices of customers.csv only: a device known by assumption is not on any list before
    # its first event.
    registered: list[dict[str, Any]]
    events: list[dict[str, Any]]
    moments: dict[str, datetime]  # event id -> its time, in UTC
    lines: dict[str, int]  # event id -> its line in the events file
    confirmations: list[Confirmation]
    attacks: list[Attack] | None  # None: nobody said which customers were attacked
    victims: frozenset[str]  # every customer of the fraud list or of a confirmation
    listed: frozenset[str]  # every customer of the fraud list
    listed_rows: int  # of the fraud list, the ones that could not be used too
    rows: int
    skipped: list[Skipped]
    unknown: dict[str, tuple[str, ...]]  # file -> columns that are not used
    blind: list[str] = field(default_factory=list)
    assumed: int = 0  # customers whose first device or country was taken as theirs

    @property
    def customers(self) -> list[str]:
        return [a["account_id"] for a in self.accounts]

    @property
    def feed(self) -> list[FeedItem]:
        return [
            FeedItem(f"confirmed-{c.number}", int(c.at.timestamp()), c.event_ids) for c in self.confirmations
        ]


def load(
    events: Path,
    *,
    confirmed: Path | None = None,
    customers: Path | None = None,
    fraud: Path | None = None,
    local: tzinfo | None = None,
) -> Bank:
    table = read(events, EVENT_COLUMNS)
    drafts: list[tuple[datetime, Row, str, str]] = []
    for row in table.rows:
        try:
            drafts.append(_draft(row, local))
        except RowProblem as problem:
            table.skip(row, problem)
    if not drafts:
        first = f"; the first: {min(table.skipped, key=lambda s: s.line)}" if table.skipped else ""
        raise FileProblem(f"{table.name}: no row can be used{first}")
    drafts.sort(key=lambda draft: (draft[0], draft[1].line))

    profiles = _Profiles(None if customers is None else read(customers, CUSTOMER_COLUMNS))
    width = max(5, len(str(len(drafts))))
    built, moments, lines = [], {}, {}
    for number, (at, row, channel, name) in enumerate(drafts, start=1):
        event = profiles.event(f"ev-{number:0{width}}", at, row, channel, name)
        built.append(event)
        moments[event["event_id"]], lines[event["event_id"]] = at, row.line
    bank = Bank(
        profiles.accounts(), profiles.registered(), built, moments, lines, [], None,
        frozenset(), frozenset(), 0, table.total, list(table.skipped),
        {table.name: table.unknown} if table.unknown else {},
    )  # fmt: skip
    if profiles.table is not None:
        _note(bank, profiles.table)
    if confirmed is not None:
        _confirm(bank, read(confirmed, CONFIRMED_COLUMNS), local)
    if fraud is not None:
        _attacks(bank, read(fraud, FRAUD_COLUMNS), local)
    bank.assumed = profiles.assumed
    bank.blind = _blind(table, [d[1] for d in drafts], profiles)
    return bank


def _note(bank: Bank, table: Table) -> None:
    bank.skipped += table.skipped
    if table.unknown:
        bank.unknown[table.name] = table.unknown


# ----- events -------------------------------------------------------------------------------------


def _draft(row: Row, local: tzinfo | None) -> tuple[datetime, Row, str, str]:
    """One checked row: every value of it is good, or it raises."""
    row.need("time")
    at = moment(row, "time", local)
    row.need("customer")
    channel = one_of(row, "channel", tuple(EVENTS))
    name = one_of(row, "event", tuple(EVENTS[channel]))
    one_of(row, "network", tuple(NETWORKS), needed=False)
    one_of(row, "login_method", tuple(METHODS), needed=False)
    whole(row, "push_prompts")
    euros(row, "amount_eur")
    assert at is not None  # noqa: S101 - need() refused an empty one
    return at, row, channel, name


def _phone(text: str) -> str | None:
    """A number without what people write into it: +421 900 123 and 00421-900-123 are one number."""
    if not text or text.lower() == WITHHELD:
        return None
    text = re.sub(r"[\s()./-]", "", text)
    if not re.search(r"[^\W0_]", text):  # a lone 0 or a dash of another alphabet is no number
        return None
    return "+" + text[2:] if text.startswith("00") else text


@dataclass
class _Profile:
    country: str
    phone: str | None
    given: tuple[str, ...]  # devices of customers.csv
    first: str | None = None  # the first device of the events, where no device was given
    # What the file knows of the registered number while the events pass.
    current: str | None = None


class _Profiles:
    """What is known of each customer, from ``customers.csv`` and from the events up to now."""

    def __init__(self, table: Table | None) -> None:
        self.table = table
        self.known: dict[str, _Profile] = {}
        self.seen: dict[str, _Profile] = {}  # the customers with an event, in their order
        self.guessed: set[str] = set()
        self.unchecked_calls = 0
        for row in table.rows if table is not None else ():
            try:
                customer = row.need("customer")
                if customer in self.known:
                    raise RowProblem("customer", "this customer has a row already")
            except RowProblem as problem:
                assert table is not None  # noqa: S101 - there are rows
                table.skip(row, problem)
                continue
            phone = _phone(row.values["phone"])
            devices = tuple(d.strip() for d in row.values["devices"].split("|") if d.strip())
            self.known[customer] = _Profile(row.values["country"].upper(), phone, devices, current=phone)

    @property
    def assumed(self) -> int:
        return len(self.guessed)

    def accounts(self) -> list[dict[str, Any]]:
        return [
            self._account(c, p, (*p.given, *([p.first] if p.first else []), _no_device(c)))
            for c, p in self.seen.items()
        ]

    def registered(self) -> list[dict[str, Any]]:
        return [self._account(c, p, p.given) for c, p in {**self.known, **self.seen}.items()]

    @staticmethod
    def _account(customer: str, profile: _Profile, devices: tuple[str, ...]) -> dict[str, Any]:
        return {
            "account_id": customer, "home_country": profile.country,
            "registered_phone_hash": profile.phone or "", "known_devices": list(devices),
        }  # fmt: skip

    def event(self, event_id: str, at: datetime, row: Row, channel: str, name: str) -> dict[str, Any]:
        value = row.values
        customer = value["customer"]
        profile = self.seen.setdefault(customer, self.known.get(customer) or _Profile("", None, ()))
        device, session, country = value["device"] or None, value["session"] or None, value["country"].upper()
        kind = EVENTS[channel][name]
        # A failed login may be somebody else's: nothing is assumed from it.
        failed = kind in ("fail_password", "fail_mfa")
        if device and not failed and not profile.given and profile.first is None:
            profile.first = device
            self.guessed.add(customer)
        if country and channel in ("login", "device") and not profile.country:
            if failed:
                country = ""  # nothing to compare it with yet
            else:
                profile.country = country
                self.guessed.add(customer)
        if device is None and name in ("success", "session_seen"):
            device, session = _no_device(customer), None
        elif device is None and name == "new_device":  # new, but nobody can know it again
            device = f"{NOBODYS}some-device:{event_id}"
        network = NETWORKS.get(value["network"].lower())
        return {
            "event_id": event_id,
            "ts": f"{at:%Y-%m-%dT%H:%M:%SZ}",
            "channel": channel,
            "event_type": {"login": "login", "support": "support_contact"}.get(channel, kind),
            "account_id": customer,
            # A session of its own where the file names none, so that no two rows look like one session.
            "session_id": session or f"{NOBODYS}no-session:{event_id}",
            "device_fp": device,
            "ip": value["ip"] or None,
            "asn": None,
            "asn_type": network,
            "geo_country": country or None,
            "geo_city": None,
            "ua_family": None,
            "os": None,
            "payload": self._payload(row, channel, kind, profile, event_id),
        }

    def _payload(self, row: Row, channel: str, kind: str, profile: _Profile, event_id: str) -> dict[str, Any]:
        value, phone = row.values, _phone(row.values["phone"])
        if channel == "login":
            method = METHODS[value["login_method"].lower() or "strong"]
            return {"result": kind, "auth_method": method, "mfa_prompts_count": whole(row, "push_prompts")}
        if channel == "device":
            if kind == "phone_change":
                profile.current = phone
            return {"action": kind, "new_value_hash": phone if kind == "phone_change" else None}
        if channel == "transaction":
            payee = value["payee"] or (f"{NOBODYS}some-payee:{event_id}" if kind == "payee_add" else None)
            return {"type": kind, "amount_eur": euros(row, "amount_eur") or 0.0, "payee_id": payee}
        # The detector compares the caller with the registered number only for a call by phone. Where one of
        # the two is not known there is nothing to compare.
        called = phone is not None or value["phone"].lower() == WITHHELD
        self.unchecked_calls += called and profile.current is None
        medium = "phone" if called and profile.current is not None else "unknown"
        return {"medium": medium, "intent": kind, "caller_number_hash": phone}


def _no_device(customer: str) -> str:
    """The device of a row that names none: known to the customer, and seen with nobody else."""
    return f"{NOBODYS}no-device:{customer}"


# ----- confirmed attacks and the fraud list --------------------------------------------------------


def _by_customer(bank: Bank) -> dict[str, tuple[list[datetime], list[str]]]:
    found: dict[str, tuple[list[datetime], list[str]]] = {}
    for event in bank.events:
        times, ids = found.setdefault(event["account_id"], ([], []))
        times.append(bank.moments[event["event_id"]])
        ids.append(event["event_id"])
    return found


def _confirm(bank: Bank, table: Table, local: tzinfo | None) -> None:
    """Each confirmation with the attack's events up to it: never one that came later."""
    by_customer = _by_customer(bank)
    found, seen = [], set()
    for row in table.rows:
        try:
            customer = row.need("customer")
            bank.victims |= {customer}
            row.need("confirmed_at")
            at, began, ended = (moment(row, c, local) for c in ("confirmed_at", "attack_from", "attack_to"))
            assert at is not None  # noqa: S101 - need() refused an empty one
            guessed = began is None
            began = began or at - LOOK_BACK
            if ended is not None and ended < began:
                start = f"{LOOK_BACK.days} days before confirmed_at" if guessed else "attack_from"
                raise RowProblem("attack_to", f"earlier than {start}")
            if began > at:
                raise RowProblem("attack_from", "later than confirmed_at")
            times, ids = by_customer.get(customer, ([], []))
            last = min(ended or at, at)
            event_ids = tuple(i for t, i in zip(times, ids, strict=True) if began <= t <= last)
            if not event_ids:
                raise RowProblem(None, "the events file has no event of this customer in that time")
            if (at, event_ids) in seen:
                raise RowProblem(None, "this confirmation has a row already")
            seen.add((at, event_ids))
            found.append((at, event_ids, customer, began, guessed))
        except RowProblem as problem:
            table.skip(row, problem)
    found.sort(key=lambda item: item[:2])
    bank.confirmations = [
        Confirmation(number, customer, at, began, ids, guessed)
        for number, (at, ids, customer, began, guessed) in enumerate(found, start=1)
    ]
    _note(bank, table)


def _attacks(bank: Bank, table: Table, local: tzinfo | None) -> None:
    by_customer = _by_customer(bank)
    attacks, seen = [], set()
    for row in table.rows:
        try:
            customer = row.need("customer")
            bank.listed |= {customer}  # even if the times are wrong: not a genuine customer
            bank.victims |= {customer}
            row.need("attack_from")
            row.need("harm_at")
            began, harm = moment(row, "attack_from", local), moment(row, "harm_at", local)
            assert began is not None  # noqa: S101 - need() refused an empty one
            assert harm is not None  # noqa: S101
            if harm < began:
                raise RowProblem("harm_at", "earlier than attack_from")
            start, stop = int(began.timestamp()), int(harm.timestamp())
            if (customer, start, stop) in seen:
                raise RowProblem(None, "this attack has a row already")
            seen.add((customer, start, stop))
            times = [int(t.timestamp()) for t in by_customer.get(customer, ([], []))[0]]
            attacks.append(Attack(customer, start, stop, any(start <= t < stop for t in times)))
        except RowProblem as problem:
            table.skip(row, problem)
    bank.attacks, bank.listed_rows = attacks, table.total
    _note(bank, table)


# ----- what cannot be seen -------------------------------------------------------------------------

# Where the rules read a device or a network. A card payment and a call have neither.
ONLINE = {
    "login": tuple(EVENTS["login"]), "device": tuple(EVENTS["device"]),
    "transaction": ("payee_added", "transfer", "limit_change"),
}  # fmt: skip
# column -> (whose rows could have it, what is not seen without it)
LOSES: dict[str, tuple[Mapping[str, tuple[str, ...]], str]] = {
    "device": (
        ONLINE,
        "a login from a new device, a device shared by two customers, or the device of a confirmed attack",
    ),
    "session": ({"login": ("success",), "device": ("session_seen",)}, "a session that moves to a new device"),
    "country": ({"login": ONLINE["login"], "device": ONLINE["device"]}, "activity from abroad"),
    "network": (
        ONLINE,
        "activity from a data centre, or that a login from abroad came over a VPN (it counts as abroad)",
    ),
    "login_method": (
        {"login": ("success",)}, "a login with a password alone, or one that continues a stolen session",
    ),
    "push_prompts": (
        {"login": ("success",)}, "a customer who gives in after many approval prompts (denied ones count)",
    ),
    "payee": (
        {"transaction": ("payee_added", "transfer")},
        "a large transfer to somebody new, a payee two customers share, or the payee of a confirmed attack",
    ),
    "amount_eur": ({"transaction": ("transfer",)}, "a large transfer to somebody new"),
    "phone": (
        {"support": tuple(EVENTS["support"]), "device": ("phone_change",)},
        "whether a caller's number is strange or came back (a chat or an email has none)",
    ),
}  # fmt: skip
CHANNEL_LOSES = {
    "login": "stolen passwords and logins from new places",
    "device": "a new device, second factor, phone number or email address",
    "transaction": "a new payee and the money leaving",
    "support": "an attacker who talks the help desk into a reset",
}


def _says_nothing(row: Row, column: str) -> bool:
    """Is the value missing? In a phone number that includes a 0 or a lone sign, but not a withheld one."""
    text = row.values[column]
    return not text or (column == "phone" and _phone(text) is None and text.lower() != WITHHELD)


def _blind(table: Table, rows: list[Row], profiles: _Profiles) -> list[str]:
    """What the detector cannot see in these files, in plain words."""
    found = []
    by_channel: dict[str, list[Row]] = {channel: [] for channel in EVENTS}
    for row in rows:
        by_channel[row.values["channel"].lower()].append(row)
    for channel, mine in by_channel.items():
        if not mine:
            found.append(f"No {channel} events: it cannot see {CHANNEL_LOSES[channel]}.")
    for column, (where, loss) in LOSES.items():
        able = [r for channel, names in where.items() for r in by_channel[channel]
                if r.values["event"].lower() in names]  # fmt: skip
        empty = sum(1 for r in able if _says_nothing(r, column))
        if able and empty == len(able):
            found.append(f"No value in the column {column}: it cannot see {loss}.")
        elif empty:
            found.append(
                f"{column} is empty in {empty:,} of {len(able):,} rows that can have it:"
                f" there it cannot see {loss}."
            )
    hosting = [r for r in rows if r.values["network"].lower() == "hosting"]
    if empty := sum(1 for r in hosting if not r.values["ip"]):
        found.append(
            f"ip is empty in {empty:,} of {len(hosting):,} rows from a data centre: there it cannot see that"
            " an attack's address came back."
        )
    if profiles.unchecked_calls:
        found.append(
            "Calls to support that could not be compared with a registered number:"
            f" {profiles.unchecked_calls:,}. There it cannot see that a stranger called."
        )
    return found
