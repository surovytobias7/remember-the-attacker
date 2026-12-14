"""Seeded generator of the synthetic bank: customers, benign activity and look-alike episodes.

Attack campaigns come from :mod:`rta.world.attacks`. :func:`generate` puts both together, sorts
the events by time and assigns ids after sorting, so an id never reveals how an event was made.

Ground truth (``labels``, ``campaigns``) is kept apart from what detectors may read (``accounts``,
``events``). Event payloads carry no label, campaign or risk field.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import timedelta
from pathlib import Path
from typing import Any

from rta.seeds import BURNED_SEEDS, REPORTED_RANGE, REPORTED_SEEDS
from rta.world.config import SHARED_LOOKALIKE_SIZES, TRANSFER_LIMITS_EUR, Persona, WorldConfig, load_config
from rta.world.infra import (
    CITIES,
    HOSTING_COUNTRIES,
    TRAVEL_COUNTRIES,
    VPN_COUNTRIES,
    Asn,
    Device,
    Ids,
    Network,
    Place,
    amount,
    binomial,
    new_device,
)
from rta.world.transcripts import (
    IDENTITY_VERIFIED_NOTE,
    KBA_PASSED_NOTE,
    ROUTINE_INTENTS,
    SENSITIVE_INTENTS,
    TRANSCRIPTS,
)

GENERATOR_VERSION = "world-v1.1"

# Seeds 0 and 1 are for tuning. Seeds 3-22 are the reported seeds: they must not be generated,
# examined or used for tuning before the tuning freeze commit (docs/evaluation-protocol.md), so
# the generator refuses them until that commit unlocks them. Seed 2 is burned and refused forever.
# The values live in rta.seeds, the one source of truth.

DAY = 86_400
HOUR = 3_600
MINUTE = 60
# Recipients many genuine customers pay, and the share of routine new payees that are one of them.
SHARED_PAYEES = 6
SHARED_PAYEE_SHARE = 0.15

# New transfer limits; benign customers and attackers pick from the same values.
LIMITS_EUR = TRANSFER_LIMITS_EUR
# Bounds of a cash-out in euros, [low, high): see cash_out_sum, which genuine payments to someone
# new share.
CASH_OUT_EUR = (900, 4900)
MERCHANTS = (
    "grocery",
    "restaurant",
    "fuel",
    "pharmacy",
    "online_retail",
    "transport",
    "clothing",
    "electronics",
)


class SeedNotAllowedError(ValueError):
    """Raised for a reported seed that the tuning freeze record does not unlock, and always for the
    burned seed 2."""


def check_seed(seed: int) -> None:
    """Refuse a negative seed, the burned seed 2 always, and a reported seed (3-22) unless the
    valid tuning freeze record names it (``rta.freeze.unlocked_seeds``, the one gate every run goes
    through). With no record, or a record that is not valid, every reported seed is refused."""
    if seed < 0:
        raise SeedNotAllowedError("seeds are non-negative integers")
    if seed in BURNED_SEEDS:
        raise SeedNotAllowedError(
            f"seed {seed} is burned and refused forever: it was generated before the tuning freeze, "
            f"so the reported seeds are {REPORTED_RANGE} (docs/evaluation-protocol.md)."
        )
    if seed in REPORTED_SEEDS:
        from rta.freeze import FreezeRecordError, unlocked_seeds

        try:
            unlocked = unlocked_seeds()
        except FreezeRecordError as exc:
            raise SeedNotAllowedError(
                f"seed {seed} is a reported seed ({REPORTED_RANGE}), and it stays refused: {exc}"
            ) from None
        if seed not in unlocked:
            raise SeedNotAllowedError(
                f"seed {seed} is a reported seed ({REPORTED_RANGE}); it may only be generated after the "
                "tuning freeze commit, and only if the freeze record names it. Use the tuning seeds 0 and 1."
            )


@dataclass(slots=True)
class Session:
    t: int
    session_id: str
    device: Device
    place: Place


@dataclass(slots=True)
class Customer:
    account_id: str
    persona: str
    profile: Persona
    home_country: str
    home_city: str
    home: Place
    mobile_asn: Asn
    mobile_subnet: int
    devices: list[Device]
    mfa: str
    phone: str
    email: str
    payees: list[str]
    corporate: Place | None = None
    payee_since: dict[str, int] = field(default_factory=dict)  # payees added during the world
    student: bool = False
    vpn: bool = False
    hosting_vpn: Place | None = None
    sessions: list[Session] = field(default_factory=list)

    @property
    def phone_device(self) -> Device:
        return self.devices[0]


@dataclass(slots=True)
class Draft:
    """An event before sorting. Ground-truth fields stay out of the published event."""

    t: int
    tiebreak: float
    channel: str
    event_type: str
    account_id: str
    session_id: str | None
    device: Device | None
    place: Place | None
    payload: dict[str, Any]
    campaign_id: str | None = None
    playbook: str | None = None
    wave: int | None = None
    step_idx: int | None = None
    ring_id: str | None = None
    lookalike: str | None = None
    geo_override: tuple[str, str] | None = None  # card purchases: merchant country and city

    @property
    def is_attack(self) -> bool:
        return self.campaign_id is not None


@dataclass
class WorldData:
    seed: int
    accounts: list[dict[str, Any]]
    events: list[dict[str, Any]]
    labels: list[dict[str, Any]]
    campaigns: list[dict[str, Any]]
    manifest: dict[str, Any]
    config: WorldConfig | None = None  # the parameters the world was built with


class Builder:
    """Mutable state shared by the benign and attack parts of one seed."""

    def __init__(self, config: WorldConfig, seed: int, ring_link_prob: float = 1.0) -> None:
        self.config = config
        self.seed = seed
        # Chance that a wave-2 ring campaign keeps its link to wave 1 (attacks.emit); 1 in the main
        # world. Only the stress variants of rta.world.stress set another value.
        self.ring_link_prob = ring_link_prob
        # Independent streams, so a change in one part (say, attacks) leaves the others intact.
        self.rng = random.Random(f"rta-world:{seed}:customers")
        self.benign_rng = random.Random(f"rta-world:{seed}:benign")
        self.lookalike_rng = random.Random(f"rta-world:{seed}:lookalikes")
        self.attack_rng = random.Random(f"rta-world:{seed}:attacks")
        self.purchase_rng = random.Random(f"rta-world:{seed}:small-purchases")
        self._tie_rng = random.Random(f"rta-world:{seed}:tiebreak")
        self.ids = Ids(random.Random(f"rta-world:{seed}:ids"))
        self.network = Network(random.Random(f"rta-world:{seed}:network"), tuple(config.world.home_countries))
        self.end = config.world.days * DAY
        self.drafts: list[Draft] = []
        self.customers: list[Customer] = []
        self.agents = tuple(f"agent-{i:02d}" for i in range(1, config.world.benign.support_agents + 1))
        # Recipients many customers pay: a letting agency, a school, a sports club, a utility. A
        # payee several accounts add is therefore not attack infrastructure by itself.
        self.shared_payees = [self.ids.new("py") for _ in range(SHARED_PAYEES)]
        # Accounts whose owner switched second factor during the world: account -> (time, factor).
        self.factor_switches: dict[str, tuple[int, str]] = {}
        # Accounts whose phone was lost: account -> (support call, new device enrolled). In between,
        # no login that needs the old phone (push or passkey) succeeds.
        self.factor_gaps: dict[str, tuple[int, int]] = {}
        # Phones customers lost (a new_phone episode): account, the phone's fingerprint, and when
        # the customer called about it. Nothing genuine happens on it from then on.
        self.lost_phones: list[tuple[str, str, int]] = []

    # ----- emitting ---------------------------------------------------------------------------

    def emit(
        self,
        t: int,
        channel: str,
        event_type: str,
        customer: Customer,
        payload: dict[str, Any],
        *,
        session: Session | None = None,
        device: Device | None = None,
        place: Place | None = None,
        lookalike: str | None = None,
    ) -> Draft:
        if session is not None:
            device = device or session.device
            place = place or session.place
        draft = Draft(
            t=t,
            tiebreak=self._tie_rng.random(),
            channel=channel,
            event_type=event_type,
            account_id=customer.account_id,
            session_id=session.session_id if session else None,
            device=device,
            place=place,
            payload=payload,
            lookalike=lookalike,
        )
        # Benign steps that would fall after the world's end are dropped, never squeezed onto its
        # last second: that could reorder a session and its transfers. Attack steps are checked
        # before they get here (attacks.Run.at) and never dropped.
        if 0 <= t < self.end:
            self.drafts.append(draft)
        return draft

    def login(
        self,
        rng: random.Random,
        customer: Customer,
        t: int,
        device: Device,
        place: Place,
        *,
        result: str = "success",
        auth: str | None = None,
        prompts: int | None = None,
        session: Session | None = None,
        lookalike: str | None = None,
        record: bool = True,
    ) -> tuple[Session, Draft]:
        """A login attempt. A successful fresh login opens a session that later events can reuse."""
        if auth is None:
            known = device in customer.devices
            exempt = known and rng.random() < self.config.world.benign.exempt_login_share
            auth = "password" if exempt else mfa_auth(customer.mfa)
        if prompts is None:
            prompts = 1 if auth == "password+push" else 0
        session = session or Session(t, self.ids.new("s"), device, place)
        draft = self.emit(
            t,
            "login",
            "login",
            customer,
            {
                "result": result,
                "auth_method": auth,
                "mfa_prompts_count": prompts,
                "failed_attempts_last_hour": 0,  # filled in after sorting
                "rtt_ms": rng.randint(40, 260) if device.mobile else rng.randint(15, 120),
            },
            session=session,
            device=device,
            place=place,
            lookalike=lookalike,
        )
        if record and result == "success" and auth != "session_cookie" and t < self.end:
            customer.sessions.append(session)
        return session, draft

    def device_event(
        self,
        t: int,
        customer: Customer,
        action: str,
        *,
        via: str,
        session: Session | None = None,
        device: Device | None = None,
        place: Place | None = None,
        lookalike: str | None = None,
    ) -> Draft:
        old: str | None = None
        new: str | None = None
        # Phone and email hashes follow the account: the old value is the one registered now.
        if action == "phone_change":
            old, new = customer.phone, self.ids.new("ph")
            customer.phone = new
        elif action == "email_change":
            old, new = customer.email, self.ids.new("em")
            customer.email = new
        elif action in ("mfa_enroll", "mfa_remove", "password_change"):
            old, new = self.ids.new("h"), self.ids.new("h")
        return self.emit(
            t,
            "device",
            action,
            customer,
            {
                "action": action,
                "old_value_hash": old,
                "new_value_hash": new,
                "initiated_via": via,
            },
            session=session,
            device=device,
            place=place,
            lookalike=lookalike,
        )

    def transaction(
        self,
        t: int,
        customer: Customer,
        kind: str,
        *,
        amount_eur: float | None,
        payee_id: str | None = None,
        payee_is_new: bool = False,
        merchant: str | None = None,
        country: str | None = None,
        session: Session | None = None,
        lookalike: str | None = None,
    ) -> Draft:
        return self.emit(
            t,
            "transaction",
            kind,
            customer,
            {
                "type": kind,
                "amount_eur": amount_eur,
                "payee_id": payee_id,
                "payee_is_new": payee_is_new,
                "merchant_category": merchant,
                "country": country or customer.home_country,
            },
            session=session,
            lookalike=lookalike,
        )

    def support(
        self,
        rng: random.Random,
        t: int,
        customer: Customer,
        intent: str,
        *,
        medium: str,
        kba_passed: bool | None,
        caller: str | None,
        script: int | None = None,
        agent: str | None = None,
        lookalike: str | None = None,
    ) -> Draft:
        pool = TRANSCRIPTS[intent]
        lines = pool[script if script is not None else rng.randrange(len(pool))]
        # Notes that would contradict kba_passed are dropped (transcripts.py). At world-v1, 807
        # contacts said the questions were passed in a chat, an email or a failed call.
        if not (medium == "phone" and kba_passed):
            lines = tuple(line for line in lines if line != KBA_PASSED_NOTE)
        if medium == "phone" and kba_passed is False:
            lines = tuple(line for line in lines if line != IDENTITY_VERIFIED_NOTE)
        return self.emit(
            t,
            "support",
            "support_contact",
            customer,
            {
                "medium": medium,
                "intent": intent,
                "kba_passed": kba_passed if medium == "phone" else None,
                "caller_number_hash": caller if medium == "phone" else None,
                "agent_id": agent or rng.choice(self.agents),
                "transcript": list(lines),
            },
            lookalike=lookalike,
        )

    # ----- places and times ---------------------------------------------------------------------

    def mobile_place(self, customer: Customer) -> Place:
        return self.network.place(
            customer.mobile_asn,
            customer.home_country,
            self.network.address(customer.mobile_asn, customer.mobile_subnet),
        )

    def session_place(self, rng: random.Random, customer: Customer, device: Device, t: int) -> Place:
        benign = self.config.world.benign
        day, hour = t // DAY, (t % DAY) // HOUR
        at_work = customer.corporate is not None and day % 7 < 5 and 8 <= hour < 18
        office_share = benign.corporate_login_share / 2 if device.mobile else benign.corporate_login_share
        if at_work and rng.random() < office_share:
            return customer.corporate  # type: ignore[return-value]  # office wifi or the office laptop
        if rng.random() < benign.visit_share:
            # At family or friends, or on a new home connection: a residential address the bank has
            # not seen, usually in the customer's own city, as rented residential proxies are.
            return residential_exit(self, rng, customer)
        if device.mobile:
            return self.mobile_place(customer) if rng.random() < 0.55 else customer.home
        if customer.student and rng.random() < benign.university_login_share:
            return self.network.place(self.network.university, customer.home_country)
        if customer.hosting_vpn and rng.random() < 0.7:
            return customer.hosting_vpn
        if customer.vpn and rng.random() < 0.5:
            return self.network.place(self.network.vpn, rng.choice(VPN_COUNTRIES))
        return customer.home

    def active_time(self, rng: random.Random, customer: Customer, day: int) -> int:
        start, end = customer.profile.active_hours
        if start > 0 and rng.random() < self.config.world.benign.night_share:
            return day * DAY + rng.randrange(0, start * HOUR)
        return day * DAY + rng.randrange(start * HOUR, end * HOUR)


def larger_sum(rng: random.Random, bounds: tuple[int, int]) -> float:
    """A larger sum to someone the customer already paid on day 0 (savings to their own account at
    another bank, a car): evenly between ``bounds`` euros, to the cent. Attackers never pay a
    day-0 payee; a larger sum to someone new is drawn like a cash-out (:func:`cash_out_sum`)."""
    low, high = bounds
    return rng.randrange(low * 100, high * 100) / 100


def cash_out_sum(rng: random.Random, config: WorldConfig) -> float:
    """The sum of a cash-out: evenly between ``CASH_OUT_EUR`` euros, to the cent, and never below
    the completion threshold, so every campaign that cashes out completes. Attackers draw every
    cash-out with it, and genuine customers every larger sum they pay to someone new (a deposit, a
    car, a tradesperson's bill), each from their own random stream, so the two have the same
    distribution by construction. Thirteenth review: genuine large payments were drawn over a
    wider range and far fewer of them went to someone new from a new device, so narrow bands of
    cash-outs (an instant transfer of 2,900-2,999.99 euros from a device and to a payee both
    missing on day 0) had no genuine counterpart. The transfer limit caps both alike
    (_respect_limits)."""
    low = max(CASH_OUT_EUR[0], config.attacks.completion_threshold_eur)
    return rng.randrange(low * 100, CASH_OUT_EUR[1] * 100) / 100


def small_online_sum(rng: random.Random) -> float:
    """A few euros online, to the cent: an attacker's card test, and a genuine customer's app,
    subscription or parking ticket, drawn alike."""
    return rng.randrange(100, 500) / 100


def add_payee(c: Customer, payee: str, t: int) -> None:
    c.payees.append(payee)
    c.payee_since[payee] = t


def pick_payee(rng: random.Random, c: Customer, t: int) -> str:
    """A payee the customer already has at ``t``: one from day 0 or one added before ``t``."""
    return rng.choice([p for p in c.payees if c.payee_since.get(p, 0) < t])


def residential_exit(
    b: Builder, rng: random.Random, customer: Customer, *, home_city: bool | None = None
) -> Place:
    """A fresh address on the home country's residential ISP; in the customer's own city 60% of
    the time, in another city of the country otherwise. ``home_city`` fixes the choice."""
    net = b.network
    place = net.place(net.residential[customer.home_country], customer.home_country)
    in_city = rng.random() < 0.6 if home_city is None else home_city
    if in_city:
        return replace(place, city=customer.home_city)
    if place.city == customer.home_city:  # the network drew the home city: pick another one
        others = [city for city in CITIES[customer.home_country] if city != customer.home_city]
        return replace(place, city=rng.choice(others))
    return place


def mfa_auth(mfa: str) -> str:
    return {"sms": "password+sms", "push": "password+push", "passkey": "passkey", "none": "password"}[mfa]


# ----- customers ---------------------------------------------------------------------------------


def _persona_counts(config: WorldConfig) -> dict[str, int]:
    """Largest-remainder split of the customers across personas; family members come in pairs."""
    total = config.world.customers
    raw = {name: persona.share * total for name, persona in config.personas.items()}
    counts = {name: int(value) for name, value in raw.items()}
    for name in sorted(raw, key=lambda n: (-(raw[n] - counts[n]), n))[: total - sum(counts.values())]:
        counts[name] += 1
    if counts.get("family", 0) % 2:
        counts["family"] -= 1
        counts["commuter" if "commuter" in counts else next(iter(counts))] += 1
    return counts


def build_customers(b: Builder) -> None:
    config, rng, ids, net = b.config, b.rng, b.ids, b.network
    personas = [name for name, count in _persona_counts(config).items() for _ in range(count)]
    rng.shuffle(personas)
    countries = list(config.world.home_countries)
    weights = list(config.world.home_countries.values())
    mfa_names = list(config.world.mfa)
    mfa_weights = list(config.world.mfa.values())

    # Family members come in pairs: the second joins the first's laptop and home network.
    pending: tuple[Device, Place] | None = None
    for index, persona in enumerate(personas, start=1):
        profile = config.personas[persona]
        country = rng.choices(countries, weights)[0]
        devices = [new_device(rng, ids, mobile=True)]
        home = net.place(net.residential[country], country)
        if persona == "family":
            if pending is None:
                pending = (new_device(rng, ids, mobile=False), home)
                laptop = pending[0]
            else:
                laptop, home = pending
                country, pending = home.country, None
            devices.append(laptop)
        elif rng.random() < profile.second_device:
            devices.append(new_device(rng, ids, mobile=False))
        low, high = profile.payees
        b.customers.append(
            Customer(
                account_id=f"C{index:04d}",
                persona=persona,
                profile=profile,
                home_country=country,
                home_city=home.city,
                home=home,
                mobile_asn=rng.choice(net.mobile),
                mobile_subnet=rng.randrange(1, 40),
                devices=devices,
                mfa=rng.choices(mfa_names, mfa_weights)[0],
                phone=ids.new("ph"),
                email=ids.new("em"),
                payees=[ids.new("py") for _ in range(rng.randint(low, high))],
                student=persona == "student",
            )
        )

    benign = config.world.benign
    # Corporate NAT: one address per company, shared by colleagues from the company's country.
    by_country = sorted(countries, key=lambda c: -config.world.home_countries[c])
    taken: set[str] = set()
    for size, asn, country in zip(benign.corporate_nat_users, net.corporate, by_country, strict=False):
        nat = net.place(asn, country)
        local = [c for c in b.customers if c.home_country == country and c.account_id not in taken]
        office = [c for c in local if c.persona in ("commuter", "small_business")]
        pool = office + [c for c in local if c.persona not in ("commuter", "small_business")]
        for customer in pool[: max(size, 0)] if len(office) < size else rng.sample(office, size):
            customer.corporate = nat
            taken.add(customer.account_id)
    with_laptop = [c for c in b.customers if len(c.devices) > 1]
    for customer in rng.sample(with_laptop, min(benign.vpn_users, len(with_laptop))):
        customer.vpn = True
    rest = [c for c in with_laptop if not c.vpn]
    # SMS and push users first, two of each: phishing-proxy logins (SMS or push) from a hosting
    # provider, with either kit's browser, then have genuine counterparts (see _device_upgrade).
    chosen: list[Customer] = []
    for kind in ("sms", "push", "sms", "push")[: benign.hosting_vpn_users]:
        chosen += [c for c in rest if c.mfa == kind and c not in chosen][:1]
    others = [c for c in rest if c not in chosen]
    chosen += rng.sample(others, max(0, min(benign.hosting_vpn_users - len(chosen), len(others))))
    for customer in chosen:
        # Rented servers sit in the big hosting countries, sometimes in the customer's own.
        country = customer.home_country if rng.random() < 0.3 else rng.choice(HOSTING_COUNTRIES)
        customer.hosting_vpn = net.place(rng.choice(net.hosting), country)


# ----- benign activity ---------------------------------------------------------------------------


def build_benign(b: Builder) -> None:
    rng = b.benign_rng
    days = b.config.world.days
    scale = days / 30
    medium_names = list(b.config.world.benign.medium)
    medium_weights = list(b.config.world.benign.medium.values())
    update_rng = random.Random(f"rta-world:{b.seed}:updates")
    large_rng = random.Random(f"rta-world:{b.seed}:large-transfers")
    for customer in b.customers:
        p = customer.profile
        shared_added: set[str] = set()
        for _ in range(binomial(rng, p.logins * scale)):
            laptop_share = 0.6 if customer.hosting_vpn else 0.35
            others = customer.devices[1:]
            device = rng.choice(others) if others and rng.random() < laptop_share else customer.phone_device
            t = b.active_time(rng, customer, rng.randrange(days))
            place = b.session_place(rng, customer, device, t)
            if rng.random() < b.config.world.benign.typo_share:
                b.login(
                    rng,
                    customer,
                    t - rng.randrange(10, 90),
                    device,
                    place,
                    result="fail_password",
                    auth="password",
                )
            b.login(rng, customer, t, device, place)
        customer.sessions.sort(key=lambda s: s.t)
        sessions = list(customer.sessions)
        if customer.hosting_vpn:
            # The app re-checks devices that connect through an unusual network.
            for s in sessions:
                if s.place == customer.hosting_vpn and rng.random() < 0.5:
                    b.device_event(
                        s.t + rng.randrange(30, 900), customer, "session_seen", via="web", session=s
                    )

        resumed: list[Session] = []
        updates: list[tuple[Draft, bool]] = []
        for _ in range(binomial(rng, p.resumes * scale)):
            if not sessions:
                break
            origin = rng.choice(sessions)
            # Often minutes later (the app was in the background), sometimes days later.
            gap = rng.randrange(5 * MINUTE, HOUR) if rng.random() < 0.3 else rng.randrange(HOUR, 10 * DAY)
            t = origin.t + gap
            if t >= b.end:
                continue
            place = b.session_place(rng, customer, origin.device, t)
            device = origin.device
            share = b.config.world.benign.updated_on_resume_share["app" if device.mobile else "browser"]
            updated = gap >= HOUR and update_rng.random() < share
            if updated:
                # The app or browser updated since: same software, new fingerprint, and the rest of
                # what happens in the resumed session carries it.
                device = Device(b.ids.new("fp"), device.ua_family, device.os, device.mobile)
            _, draft = b.login(rng, customer, t, device, place, auth="session_cookie", session=origin)
            resumed.append(Session(t, origin.session_id, device, place))
            updates.append((draft, updated))
        resumed = _carry_updates(resumed, updates)
        active = sessions + resumed

        for _ in range(binomial(rng, p.device_checks * scale)):
            if not active:
                break
            s = rng.choice(active)
            via = "app" if s.device.mobile else "web"
            b.device_event(s.t + rng.randrange(30, 900), customer, "session_seen", via=via, session=s)

        for _ in range(binomial(rng, p.transfers * scale)):
            if not active:
                break
            s = rng.choice(active)
            t = s.t + rng.randrange(MINUTE, 15 * MINUTE)
            b.transaction(
                t,
                customer,
                "instant_transfer" if rng.random() < 0.3 else "sepa_transfer",
                amount_eur=amount(rng, p.transfer_eur),
                payee_id=pick_payee(rng, customer, t),
                session=s,
            )

        # Genuine new payees: a landlord, a friend, a new supplier. Most are paid straight away.
        for _ in range(binomial(rng, p.new_payees * scale)):
            if not active:
                break
            s = rng.choice(active)
            t = s.t + rng.randrange(MINUTE, 15 * MINUTE)
            fresh = [py for py in b.shared_payees if py not in customer.payees and py not in shared_added]
            if fresh and rng.random() < SHARED_PAYEE_SHARE:
                payee = rng.choice(fresh)
                shared_added.add(payee)  # a customer adds each shared recipient once
            else:
                payee = b.ids.new("py")
            b.transaction(
                t, customer, "payee_add", amount_eur=None, payee_id=payee, payee_is_new=True, session=s
            )
            if rng.random() < 0.7:
                b.transaction(
                    t + rng.randrange(MINUTE, 20 * MINUTE),
                    customer,
                    "instant_transfer" if rng.random() < 0.4 else "sepa_transfer",
                    amount_eur=amount(rng, p.transfer_eur),
                    payee_id=payee,
                    session=s,
                )
            add_payee(customer, payee, t)

        # Now and then a customer moves a larger sum to someone they already paid on day 0 (savings
        # to their own account at another bank, a deposit, a car), half the time instantly, as
        # attackers cash out (eleventh review: on seeds 0-1 no genuine instant transfer of
        # 2,217-3,325 euros). From its own random stream, so the rest of the routine traffic stays put.
        day0 = [py for py in customer.payees if py not in customer.payee_since]
        if active and day0 and large_rng.random() < b.config.world.benign.large_transfer_share:
            s = large_rng.choice(active)
            t = s.t + large_rng.randrange(MINUTE, 15 * MINUTE)
            b.transaction(
                t,
                customer,
                "instant_transfer" if large_rng.random() < 0.5 else "sepa_transfer",
                amount_eur=larger_sum(large_rng, b.config.world.benign.large_transfer_eur),
                payee_id=large_rng.choice(day0),
                session=s,
            )

        # A few customers raise their transfer limit (attackers do it too, before cashing out).
        if active and rng.random() < 0.15:
            s = rng.choice(active)
            b.transaction(
                s.t + rng.randrange(MINUTE, 10 * MINUTE),
                customer,
                "limit_change",
                amount_eur=float(rng.choice(LIMITS_EUR)),
                session=s,
            )

        for _ in range(binomial(rng, p.card * scale)):
            t = b.active_time(rng, customer, rng.randrange(days))
            card_purchase(b, rng, customer, t, customer.home_country)

        for _ in range(binomial(rng, p.support * scale)):
            t = rng.randrange(days) * DAY + rng.randrange(8 * HOUR, 20 * HOUR)
            medium = rng.choices(medium_names, medium_weights)[0]
            # Most contacts are routine; some ask about second factors or contact details
            # without changing anything.
            intent = rng.choice(SENSITIVE_INTENTS) if rng.random() < 0.1 else rng.choice(ROUTINE_INTENTS)
            b.support(
                rng,
                t,
                customer,
                intent,
                medium=medium,
                kba_passed=rng.random() < 0.95,
                caller=benign_caller(b, rng, customer),
            )


def card_purchase(b: Builder, rng: random.Random, customer: Customer, t: int, country: str) -> Draft:
    eur, merchant = amount(rng, customer.profile.card_eur), rng.choice(MERCHANTS)
    if (
        country == customer.home_country
        and b.purchase_rng.random() < b.config.world.benign.small_online_share
    ):
        # An app, a subscription, a parking ticket: a few euros online, like a card test before a
        # takeover (eleventh review: on seeds 0-1 no genuine purchase of 1.50-2.25 euros).
        # From its own random stream, after the usual draws, so the rest of the traffic stays put.
        eur, merchant = small_online_sum(b.purchase_rng), "online_retail"
    draft = b.transaction(t, customer, "card_purchase", amount_eur=eur, merchant=merchant, country=country)
    city = customer.home_city if country == customer.home_country else rng.choice(CITIES[country])
    draft.geo_override = (country, city)
    return draft


def benign_caller(
    b: Builder, rng: random.Random, customer: Customer, other_share: float | None = None
) -> str:
    share = b.config.world.benign.other_number_call_share if other_share is None else other_share
    return b.ids.new("ph") if rng.random() < share else customer.phone


# ----- look-alike episodes -----------------------------------------------------------------------


Episode = tuple[Callable[[Builder, random.Random, Customer, int, int], None], Customer, int, int]


def choose_lookalikes(b: Builder) -> list[Episode]:
    """Who gets which benign episode shaped like part of an attack, and on which day.

    Chosen before the attack plan, which then avoids these customers: every campaign keeps one
    clear story, and the genuine traffic of customers who are never victims does not depend on
    whom the attackers pick (a victim's own traffic reacts to the attack: attacks._victim_reacts).
    """
    rng = b.lookalike_rng
    pool = list(b.customers)
    rng.shuffle(pool)
    # Episodes with a preferred customer (see _suits) go first, so their customers are still free.
    episodes = {
        "device_upgrade": _device_upgrade,
        "travel": _travel,
        "new_phone": _new_phone,
        "forgotten_password": _forgotten_password,
        "new_legit_payee": _new_legit_payee,
        "salary_burst": _salary_burst,
        "helpdesk_mfa_reset": _helpdesk_mfa_reset,
        "push_retry": _push_retry,
        "vpn_geo_jump": _vpn_geo_jump,
        "contact_update": _contact_update,
        "fingerprint_drift": _fingerprint_drift,
    }
    # Keep enough customers of each second-factor kind that some playbook needs exclusively
    # (password-only for stuffing, SMS for SIM swap, push for MFA fatigue): a look-alike episode
    # takes one of them only when it needs that kind itself.
    reserve = dict(b.config.attacks.victim_reserve)
    for kind, needed in _victims_needed(b).items():
        if needed > reserve.get(kind, 0):
            raise ValueError(
                f"attacks.victim_reserve keeps {reserve.get(kind, 0)} customers with second factor "
                f"'{kind}', but {needed} campaigns can only target such customers"
            )
    left = {kind: sum(1 for c in pool if c.mfa == kind) for kind in reserve}

    def spare(candidates: list[Customer]) -> list[Customer]:
        return [c for c in candidates if left.get(c.mfa, 1) > reserve.get(c.mfa, 0)]

    chosen: list[Episode] = []
    for name, episode in episodes.items():
        for index in range(b.config.lookalikes.get(name, 0)):
            suited = [c for c in pool if _suits(name, c, index)]
            # A suited customer outside the reserve, else anyone outside it: an episode never takes
            # a reserved customer while another one is free (seed 3643 once ran out of victims).
            customer = (spare(suited) or spare(pool) or suited or pool)[0]
            pool.remove(customer)
            if customer.mfa in left:
                left[customer.mfa] -= 1
            day = rng.randrange(1, b.config.world.days - 1)  # look-alikes run through all three waves
            chosen.append((episode, customer, day, index))
    return chosen


def _victims_needed(b: Builder) -> dict[str, int]:
    """For each second-factor kind, how many campaigns can only target customers with it."""
    from rta.world.attacks import VICTIM_MFA  # local import: attacks builds on this module

    needed: dict[str, int] = {}
    for wave in b.config.attacks.waves:
        for spec in wave.campaigns:
            allowed = VICTIM_MFA.get(spec.playbook)
            if allowed is not None and len(allowed) == 1:
                needed[allowed[0]] = needed.get(allowed[0], 0) + 1
    return needed


def build_lookalikes(b: Builder, episodes: list[Episode]) -> None:
    for episode, customer, day, index in episodes:
        episode(b, b.lookalike_rng, customer, day, index)


# ----- shared look-alike episodes ----------------------------------------------------------------
#
# Attack crews reuse infrastructure across victims: a caller number, a phone, a mule payee. A join
# such as "this number already called about another account" then points at them, but genuine
# customers share these things too, and a bank sees both. These episodes give the genuine side:
# one person calling for two relatives, a household's new laptop, flatmates paying one new
# landlord. Each takes customers of its own, chosen after the single-customer episodes from its
# own random streams, so the random draws (times, amounts, choices) of those episodes and of the
# routine traffic built before them stay as they were. Ids come from one shared stream, so later
# ids can change, and _larger_sums walks every payment, the episodes' too, so it can redraw a few
# routine amounts built after them (three on seed 0).

# Look-alike episodes that span several customers, and how many each takes.
SHARED_LOOKALIKES = SHARED_LOOKALIKE_SIZES
# An index past every pinned episode of the single-customer functions these episodes reuse, so
# those functions draw their choices instead of taking a pinned one.
UNPINNED = 1_000


@dataclass(frozen=True, slots=True)
class SharedEpisode:
    name: str
    customers: tuple[Customer, ...]
    day: int
    index: int


def choose_shared_lookalikes(b: Builder, taken: set[str]) -> list[SharedEpisode]:
    """Who gets which shared episode, and on which day. ``taken``: customers of the single-customer
    episodes. Customers with a second factor that a playbook needs are left to the attacks, as in
    :func:`choose_lookalikes`."""
    rng = random.Random(f"rta-world:{b.seed}:shared-lookalikes")
    pool = [c for c in b.customers if c.account_id not in taken]
    rng.shuffle(pool)
    reserve = dict(b.config.attacks.victim_reserve)
    left = {kind: sum(1 for c in pool if c.mfa == kind) for kind in reserve}

    def free(c: Customer) -> bool:
        return left.get(c.mfa, 1) > reserve.get(c.mfa, 0)

    def take(c: Customer) -> Customer:
        pool.remove(c)
        if c.mfa in left:
            left[c.mfa] -= 1
        return c

    # As in choose_lookalikes, a reserved customer is taken only when no other one is left; the
    # attack plan then reports a shortage of a second-factor kind if one follows.
    chosen: list[SharedEpisode] = []
    for name, size in SHARED_LOOKALIKES.items():
        for index in range(b.config.lookalikes.get(name, 0)):
            candidates = [c for c in pool if free(c)] or list(pool)
            first = _shared_first(name, candidates)
            if first is None:
                raise ValueError(f"no customer left for the shared look-alike episode {name}")
            group = [take(first)]
            while len(group) < size:
                others = [c for c in pool if free(c)] or list(pool)
                partner = _shared_partner(name, group[0], others)
                if partner is None:
                    raise ValueError(f"no customer left for the shared look-alike episode {name}")
                group.append(take(partner))
            # Early enough that every customer's part fits in the world (they are days apart).
            day = rng.randrange(1, b.config.world.days - 8)
            chosen.append(SharedEpisode(name, tuple(group), day, index))
    return chosen


def _shared_first(name: str, candidates: list[Customer]) -> Customer | None:
    """The first customer of a shared episode: one of a family pair for a household device, an
    elderly customer for a relative's calls, a student for flatmates."""
    preferred = {"household_device": "family", "relative_calls": "elderly", "shared_new_payee": "student"}
    persona = preferred[name]
    if name == "household_device":
        # A family member whose partner (same home) is still free.
        paired = [c for c in candidates if c.persona == persona and _household(c, candidates)]
        return (paired or candidates or [None])[0]
    return ([c for c in candidates if c.persona == persona] or candidates or [None])[0]


def _household(c: Customer, candidates: list[Customer]) -> Customer | None:
    return next((o for o in candidates if o is not c and o.home is c.home), None)


def _shared_partner(name: str, first: Customer, others: list[Customer]) -> Customer | None:
    """Someone the first customer plausibly shares with: the partner at the same home, else someone
    in the same city (a relative, a flatmate), else in the same country."""
    if name == "household_device" and (partner := _household(first, others)) is not None:
        return partner
    if name == "relative_calls":
        same = [o for o in others if o.home_country == first.home_country]
        elderly = [o for o in same if o.persona == "elderly"]
        return (elderly or same or others or [None])[0]
    same_city = [o for o in others if o.home_city == first.home_city]
    same_country = [o for o in others if o.home_country == first.home_country]
    return (same_city or same_country or others or [None])[0]


def build_shared_lookalikes(b: Builder, episodes: list[SharedEpisode]) -> None:
    runners = {
        "relative_calls": _relative_calls,
        "household_device": _household_device,
        "shared_new_payee": _shared_new_payee,
    }
    for episode in episodes:
        rng = random.Random(f"rta-world:{b.seed}:shared-lookalike:{episode.name}:{episode.index}")
        runners[episode.name](b, rng, episode.customers, episode.day, episode.index)


def _relative_calls(
    b: Builder, rng: random.Random, customers: tuple[Customer, ...], day: int, index: int
) -> None:
    """A son or daughter who is not a customer calls support for both parents, days apart, from
    their own number: a phone that broke or got lost. The help desk hears one unregistered number
    about two accounts, like a social engineer's. In the first two episodes the relative has bought
    one phone for both parents (an Android phone in the first), and support resets each parent's
    second factor onto it, as a crew enrols its phone on several victims: one device the bank did
    not know on day 0, running the app, then serves two accounts. The third draws a reset or a lost
    phone for each parent."""
    name = "relative_calls"
    caller = b.ids.new("ph")
    shared: Device | None = None
    if index == 0:
        shared = Device(b.ids.new("fp"), "BankApp-Android", "Android", mobile=True)
    elif index == 1:
        shared = new_device(rng, b.ids, mobile=True)
    for position, c in enumerate(customers):
        when = min(day + position * rng.randint(1, 6), b.config.world.days - 2)
        if shared is not None or rng.random() < 0.6:
            _helpdesk_mfa_reset(b, rng, c, when, UNPINNED, caller=caller, name=name, phone=shared)
        else:
            _new_phone(b, rng, c, when, UNPINNED, caller=caller, name=name)


def _household_device(
    b: Builder, rng: random.Random, customers: tuple[Customer, ...], day: int, index: int
) -> None:
    """A household's new laptop: the first sets it up, the partner signs in to their own account on
    it one to five days later, at the first one's home, and often pays someone new. One device the bank
    did not know on day 0 then serves two accounts, as a crew's phone does. The first episode's
    partner pays someone new right after the first login on it. The second laptop runs Edge and the
    third Safari: there the partner raises the transfer limit for a larger payment, as attackers do
    in a replayed browser session, and in the second both are at relatives' in another city, where
    the bank checks the browser session (a replayed cookie comes from such a residential address)."""
    name = "household_device"
    if index == 1:
        device = Device(b.ids.new("fp"), "Edge", "Windows", mobile=False)
    elif index == 2:
        device = Device(b.ids.new("fp"), "Safari", "macOS", mobile=False)
    else:
        device = new_device(rng, b.ids, mobile=False)
    home = residential_exit(b, rng, customers[0], home_city=False) if index == 1 else customers[0].home
    t = day * DAY
    for position, c in enumerate(customers):
        t = b.active_time(rng, c, min(t // DAY + position * rng.randint(1, 5), b.config.world.days - 2))
        session = _session_login(b, rng, c, t, device, name, place=home, auth=mfa_auth(c.mfa))
        b.device_event(
            t + rng.randrange(5, 60),
            c,
            "new_device_seen",
            via="web",
            device=device,
            place=home,
            lookalike=name,
        )
        c.devices.append(device)
        if position == 0:
            continue
        if index == 1:
            b.device_event(
                t + rng.randrange(2, 10) * MINUTE,
                c,
                "session_seen",
                via="web",
                session=session,
                lookalike=name,
            )
        if index in (1, 2):
            t += rng.randrange(10, 20) * MINUTE
            b.transaction(
                t,
                c,
                "limit_change",
                amount_eur=float(rng.choice(LIMITS_EUR)),
                session=session,
                lookalike=name,
            )
        if index in (0, 1, 2) or rng.random() < 0.5:
            _pay_new_payee(b, rng, c, t + rng.randrange(3, 30) * MINUTE, session, name, pay=True)


def _shared_new_payee(
    b: Builder, rng: random.Random, customers: tuple[Customer, ...], day: int, index: int
) -> None:
    """Flatmates (or friends splitting a holiday flat) add the same new recipient within days and
    each pays a larger sum: a payee no account had on day 0 then takes money from two accounts, as a
    mule does. Drawn like a cash-out (:func:`cash_out_sum`). The first episode pays instantly from a
    laptop bought this month, as a takeover would."""
    name = "shared_new_payee"
    payee = b.ids.new("py")
    t = day * DAY
    for position, c in enumerate(customers):
        t = b.active_time(rng, c, min(t // DAY + position * rng.randint(0, 4), b.config.world.days - 2))
        fresh = index == 0 and position == 1
        device = new_device(rng, b.ids, mobile=False) if fresh else rng.choice(c.devices)
        session = _session_login(b, rng, c, t, device, name, auth=mfa_auth(c.mfa) if fresh else None)
        if fresh:
            b.device_event(
                t + rng.randrange(5, 60),
                c,
                "new_device_seen",
                via="web",
                device=device,
                place=session.place,
                lookalike=name,
            )
            c.devices.append(device)
        t += rng.randrange(2, 15) * MINUTE
        add_payee(c, payee, t)
        b.transaction(
            t,
            c,
            "payee_add",
            amount_eur=None,
            payee_id=payee,
            payee_is_new=True,
            session=session,
            lookalike=name,
        )
        t += rng.randrange(2, 20) * MINUTE
        b.transaction(
            t,
            c,
            "instant_transfer" if fresh or rng.random() < 0.4 else "sepa_transfer",
            amount_eur=cash_out_sum(rng, b.config),
            payee_id=payee,
            session=session,
            lookalike=name,
        )


def _suits(name: str, c: Customer, index: int) -> bool:
    """Who a look-alike episode prefers. Push retries need push. Four new-device episodes go to the
    self-hosted VPN users (two with SMS codes, two with push), so a new device first seen from a
    hosting provider, with either phishing kit's browser and either factor, is not attack-only."""
    if name == "push_retry":
        return c.mfa == "push"
    if name == "helpdesk_mfa_reset" and index < 4:
        # One per second factor: support enrols a push app in its place, as in a takeover.
        return c.mfa == ("sms", "none", "passkey", "push")[index]
    # New devices first seen from a hosting provider with SMS and with push (with each phishing
    # kit's browser), and a password-only login on a new device: all happen to genuine users too.
    if name == "device_upgrade" and index < 5:
        if index == 2:
            return c.mfa == "none"
        return c.hosting_vpn is not None and c.mfa == ("sms", "push", None, "sms", "push")[index]
    return True


def _session_login(
    b: Builder, rng: random.Random, c: Customer, t: int, device: Device, name: str, **kw: Any
) -> Session:
    place = kw.pop("place", None) or b.session_place(rng, c, device, t)
    session, _ = b.login(rng, c, t, device, place, lookalike=name, **kw)
    return session


def _later_resume(
    b: Builder,
    rng: random.Random,
    c: Customer,
    session: Session,
    name: str,
    *,
    soon: bool,
    place: Place | None = None,
    limit: bool = False,
    payee: bool = False,
    transfer: str | None = None,
) -> None:
    """The customer comes back to a session opened on a device added during the world, so a
    resumed session on a device the bank did not know on day 0 is not an attack by itself.
    ``soon``: minutes later, from wherever the phone or laptop is by then. ``limit``: the customer
    raises the transfer limit in the resumed session. ``payee``: the customer adds a new payee
    there (the new device is often why they logged in); ``transfer`` fixes how it is paid."""
    t = session.t + (rng.randrange(5 * MINUTE, HOUR) if soon else rng.randrange(HOUR, 3 * DAY))
    if t < b.end:
        place = place or b.session_place(rng, c, session.device, t)
        b.login(rng, c, t, session.device, place, auth="session_cookie", session=session, lookalike=name)
        resumed = Session(t, session.session_id, session.device, place)
        if limit:
            t += rng.randrange(1, 10) * MINUTE
            amount_eur = float(rng.choice(LIMITS_EUR))
            b.transaction(t, c, "limit_change", amount_eur=amount_eur, session=resumed, lookalike=name)
        if payee:
            _pay_new_payee(
                b,
                rng,
                c,
                t + rng.randrange(2, 20) * MINUTE,
                resumed,
                name,
                pay=transfer is not None,
                transfer=transfer,
            )


def _pay_new_payee(
    b: Builder,
    rng: random.Random,
    c: Customer,
    t: int,
    session: Session,
    name: str,
    *,
    pay: bool = False,
    transfer: str | None = None,
) -> int:
    """A genuine new payee added in ``session`` at ``t``, usually paid straight away (always if
    ``pay``), by SEPA or, a quarter of the time or if ``transfer`` says so, instantly. Returns the
    time of the last event."""
    payee = b.ids.new("py")
    add_payee(c, payee, t)
    b.transaction(
        t, c, "payee_add", amount_eur=None, payee_id=payee, payee_is_new=True, session=session, lookalike=name
    )
    if pay or rng.random() < 0.7:
        t += rng.randrange(2, 20) * MINUTE
        kind = transfer or ("instant_transfer" if rng.random() < 0.25 else "sepa_transfer")
        b.transaction(
            t,
            c,
            kind,
            amount_eur=amount(rng, 400, low=50),
            payee_id=payee,
            session=session,
            lookalike=name,
        )
    return t


def _later_payee(b: Builder, rng: random.Random, c: Customer, t: int, device: Device, name: str) -> None:
    """A genuine new payee some days after a credential change: a hard negative."""
    t = t + rng.randrange(1 * DAY, 4 * DAY)
    s = _session_login(b, rng, c, t, device, name)
    payee = b.ids.new("py")
    t += rng.randrange(2, 15) * MINUTE
    add_payee(c, payee, t)
    b.transaction(
        t,
        c,
        "payee_add",
        amount_eur=None,
        payee_id=payee,
        payee_is_new=True,
        session=s,
        lookalike=name,
    )
    b.transaction(
        t + rng.randrange(16, 40) * MINUTE,
        c,
        "sepa_transfer",
        amount_eur=amount(rng, 900, low=300),
        payee_id=payee,
        session=s,
        lookalike=name,
    )


def _travel(b: Builder, rng: random.Random, c: Customer, day: int, index: int) -> None:
    country = rng.choice(TRAVEL_COUNTRIES)
    length = max(1, min(rng.randint(3, 7), b.config.world.days - day))
    new = new_device(rng, b.ids, mobile=False) if rng.random() < 0.3 else None
    for _ in range(rng.randint(2, 4)):
        t = b.active_time(rng, c, day + rng.randrange(length))
        place = b.network.place(b.network.foreign, country)
        _session_login(b, rng, c, t, c.phone_device, "travel", place=place)
    for _ in range(rng.randint(3, 6)):
        draft = card_purchase(b, rng, c, b.active_time(rng, c, day + rng.randrange(length)), country)
        draft.lookalike = "travel"
    if new is not None:
        t = b.active_time(rng, c, day + rng.randrange(length))
        place = b.network.place(b.network.foreign, country)
        b.login(rng, c, t, new, place, auth=mfa_auth(c.mfa), lookalike="travel")
        b.device_event(
            t + rng.randrange(5, 60),
            c,
            "new_device_seen",
            via="web",
            device=new,
            place=place,
            lookalike="travel",
        )
        c.devices.append(new)


def _new_phone(
    b: Builder,
    rng: random.Random,
    c: Customer,
    day: int,
    index: int,
    *,
    caller: str | None = None,
    name: str = "new_phone",
) -> None:
    """A lost or broken phone. ``caller``: the number support hears, when someone else calls for the
    customer (a relative, see :func:`_relative_calls`); otherwise drawn as usual."""
    # The first episode is the full SIM-swap look-alike: a new number, requested from another phone
    # as the line opens at eight.
    t = day * DAY + (rng.randrange(8 * HOUR, 9 * HOUR) if index == 0 else rng.randrange(8 * HOUR, 19 * HOUR))
    called = t
    change_number = index == 0 or rng.random() < 0.3
    intent = "phone_change" if change_number else "mfa_reset"
    b.support(
        rng,
        t,
        c,
        intent,
        medium="phone",
        kba_passed=True,
        caller=caller or benign_caller(b, rng, c, 1.0 if index == 0 else 0.5),
        lookalike=name,
    )
    if rng.random() < 0.4:
        t += rng.randrange(20, 120) * MINUTE
        b.support(rng, t, c, intent, medium="chat", kba_passed=None, caller=None, lookalike=name)
    phone = new_device(rng, b.ids, mobile=True)
    place = b.mobile_place(c) if rng.random() < 0.5 else c.home
    t += rng.randrange(10, 60) * MINUTE
    if change_number:
        b.device_event(t, c, "phone_change", via="support", lookalike=name)
        t += rng.randrange(2, 20) * MINUTE
    b.device_event(t, c, "password_reset", via="app", device=phone, place=place, lookalike=name)
    b.device_event(
        t + rng.randrange(20, 120), c, "new_device_seen", via="app", device=phone, place=place, lookalike=name
    )
    t += rng.randrange(3, 12) * MINUTE
    if c.mfa in ("sms", "none"):
        # SMS codes reach the (new) SIM: log in, then bind the app on the new phone.
        b.login(rng, c, t, phone, place, auth=mfa_auth(c.mfa), lookalike=name)
        b.device_event(
            t + rng.randrange(30, 300), c, "mfa_enroll", via="app", device=phone, place=place, lookalike=name
        )
    else:
        # Push or passkey lived on the lost phone: support enrols the push app on the new one
        # before the login.
        b.device_event(t, c, "mfa_enroll", via="support", device=phone, place=place, lookalike=name)
        b.factor_gaps[c.account_id] = (called, t)
        _switch_to_push(b, c, t)  # the enrolment replaces the old factor at once
        t += rng.randrange(2, 10) * MINUTE
        b.login(rng, c, t, phone, place, auth=mfa_auth(c.mfa), lookalike=name)
    b.lost_phones.append((c.account_id, c.devices[0].fp, called))
    c.devices[0] = phone
    if rng.random() < 0.2:
        _later_payee(b, rng, c, t, phone, name)


def _forgotten_password(b: Builder, rng: random.Random, c: Customer, day: int, index: int) -> None:
    name = "forgotten_password"
    # Sometimes on a new phone or laptop, where the saved password is missing.
    fresh = index == 0 or rng.random() < 0.3
    device = new_device(rng, b.ids, mobile=rng.random() < 0.5) if fresh else rng.choice(c.devices)
    # The second episode is in the middle of the night, at home; the third away from home, on the
    # home internet of family in another city (attackers' residential proxies sit there too).
    t = day * DAY + rng.randrange(0, 5 * HOUR) if index == 1 else b.active_time(rng, c, day)
    if index == 2:
        place = residential_exit(b, rng, c, home_city=False)
    else:
        place = c.home if index < 2 else b.session_place(rng, c, device, t)
    for _ in range(rng.randint(2, 4)):
        b.login(rng, c, t, device, place, result="fail_password", auth="password", lookalike=name)
        t += rng.randrange(20, 180)
    b.device_event(
        t,
        c,
        "password_reset",
        via="app" if device.mobile else "web",
        device=device,
        place=place,
        lookalike=name,
    )
    t += rng.randrange(60, 400)
    b.login(rng, c, t, device, place, auth=mfa_auth(c.mfa), lookalike=name)
    if fresh:
        via = "app" if device.mobile else "web"
        b.device_event(
            t + rng.randrange(5, 60),
            c,
            "new_device_seen",
            via=via,
            device=device,
            place=place,
            lookalike=name,
        )
        c.devices.append(device)


def _new_legit_payee(b: Builder, rng: random.Random, c: Customer, day: int, index: int) -> None:
    name = "new_legit_payee"
    t = b.active_time(rng, c, day)
    # A small online purchase (an app, a parking ticket), then a payee: the same sequence as a card
    # test before an account takeover. Sometimes the purchase comes before the banking session;
    # sometimes, as in a takeover, while the session is already open (always in the first episode).
    purchase = index == 0 or rng.random() < 0.2
    in_session = purchase and (index == 0 or rng.random() < 0.5)

    def small_purchase() -> None:
        small = b.transaction(
            t,
            c,
            "card_purchase",
            amount_eur=small_online_sum(rng),
            merchant="online_retail",
            country=c.home_country,
            lookalike=name,
        )
        small.geo_override = (c.home_country, c.home_city)

    if purchase and not in_session:
        small_purchase()
        t += rng.randrange(5, 40) * MINUTE
    if index == 0:
        # The first one banks on a laptop bought this month, unknown on day 0: a new device, a card
        # test and a payee is what a takeover looks like, and a genuine customer's day too.
        device = new_device(rng, b.ids, mobile=False)
        s = _session_login(b, rng, c, t, device, name, auth=mfa_auth(c.mfa))
        b.device_event(
            t + rng.randrange(5, 60),
            c,
            "new_device_seen",
            via="web",
            device=device,
            place=s.place,
            lookalike=name,
        )
        c.devices.append(device)
    else:
        device = c.devices[-1] if c.hosting_vpn else rng.choice(c.devices)  # VPN users bank on the laptop
        s = _session_login(b, rng, c, t, device, name)
    if in_session:
        t += rng.randrange(1, 8) * MINUTE
        small_purchase()
    # The second one pays a recipient other customers pay too (a new flat from a letting agency).
    shared = [py for py in b.shared_payees if py not in c.payees]
    payee = rng.choice(shared) if index == 1 and shared else b.ids.new("py")
    t += rng.randrange(2, 10) * MINUTE
    add_payee(c, payee, t)
    b.transaction(
        t, c, "payee_add", amount_eur=None, payee_id=payee, payee_is_new=True, session=s, lookalike=name
    )
    # Usually one payment; sometimes a deposit and then the rest (the first two episodes split).
    parts = 2 if index == 1 or rng.random() < 0.25 else 1
    for _ in range(parts):
        t += rng.randrange(1, 20) * MINUTE
        b.transaction(
            t,
            c,
            rng.choice(("sepa_transfer", "instant_transfer")),
            amount_eur=amount(rng, 1100 // parts, low=600 // parts),
            payee_id=payee,
            session=s,
            lookalike=name,
        )


def _salary_burst(b: Builder, rng: random.Random, c: Customer, day: int, index: int) -> None:
    name = "salary_burst"
    t = b.active_time(rng, c, day)
    s = _session_login(b, rng, c, t, rng.choice(c.devices), name)
    for _ in range(rng.randint(3, 5)):
        t += rng.randrange(60, 4 * MINUTE)
        b.transaction(
            t,
            c,
            "sepa_transfer",
            amount_eur=amount(rng, c.profile.transfer_eur),
            payee_id=pick_payee(rng, c, t),
            session=s,
            lookalike=name,
        )


def _helpdesk_mfa_reset(
    b: Builder,
    rng: random.Random,
    c: Customer,
    day: int,
    index: int,
    *,
    caller: str | None = None,
    name: str = "helpdesk_mfa_reset",
    phone: Device | None = None,
) -> None:
    """Support resets the second factor. ``caller``: as in :func:`_new_phone`. ``phone``: the new
    phone support enrols, when it is already chosen (a relative's phone for two parents)."""
    # The third caller rings as the line opens at eight.
    t = day * DAY + (rng.randrange(8 * HOUR, 9 * HOUR) if index == 2 else rng.randrange(8 * HOUR, 19 * HOUR))
    called = t
    b.support(
        rng,
        t,
        c,
        "mfa_reset",
        medium="phone",
        kba_passed=True,
        caller=caller or benign_caller(b, rng, c, 0.3),
        lookalike=name,
    )
    if rng.random() < 0.5:
        t += rng.randrange(20, 120) * MINUTE
        b.support(rng, t, c, "mfa_reset", medium="chat", kba_passed=None, caller=None, lookalike=name)
    device = phone or new_device(rng, b.ids, mobile=True)
    # Mobile data, home wifi, or the wifi of family or friends in town or elsewhere in the country
    # (the customer is visiting when the phone breaks). The first four episodes cover one each, in
    # an order that changes from world to world, so no second factor goes with one kind of place.
    kinds = ("mobile", "home", "visit", "away")
    offset = random.Random(f"rta-world:{b.seed}:helpdesk-places").randrange(len(kinds))
    kind = kinds[(index + offset) % len(kinds)] if index < len(kinds) else rng.choice(kinds)
    if kind == "mobile":
        place = b.mobile_place(c)
    elif kind == "home":
        place = c.home
    else:
        place = residential_exit(b, rng, c, home_city=kind == "visit")
    t += rng.randrange(15, 90) * MINUTE
    b.device_event(t, c, "mfa_enroll", via="support", device=device, place=place, lookalike=name)
    b.factor_gaps[c.account_id] = (called, t)
    _switch_to_push(b, c, t)  # the enrolment replaces the old factor at once
    b.device_event(
        t + rng.randrange(20, 120),
        c,
        "new_device_seen",
        via="app",
        device=device,
        place=place,
        lookalike=name,
    )
    t += rng.randrange(3, 12) * MINUTE
    session, _ = b.login(rng, c, t, device, place, auth=mfa_auth(c.mfa), lookalike=name)
    c.devices.append(device)
    # Back in, the customer does what they called about: often paying someone new. The first
    # episode does so straight away, on the newly enrolled phone.
    if index == 0 or rng.random() < 0.2:
        _pay_new_payee(b, rng, c, t + rng.randrange(3, 40) * MINUTE, session, name, pay=True)
    elif rng.random() < 0.3:
        _later_payee(b, rng, c, t, device, name)


def _push_retry(b: Builder, rng: random.Random, c: Customer, day: int, index: int) -> None:
    name = "push_retry"
    # Sometimes while setting up a new device, when approvals are easy to miss. The first two
    # episodes are: a new laptop with Chrome on Windows (the most common browser), then any new
    # phone or laptop.
    fresh = index < 2 or rng.random() < 0.3
    if index == 0:
        device = Device(b.ids.new("fp"), "Chrome", "Windows", mobile=False)
    elif fresh:
        device = new_device(rng, b.ids, mobile=rng.random() < 0.5)
    else:
        device = rng.choice(c.devices)
    # The second episode is at night: approvals that keep timing out at 3 a.m.
    t = day * DAY + rng.randrange(1 * HOUR, 5 * HOUR) if index == 1 else b.active_time(rng, c, day)
    # The first two are at family or friends, in town or in another city, on their home internet
    # (push bombers' residential proxies sit there too).
    place = residential_exit(b, rng, c) if index < 2 else b.session_place(rng, c, device, t)
    # Usually one or two missed approvals; when notifications arrive late, the customer keeps
    # retrying. The first two episodes are such runs, as long as a short push burst.
    if index < 2:
        denied = rng.randint(6, 8)
    elif rng.random() < 0.3:
        denied = rng.randint(3, 5)
    else:
        denied = rng.randint(1, 2)
    for i in range(denied):
        b.login(
            rng, c, t, device, place, result="fail_mfa", auth="password+push", prompts=i + 1, lookalike=name
        )
        t += rng.randrange(15, 60)
    session, _ = b.login(rng, c, t, device, place, auth="password+push", prompts=denied + 1, lookalike=name)
    # Missed approvals do not change why the customer logged in: often to pay someone new. The
    # first two (the long runs of denials) do, minutes after getting in.
    if index < 2 or rng.random() < 0.3:
        _pay_new_payee(b, rng, c, t + rng.randrange(3, 30) * MINUTE, session, name)
    if fresh and rng.random() < 0.4:
        _later_resume(b, rng, c, session, name, soon=rng.random() < 0.5)
    if fresh:
        via = "app" if device.mobile else "web"
        b.device_event(
            t + rng.randrange(5, 60),
            c,
            "new_device_seen",
            via=via,
            device=device,
            place=place,
            lookalike=name,
        )
        c.devices.append(device)


def _vpn_geo_jump(b: Builder, rng: random.Random, c: Customer, day: int, index: int) -> None:
    name = "vpn_geo_jump"
    device = c.devices[-1]
    t = b.active_time(rng, c, day)
    for country in rng.sample(VPN_COUNTRIES, rng.randint(2, 3)):
        _session_login(b, rng, c, t, device, name, place=b.network.place(b.network.vpn, country))
        t += rng.randrange(20, 180) * MINUTE


def _device_upgrade(b: Builder, rng: random.Random, c: Customer, day: int, index: int) -> None:
    name = "device_upgrade"
    device = new_device(rng, b.ids, mobile=c.hosting_vpn is None and rng.random() < 0.5)
    if index in (0, 1, 3, 4):
        # A laptop behind the customer's own VPN, with SMS codes or a push: Chrome on Linux (the
        # first two; tenth review) or on Windows (the fourth and fifth) from a hosting provider is
        # what the phishing kits look like too.
        device = Device(b.ids.new("fp"), "Chrome", "Linux" if index < 2 else "Windows", mobile=False)
    # The password-only customer (the third) sometimes sets the new laptop up late at night.
    if index == 2 and rng.random() < 0.3:
        t = day * DAY + rng.randrange(0, 5 * HOUR)
    else:
        t = b.active_time(rng, c, day)
    place = c.hosting_vpn or (c.home if index == 2 else b.session_place(rng, c, device, t))
    via = "app" if device.mobile else "web"
    if index == 3:
        # The fourth mistypes the password once on the new laptop, where it is not saved yet, as a
        # phisher sometimes does. From its own random stream, so the episode's draws stay put.
        typo = random.Random(f"rta-world:{b.seed}:new-laptop-typo")
        b.login(
            typo,
            c,
            t - typo.randrange(10, 90),
            device,
            place,
            result="fail_password",
            auth="password",
            lookalike=name,
        )
    session, _ = b.login(rng, c, t, device, place, auth=mfa_auth(c.mfa), lookalike=name)
    b.device_event(
        t + rng.randrange(5, 60), c, "new_device_seen", via=via, device=device, place=place, lookalike=name
    )
    c.devices.append(device)
    if index == 2:
        # The password-only customer got the new laptop for something: minutes later they pay
        # someone new a larger sum instantly on it (a used car, furniture), drawn like a cash-out,
        # as a stuffing takeover cashes out from a new device (twelfth review: no genuine instant
        # transfer of 4,400-4,800 euros left an account without a second factor). From its own
        # random stream, so the episode's other random draws stay as they were (ids come from the
        # shared id stream and can change).
        pay_rng = random.Random(f"rta-world:{b.seed}:new-laptop-payment")
        paid = t + pay_rng.randrange(2, 15) * MINUTE
        payee = b.ids.new("py")
        add_payee(c, payee, paid)
        b.transaction(
            paid,
            c,
            "payee_add",
            amount_eur=None,
            payee_id=payee,
            payee_is_new=True,
            session=session,
            lookalike=name,
        )
        b.transaction(
            paid + pay_rng.randrange(2, 15) * MINUTE,
            c,
            "instant_transfer",
            amount_eur=cash_out_sum(pay_rng, b.config),
            payee_id=payee,
            session=session,
            lookalike=name,
        )
    if c.hosting_vpn is not None:
        # Self-hosted VPN users (the first, second, fourth and fifth upgrades): the session opens
        # on a hosting address, the VPN drops and the session goes on minutes later from home, or
        # from family's home internet in another city (the second and fifth), as a relayed phishing
        # session goes on from a residential proxy. The first raises the transfer limit there; the
        # second adds a payee and pays it instantly, sometimes after raising the limit too; the
        # fifth adds one.
        away = index in (1, 4)
        _later_resume(
            b,
            rng,
            c,
            session,
            name,
            soon=True,
            place=residential_exit(b, rng, c, home_city=False) if away else c.home,
            limit=index == 0 or (index == 1 and rng.random() < 0.5),
            payee=away,
            transfer="instant_transfer" if index == 1 else None,
        )
    elif rng.random() < 0.5:
        _later_resume(b, rng, c, session, name, soon=rng.random() < 0.3, payee=rng.random() < 0.4)
    if rng.random() < 0.3:
        t = t + rng.randrange(1 * DAY, 3 * DAY)
        _session_login(b, rng, c, t, device, name, place=place)
        b.device_event(
            t + rng.randrange(60, 600),
            c,
            "email_change",
            via=via,
            device=device,
            place=place,
            lookalike=name,
        )


def _contact_update(b: Builder, rng: random.Random, c: Customer, day: int, index: int) -> None:
    """A genuine change of email or phone: self-service in the app, or through support."""
    name = "contact_update"
    if index == 3:
        # The fourth: a new phone number through support, called in after work (SIM-swap calls
        # come at any hour, genuine ones too).
        t = day * DAY + rng.randrange(18 * HOUR, 21 * HOUR)
        b.support(rng, t, c, "phone_change", medium="phone", kba_passed=True, caller=c.phone, lookalike=name)
        b.device_event(t + rng.randrange(5, 90) * MINUTE, c, "phone_change", via="support", lookalike=name)
        return
    if index in (4, 5):
        # The fifth and sixth: an email change while visiting family in another city, on their home
        # internet (attackers' residential proxies also sit in the victim's country): on the web
        # from a relative's computer, or in the app on the customer's own phone.
        t = b.active_time(rng, c, day)
        place = residential_exit(b, rng, c, home_city=False)
        if index == 4:
            device = Device(b.ids.new("fp"), "Chrome", "Windows", mobile=False)  # the relative's PC
            session = _session_login(b, rng, c, t, device, name, place=place, auth=mfa_auth(c.mfa))
            b.device_event(
                t + rng.randrange(5, 60),
                c,
                "new_device_seen",
                via="web",
                device=device,
                place=place,
                lookalike=name,
            )
        else:
            device = c.phone_device
            session = _session_login(b, rng, c, t, device, name, place=place)
        b.device_event(
            t + rng.randrange(60, 600),
            c,
            "email_change",
            via="web" if index == 4 else "app",
            device=device,
            place=place,
            lookalike=name,
        )
        if rng.random() < 0.5:
            _pay_new_payee(b, rng, c, t + rng.randrange(10, 40) * MINUTE, session, name)
        return
    pinned = index < 3 or index == 6
    action = "email_change" if pinned or rng.random() < 0.6 else "phone_change"
    t = b.active_time(rng, c, day)
    if pinned or rng.random() < 0.6:
        # Self-service email changes: the first in the app at home, the second on the web at home
        # on a laptop bought this month, the third in the app on mobile data in town on a phone
        # bought this month (a SIM swapper changes the email on a new phone too), the seventh in
        # the app on mobile data in another city.
        if pinned:
            fresh = index in (1, 2)
            device = new_device(rng, b.ids, mobile=index == 2) if fresh else c.phone_device
            if index < 2:
                where = c.home
            else:
                others = [city for city in CITIES[c.home_country] if city != c.home_city]
                where = replace(b.mobile_place(c), city=c.home_city if index == 2 else rng.choice(others))
            session = _session_login(b, rng, c, t, device, name, place=where, auth=mfa_auth(c.mfa))
            if fresh:
                b.device_event(
                    t + rng.randrange(5, 60),
                    c,
                    "new_device_seen",
                    via="app" if device.mobile else "web",
                    device=device,
                    place=where,
                    lookalike=name,
                )
                c.devices.append(device)
        else:
            device = rng.choice(c.devices)
            session = _session_login(b, rng, c, t, device, name)
        place = session.place
        t += rng.randrange(60, 600)
        b.device_event(
            t, c, action, via="app" if device.mobile else "web", device=device, place=place, lookalike=name
        )
        # Moving house: a new email and a new landlord in one sitting (always in the first episode).
        if index == 0 or rng.random() < 0.2:
            _pay_new_payee(b, rng, c, t + rng.randrange(3, 40) * MINUTE, session, name, pay=True)
    else:
        medium = rng.choice(("phone", "chat", "email"))
        b.support(
            rng, t, c, action, medium=medium, kba_passed=True, caller=benign_caller(b, rng, c), lookalike=name
        )
        b.device_event(t + rng.randrange(5, 90) * MINUTE, c, action, via="support", lookalike=name)


def _fingerprint_drift(b: Builder, rng: random.Random, c: Customer, day: int, index: int) -> None:
    """A browser or app update changes the fingerprint of a device inside a running session."""
    name = "fingerprint_drift"
    old = rng.choice(c.devices)
    t = b.active_time(rng, c, day)
    session = _session_login(b, rng, c, t, old, name)
    updated = Device(b.ids.new("fp"), old.ua_family, old.os, old.mobile)
    # App and browser sessions stay signed in for days, so the update may come much later. The
    # second episode is such a long-lived session.
    long_lived = index == 1 or rng.random() < 0.5
    later_t = t + (rng.randrange(6 * HOUR, 3 * DAY) if long_lived else rng.randrange(1 * HOUR, 6 * HOUR))
    if later_t >= b.end:
        later_t = t + rng.randrange(1 * HOUR, 6 * HOUR)
    # The session often continues on another network too: home wifi to mobile data, or back.
    place = b.session_place(rng, c, old, later_t) if rng.random() < 0.5 else session.place
    later = Session(session.t, session.session_id, updated, place)
    b.device_event(
        later_t,
        c,
        "session_seen",
        via="app" if old.mobile else "web",
        session=later,
        lookalike=name,
    )
    c.devices[c.devices.index(old)] = updated
    if index == 0 or rng.random() < 0.6:
        # Business as usual in the same session after the update: a new payee, sometimes a
        # higher limit, then a first transfer. The first episode does all three.
        payee = b.ids.new("py")
        t = later_t + rng.randrange(2, 20) * MINUTE
        add_payee(c, payee, t)
        b.transaction(
            t,
            c,
            "payee_add",
            amount_eur=None,
            payee_id=payee,
            payee_is_new=True,
            session=later,
            lookalike=name,
        )
        limit = None
        if index == 0 or rng.random() < 0.4:
            t += rng.randrange(1, 10) * MINUTE
            limit = float(rng.choice(LIMITS_EUR))
            b.transaction(t, c, "limit_change", amount_eur=limit, session=later, lookalike=name)
        paid = amount(rng, 700, low=200)
        b.transaction(
            t + rng.randrange(2, 20) * MINUTE,
            c,
            "instant_transfer" if index == 0 else rng.choice(("sepa_transfer", "instant_transfer")),
            amount_eur=paid if limit is None else min(paid, limit),
            payee_id=payee,
            session=later,
            lookalike=name,
        )


# ----- assembly ----------------------------------------------------------------------------------


def generate(seed: int, config: WorldConfig | None = None, *, ring_link_prob: float = 1.0) -> WorldData:
    """Build one world. Refuses the reported seeds (see :data:`REPORTED_SEEDS`) that the tuning
    freeze record does not unlock (see :func:`check_seed`).

    ``ring_link_prob`` is the chance that a wave-2 ring campaign keeps its link to wave 1 (mule M1
    or the ring's phone FP-X; see :func:`rta.world.attacks.emit`). The main world keeps every link
    (1, the default, which gives exactly the main world's files); only the stress variants of
    :mod:`rta.world.stress` set a lower value, and the manifest then records it."""
    check_seed(seed)
    from rta.world import attacks  # local import: attacks builds on the classes above

    if not 0 <= ring_link_prob <= 1:
        raise ValueError(f"ring_link_prob must lie between 0 and 1, not {ring_link_prob!r}")
    config = config or load_config()
    b = Builder(config, seed, ring_link_prob)
    build_customers(b)
    # Day-0 snapshot: what the bank knows before the event stream starts.
    accounts = [
        {
            "account_id": c.account_id,
            "home_country": c.home_country,
            "home_city": c.home_city,
            "mfa_method": c.mfa,
            "registered_phone_hash": c.phone,
            "email_hash": c.email,
            "known_devices": [d.fp for d in c.devices],
            "payees": list(c.payees),
        }
        for c in b.customers
    ]
    episodes = choose_lookalikes(b)
    single = {customer.account_id for _, customer, _, _ in episodes}
    shared = choose_shared_lookalikes(b, single)
    plan = attacks.plan(b, avoid=single | {c.account_id for e in shared for c in e.customers})
    build_benign(b)
    build_lookalikes(b, episodes)
    build_shared_lookalikes(b, shared)
    _settle_new_devices(b)
    _larger_sums(b)
    _new_device_payees(b, accounts)
    _end_sessions_at_resets(b)
    _apply_factor_switches(b)
    _forget_lost_phones(b)
    _follow_number_changes(b)
    _drop_orphan_payments(b)
    _keep_updated_fingerprints(b)
    attacks.emit(b, plan)
    _respect_limits(b)  # attackers' transfers too: a cash-out stays within the account's limit
    return _finish(b, config, accounts, plan)


def _settle_new_devices(b: Builder) -> None:
    """A phone or laptop a customer gets during the month becomes part of their routine. From the
    day after the bank first saw it (its ``new_device_seen`` event), ``new_device_login_share`` of
    their usual logins open on it, with payments as often as in their other sessions, sometimes to
    someone new. Twelfth review: genuine large transfers came only from devices the bank knew on
    day 0, while every cash-out comes from one it did not. From its own random stream, after the
    look-alike episodes that bring the devices, so the routine traffic before stays as it was."""
    rng = random.Random(f"rta-world:{b.seed}:new-devices")
    typo_rng = random.Random(f"rta-world:{b.seed}:new-device-typos")
    share = b.config.world.benign.new_device_login_share
    customers = {c.account_id: c for c in b.customers}
    days = b.config.world.days
    seen = [
        (d.t, customers[d.account_id], d.device)
        for d in b.drafts
        if d.event_type == "new_device_seen" and d.device in customers[d.account_id].devices
    ]
    for since, c, device in seen:
        first = since // DAY + 1
        if device is None or first >= days:
            continue
        p = c.profile
        for _ in range(binomial(rng, p.logins * share * (days - first) / days)):
            t = b.active_time(rng, c, rng.randrange(first, days))
            place = b.session_place(rng, c, device, t)
            # A mistyped password first, as on any device (the password may not be saved on a new
            # one yet). From its own stream, so the rest of these sessions keep their random
            # draws; ids and the order of events at the same time can change.
            if typo_rng.random() < b.config.world.benign.typo_share:
                b.login(
                    typo_rng,
                    c,
                    t - typo_rng.randrange(10, 90),
                    device,
                    place,
                    result="fail_password",
                    auth="password",
                )
            session, _ = b.login(rng, c, t, device, place)
            if rng.random() >= min(1.0, (p.transfers + p.new_payees) / p.logins):
                continue
            t += rng.randrange(MINUTE, 15 * MINUTE)
            if rng.random() < p.new_payees / (p.transfers + p.new_payees):
                payee = b.ids.new("py")
                b.transaction(
                    t, c, "payee_add", amount_eur=None, payee_id=payee, payee_is_new=True, session=session
                )
                add_payee(c, payee, t)
                t += rng.randrange(MINUTE, 20 * MINUTE)
            else:
                payee = pick_payee(rng, c, t)
            b.transaction(
                t,
                c,
                "instant_transfer" if rng.random() < 0.35 else "sepa_transfer",
                amount_eur=amount(rng, p.transfer_eur),
                payee_id=payee,
                session=session,
            )


def _larger_sums(b: Builder) -> None:
    """Some genuine payments are a larger sum (a deposit, a car, a tradesperson's bill, savings),
    whatever the device, place or hour of the session: a payment to a payee added during the month
    with probability ``new_payee_large_share``, any other with ``large_payment_share``. A larger
    sum to a payee added during the month is drawn like a cash-out (:func:`cash_out_sum`), one to a
    day-0 payee as for the larger transfers in build_benign. Twelfth review: no genuine instant
    transfer of 4,000-4,800 euros went to a payee missing from the day-0 snapshot from a device
    missing from it, or of 4,400-4,800 euros left an account without a second factor, while
    cash-outs do. From its own random stream, one draw of each per payment, so every other draw
    stays as it was."""
    rng = random.Random(f"rta-world:{b.seed}:larger-sums")
    benign = b.config.world.benign
    customers = {c.account_id: c for c in b.customers}
    for d in b.drafts:
        if d.is_attack or d.event_type not in ("sepa_transfer", "instant_transfer"):
            continue
        new = d.payload["payee_id"] in customers[d.account_id].payee_since
        large = rng.random() < (benign.new_payee_large_share if new else benign.large_payment_share)
        eur = cash_out_sum(rng, b.config) if new else larger_sum(rng, benign.large_transfer_eur)
        if large:
            d.payload["amount_eur"] = eur


def _new_device_payees(b: Builder, accounts: list[dict[str, Any]]) -> None:
    """In some genuine sessions on a phone or laptop the bank did not know on day 0 (one bought
    this month, or a browser or app whose update changed its fingerprint), the customer adds
    someone new and pays them a larger sum drawn like a cash-out (:func:`cash_out_sum`): usually
    instantly, sometimes in two parts within the hour, as cash-outs often come. A share
    ``new_device_payee_share`` of such sessions does, by the account's second factor on day 0.

    Thirteenth review: cash-outs always go from a device and to a payee both missing from the day-0
    snapshot, and genuine transfers of that kind were far fewer than cash-outs, so in narrow bands
    (an instant transfer of 2,900-2,999.99 euros, 40 attack events pooled over seeds 0-1 and
    100-159) none was genuine. Every second factor needs its own: credential stuffing cashes out
    only from password-only accounts, so a password-only customer's share is the highest.

    Sessions of look-alike episodes keep their own story. From its own random stream, after the
    routine traffic and the episodes, so their draws stay as they were."""
    rng = random.Random(f"rta-world:{b.seed}:new-device-payees")
    shares = b.config.world.benign.new_device_payee_share
    day0 = {a["account_id"]: (frozenset(a["known_devices"]), a["mfa_method"]) for a in accounts}
    customers = {c.account_id: c for c in b.customers}
    sessions = [
        d
        for d in b.drafts
        if d.channel == "login"
        and d.lookalike is None
        and not d.is_attack
        and d.payload["result"] == "success"
        and d.device is not None
        and d.session_id is not None
        and d.device.fp not in day0[d.account_id][0]
    ]
    for login in sessions:
        if rng.random() >= shares[day0[login.account_id][1]]:
            continue
        c = customers[login.account_id]
        session = Session(login.t, login.session_id, login.device, login.place)
        t = login.t + rng.randrange(1, 15) * MINUTE
        payee = b.ids.new("py")
        add_payee(c, payee, t)
        b.transaction(t, c, "payee_add", amount_eur=None, payee_id=payee, payee_is_new=True, session=session)
        t += rng.randrange(2, 15) * MINUTE
        for part in range(2 if rng.random() < 0.5 else 1):
            if part:
                t += rng.randrange(5, 40) * MINUTE
            b.transaction(
                t,
                c,
                "instant_transfer" if rng.random() < 0.8 else "sepa_transfer",
                amount_eur=cash_out_sum(rng, b.config),
                payee_id=payee,
                session=session,
            )


def _end_sessions_at_resets(b: Builder) -> None:
    """A genuine password reset or change ends the account's other open sessions: nothing more
    happens in a session opened before it (a change made inside a session keeps that session)."""
    opened: dict[str, int] = {}
    resets: dict[str, list[tuple[int, str | None]]] = {}
    for d in b.drafts:
        if d.session_id is not None:
            opened[d.session_id] = min(opened.get(d.session_id, d.t), d.t)
        if d.channel == "device" and d.payload.get("action") in ("password_reset", "password_change"):
            resets.setdefault(d.account_id, []).append((d.t, d.session_id))

    def ended(d: Draft) -> bool:
        return d.session_id is not None and any(
            session != d.session_id and opened[d.session_id] < t <= d.t
            for t, session in resets.get(d.account_id, ())
        )

    b.drafts = [d for d in b.drafts if not ended(d)]


def _drop_orphan_payments(b: Builder) -> None:
    """A payee added in a session that was removed afterwards (a password reset ended it, a lost
    phone never opened it) was never added: later payments to it, in other sessions, go too, and
    it no longer counts as added during the month (fifteenth review). Every other payment keeps
    a payee the account had on day 0 or added earlier."""
    added: dict[tuple[str, str], int] = {}
    for d in b.drafts:
        if d.event_type == "payee_add":
            key = (d.account_id, d.payload["payee_id"])
            added[key] = min(added.get(key, d.t), d.t)
    customers = {c.account_id: c for c in b.customers}

    def orphan(d: Draft) -> bool:
        payee = d.payload.get("payee_id") if d.channel == "transaction" else None
        if payee is None or d.event_type == "payee_add" or payee not in customers[d.account_id].payee_since:
            return False
        since = added.get((d.account_id, payee))
        return since is None or since > d.t

    b.drafts = [d for d in b.drafts if not orphan(d)]
    for c in b.customers:
        c.payee_since = {p: t for p, t in c.payee_since.items() if (c.account_id, p) in added}


def _carry_updates(resumed: list[Session], updates: list[tuple[Draft, bool]]) -> list[Session]:
    """Resumes are drawn in no particular order, so a resume drawn before an update but later in
    time would go back to the fingerprint the session started with. An updated fingerprint lasts
    for the rest of the session (sixteenth review): in time order, a resume that is not itself
    an update carries the session's latest fingerprint, in its login and in what follows it."""
    order = sorted(range(len(resumed)), key=lambda i: (resumed[i].t, i))
    latest: dict[str, Device] = {}
    carried = list(resumed)
    for i in order:
        session, (draft, updated) = resumed[i], updates[i]
        if not updated and session.session_id in latest:
            device = latest[session.session_id]
            carried[i] = Session(session.t, session.session_id, device, session.place)
            draft.device = device
        latest[session.session_id] = carried[i].device
    return carried


def _forget_lost_phones(b: Builder) -> None:
    """Routine traffic is built before the look-alike episodes, so a customer could still log in,
    or pay, from a phone they have reported lost (eighteenth review: seed 338's C0045 logged in
    from it minutes after the call). From the call on, nothing genuine happens on that phone: not
    in a session it opened, whatever fingerprint a resume of that session carries after an app
    update (nineteenth review: seed 100's C0125), and not on the phone itself."""
    lost = {(account, fp): called for account, fp, called in b.lost_phones}
    opened_on: dict[str, str] = {}
    for d in sorted(b.drafts, key=lambda d: (d.t, d.tiebreak)):
        if not d.is_attack and d.session_id is not None and d.device is not None:
            opened_on.setdefault(d.session_id, d.device.fp)

    def on_lost_phone(d: Draft) -> bool:
        if d.is_attack:
            return False
        fps = {d.device.fp} if d.device is not None else set()
        if d.session_id in opened_on:
            fps.add(opened_on[d.session_id])
        return any(d.t >= lost.get((d.account_id, fp), b.end + 1) for fp in fps)

    b.drafts = [d for d in b.drafts if not on_lost_phone(d)]


def _follow_number_changes(b: Builder) -> None:
    """Routine support calls are drawn before the look-alike episodes, so a call from the number
    registered on day 0 could follow a genuine number change (eighteenth review: seed 103's C0135).
    A genuine call from a number the account has since replaced comes from the current one."""
    changes: dict[str, list[tuple[int, str, str]]] = {}
    for d in b.drafts:
        if not d.is_attack and d.event_type == "phone_change":
            changes.setdefault(d.account_id, []).append(
                (d.t, d.payload["old_value_hash"], d.payload["new_value_hash"])
            )
    for d in b.drafts:
        caller = d.payload.get("caller_number_hash") if d.event_type == "support_contact" else None
        if d.is_attack or d.lookalike is not None or caller is None:
            continue
        for t, old, new in sorted(changes.get(d.account_id, ())):
            if t < d.t and caller == old:
                caller = new
        d.payload["caller_number_hash"] = caller


def _keep_updated_fingerprints(b: Builder) -> None:
    """An updated fingerprint lasts for the rest of the session. Resumes, and the payments and
    checks made in them, are drawn in no particular order, so an event after an update could
    still carry a fingerprint the session used before it (sixteenth and seventeenth reviews). In
    time order, a genuine event in a session that goes back to such a fingerprint carries the
    session's latest one instead. A fingerprint the session has not used yet (an update, or a
    change seen mid-session) stays as it is and becomes the latest. _carry_updates already does
    this for routine resumes while they are drawn, as later steps read their sessions' devices;
    this catches what is left, in every session, once all genuine traffic is built."""
    latest: dict[str, Device] = {}
    used: dict[str, set[str]] = {}
    for d in sorted(b.drafts, key=lambda d: (d.t, d.tiebreak)):
        if d.is_attack or d.session_id is None or d.device is None:
            continue
        if d.event_type == "login" and d.payload["result"] != "success":
            continue
        seen = used.setdefault(d.session_id, set())
        current = latest.get(d.session_id)
        if current is not None and d.device.fp != current.fp and d.device.fp in seen:
            d.device = current
            continue
        latest[d.session_id] = d.device
        seen.add(d.device.fp)


def _switch_to_push(b: Builder, c: Customer, t: int) -> None:
    """Support enrolled the push app: from ``t`` on the customer approves logins with a push, from
    whatever they used before (SMS codes, a passkey or the password alone). Their later routine
    logins are rewritten by _apply_factor_switches."""
    if c.mfa != "push":
        c.mfa = "push"
        b.factor_switches[c.account_id] = (t, "push")


def _apply_factor_switches(b: Builder) -> None:
    """After a customer switches second factor, their later logins use the new one, and while a
    lost phone is being replaced no push or passkey login succeeds (the sessions it would have
    opened do not happen). Routine traffic is built before the look-alike episodes, so it is
    rewritten here."""
    lost: set[str] = set()
    for d in b.drafts:
        gap = b.factor_gaps.get(d.account_id)
        if (
            gap is not None
            and d.lookalike is None
            and d.channel == "login"
            and d.payload["auth_method"] in ("password+push", "passkey")
            and gap[0] <= d.t <= gap[1]
            and d.session_id is not None
        ):
            lost.add(d.session_id)
    if lost:
        b.drafts = [d for d in b.drafts if d.session_id not in lost]
    for d in b.drafts:
        switch = b.factor_switches.get(d.account_id)
        if switch is None or d.channel != "login" or d.t <= switch[0]:
            continue
        if d.payload["auth_method"] in ("password+sms", "password+push", "passkey"):
            d.payload["auth_method"] = mfa_auth(switch[1])
            if d.payload["auth_method"] == "password+push":
                d.payload["mfa_prompts_count"] = max(1, d.payload["mfa_prompts_count"])


def _respect_limits(b: Builder) -> None:
    """No transfer exceeds the transfer limit last set on the account (by the customer or, before a
    cash-out, by the attacker). Limits are at least 2,000 euros, so no campaign loses its
    completing transfer."""
    limits: dict[str, float] = {}
    for d in sorted(b.drafts, key=lambda d: (d.t, d.tiebreak)):
        if d.event_type == "limit_change":
            limits[d.account_id] = d.payload["amount_eur"]
        elif d.event_type in ("sepa_transfer", "instant_transfer") and d.account_id in limits:
            d.payload["amount_eur"] = min(d.payload["amount_eur"], limits[d.account_id])


def _finish(b: Builder, config: WorldConfig, accounts: list[dict[str, Any]], plan: Any) -> WorldData:
    from rta.world import attacks

    drafts = sorted(b.drafts, key=lambda d: (d.t, d.tiebreak))
    start = config.world.start
    events: list[dict[str, Any]] = []
    labels: list[dict[str, Any]] = []
    fails: dict[str, list[int]] = {}
    for index, d in enumerate(drafts, start=1):
        event_id = f"ev-{index:05d}"
        if d.channel == "login":
            recent = [t for t in fails.get(d.account_id, []) if d.t - t < HOUR]
            d.payload["failed_attempts_last_hour"] = len(recent)
            if d.payload["result"] != "success":
                fails.setdefault(d.account_id, []).append(d.t)
        place, device = d.place, d.device
        country, city = d.geo_override or ((place.country, place.city) if place else (None, None))
        events.append(
            {
                "event_id": event_id,
                "ts": (start + timedelta(seconds=d.t)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "channel": d.channel,
                "event_type": d.event_type,
                "account_id": d.account_id,
                "session_id": d.session_id,
                "device_fp": device.fp if device else None,
                "ip": place.ip if place else None,
                "asn": place.asn if place else None,
                "asn_type": place.asn_type if place else None,
                "geo_country": country,
                "geo_city": city,
                "ua_family": device.ua_family if device else None,
                "os": device.os if device else None,
                "payload": d.payload,
            }
        )
        labels.append(
            {
                "event_id": event_id,
                "is_attack": d.is_attack,
                "campaign_id": d.campaign_id,
                "playbook": d.playbook,
                "wave": d.wave,
                "step_idx": d.step_idx,
                "is_completion_event": False,
                "ring_id": d.ring_id,
                "benign_lookalike_type": d.lookalike,
            }
        )
    campaigns = attacks.ground_truth(b, plan, drafts, events, labels)
    manifest = _manifest(b, config, accounts, events, labels, campaigns)
    return WorldData(b.seed, accounts, events, labels, campaigns, manifest, config)


def write_world(world: WorldData, directory: Path) -> list[Path]:
    """Write the five files of one world. ``labels`` and ``campaigns`` are ground truth:
    detectors read only ``accounts.jsonl`` and ``events.jsonl``."""
    directory.mkdir(parents=True, exist_ok=True)
    files = {
        "accounts.jsonl": dumps_jsonl(world.accounts),
        "events.jsonl": dumps_jsonl(world.events),
        "labels.jsonl": dumps_jsonl(world.labels),
        "campaigns.json": dumps_json(world.campaigns),
        "manifest.json": dumps_json(world.manifest),
    }
    paths = []
    for name, data in files.items():
        path = directory / name
        path.write_bytes(data)
        paths.append(path)
    return paths


def dumps_jsonl(rows: list[dict[str, Any]]) -> bytes:
    return "".join(json.dumps(row, separators=(",", ":"), ensure_ascii=True) + "\n" for row in rows).encode()


def dumps_json(value: Any) -> bytes:
    return (json.dumps(value, indent=2, ensure_ascii=True) + "\n").encode()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _manifest(
    b: Builder,
    config: WorldConfig,
    accounts: list[dict[str, Any]],
    events: list[dict[str, Any]],
    labels: list[dict[str, Any]],
    campaigns: list[dict[str, Any]],
) -> dict[str, Any]:
    channels: dict[str, int] = {}
    for event in events:
        channels[event["channel"]] = channels.get(event["channel"], 0) + 1
    manifest = {
        "generator_version": GENERATOR_VERSION,
        "seed": b.seed,
        "config_sha256": _sha(config.model_dump_json().encode()),
        "start": config.world.start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "days": config.world.days,
        "customers": len(accounts),
        "events": len(events),
        "events_by_channel": dict(sorted(channels.items())),
        "attack_events": sum(1 for label in labels if label["is_attack"]),
        "campaigns": len(campaigns),
        "sha256": {
            "accounts.jsonl": _sha(dumps_jsonl(accounts)),
            "events.jsonl": _sha(dumps_jsonl(events)),
            "labels.jsonl": _sha(dumps_jsonl(labels)),
            "campaigns.json": _sha(dumps_json(campaigns)),
        },
    }
    if b.ring_link_prob != 1:  # only a stress variant's world; the main world's manifest has no key
        manifest["ring_link_prob"] = b.ring_link_prob
    return manifest
