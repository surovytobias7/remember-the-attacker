"""Genuine new customers of the v2 worlds: accounts opened during the month.

v1 gives every customer a full history from day 0. A v2 world picks a small cohort of customers
whose account opens on a later day. Their day-0 snapshot (``accounts.jsonl``) knows no device and
no payee, nothing of theirs happens before their first login, and from then on their routine is
the one v1 built for them, with the steps a new account needs: the first login on their phone,
each device seen for the first time, and the payees they bring along added before they are paid.

The cohort is chosen from customers no look-alike episode uses, before the attack plan, which then
leaves them alone (a new customer is a genuine hard negative here, not a victim). Who joins and
when is recorded in the manifest, which detectors do not read; no event says it.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any

from rta.world.generator import DAY, HOUR, Builder, Customer, Session, mfa_auth

COHORT_SIZE = 6
# Accounts open on one of these days: after the warm-up, before wave 3 ends.
ONBOARDING_DAYS = (4, 24)


@dataclass(frozen=True)
class Onboarding:
    customer: Customer
    t: int  # the first login


def choose_cohort(b: Builder, scenario_id: str, taken: set[str]) -> list[Onboarding]:
    """Pick the new customers from those outside ``taken``, from a stream of their own. Password-only
    customers are left to credential stuffing, as v1's reserve does."""
    rng = random.Random(f"rta-world-v2:{scenario_id}:new-customers")
    pool = [c for c in b.customers if c.account_id not in taken and c.mfa != "none"]
    chosen = sorted(rng.sample(pool, COHORT_SIZE), key=lambda c: c.account_id)
    cohort = []
    for c in chosen:
        day = rng.randint(*ONBOARDING_DAYS)
        cohort.append(Onboarding(c, b.active_time(rng, c, day)))
    return cohort


def apply_cohort(
    b: Builder, scenario_id: str, cohort: list[Onboarding], accounts: list[dict[str, Any]]
) -> None:
    """Remove what each new customer did before joining, add the steps of a new account and empty
    their day-0 snapshot. Runs after v1's consistency passes and before the attacks."""
    from rta.world.generator import _drop_orphan_payments

    rng = random.Random(f"rta-world-v2:{scenario_id}:onboarding")
    snapshot = {a["account_id"]: a for a in accounts}
    for onboarding in cohort:
        c, t0 = onboarding.customer, onboarding.t
        own = [d for d in b.drafts if d.account_id == c.account_id]
        opened: dict[str, int] = {}
        for d in own:
            if d.session_id is not None:
                opened[d.session_id] = min(opened.get(d.session_id, d.t), d.t)
        early = {s for s, t in opened.items() if t < t0}
        gone = {id(d) for d in own if d.t < t0 or d.session_id in early}
        b.drafts = [d for d in b.drafts if id(d) not in gone]
        c.sessions = [s for s in c.sessions if s.t >= t0 and s.session_id not in early]
        # The first login: on their phone, wherever they are, with the second factor they chose.
        phone = c.phone_device
        place = b.session_place(rng, c, phone, t0)
        session, _ = b.login(rng, c, t0, phone, place, auth=mfa_auth(c.mfa))
        b.device_event(t0 + rng.randrange(5, 60), c, "new_device_seen", via="app", session=session)
        # The payees they bring along, added in that first session.
        t = t0 + rng.randrange(2 * 60, 10 * 60)
        for payee in [p for p in c.payees if p not in c.payee_since]:
            b.transaction(
                t, c, "payee_add", amount_eur=None, payee_id=payee, payee_is_new=True, session=session
            )
            c.payee_since[payee] = t
            t += rng.randrange(20, 180)
        _first_seen(b, rng, c, t0)
        _no_exemption_before_seen(b, c)
        snapshot[c.account_id]["known_devices"] = []
        snapshot[c.account_id]["payees"] = []
    # Payees added in a removed session were never added: their later payments go too.
    _drop_orphan_payments(b)


def _first_seen(b: Builder, rng: random.Random, c: Customer, t0: int) -> None:
    """Each day-0 device other than the phone gets its ``new_device_seen`` at its first use after joining."""
    others = {device.fp for device in c.devices[1:]}  # their day-0 devices besides the phone
    first: dict[str, Any] = {}
    for d in sorted(b.drafts, key=lambda d: (d.t, d.tiebreak)):
        if d.account_id != c.account_id or d.device is None or d.t <= t0 or d.device.fp not in others:
            continue
        if d.channel == "login" and d.payload["result"] != "success":
            continue  # a failed login opens no session the device could be seen in
        first.setdefault(d.device.fp, d)
    for d in first.values():
        if d.event_type == "new_device_seen":
            continue
        session = Session(d.t, d.session_id, d.device, d.place) if d.session_id else None
        when = d.t + rng.randrange(5, 60)
        if session is not None:
            b.device_event(
                when, c, "new_device_seen", via="app" if d.device.mobile else "web", session=session
            )
        else:
            b.device_event(
                when,
                c,
                "new_device_seen",
                via="app" if d.device.mobile else "web",
                device=d.device,
                place=d.place,
            )


def _no_exemption_before_seen(b: Builder, c: Customer) -> None:
    """A new customer's devices are unknown to the bank until their ``new_device_seen``: v1 built
    some of their logins as trusted-device exemptions (password alone), which on an unknown device
    ask for the second factor instead."""
    seen: dict[str, int] = {}
    for d in b.drafts:
        if d.account_id == c.account_id and d.event_type == "new_device_seen" and d.device is not None:
            seen[d.device.fp] = min(seen.get(d.device.fp, d.t), d.t)
    auth = mfa_auth(c.mfa)
    for d in b.drafts:
        if d.account_id != c.account_id or d.channel != "login" or d.device is None:
            continue
        p = d.payload
        if (
            p["result"] == "success"
            and p["auth_method"] == "password"
            and d.t <= seen.get(d.device.fp, b.end)
        ):
            p["auth_method"], p["mfa_prompts_count"] = auth, 1 if auth == "password+push" else 0


def manifest_rows(cohort: list[Onboarding]) -> list[dict[str, Any]]:
    return [
        {"account_id": o.customer.account_id, "joined_day": o.t // DAY, "joined_hour": o.t % DAY // HOUR}
        for o in cohort
    ]
