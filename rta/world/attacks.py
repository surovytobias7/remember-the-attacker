"""Attack campaigns: crews, infrastructure reuse across waves, playbooks and ground truth.

Three crews attack the bank:

* ``harbor`` runs social engineering (A4 SIM swap, A5 help-desk reset) with one spoofed caller
  number, a favourite support script per intent, an Android device and its own mule account;
* ``static`` runs credential attacks (A1 stuffing, A2 phishing proxy) from a rented server with a
  Linux browser and its own mule account;
* ``nova`` runs the held-out wave 3 with fresh infrastructure for every campaign.

Ring campaigns cash out to a shared mule pool. Both wave-1 members pay mule M1 from the ring's
device FP-X. In wave 2 the first member pays M1, the second introduces M2 and therefore keeps
FP-X, and later members pay either; a member paying M1 reuses FP-X with ``reuse_prob``. So every
ring member stays linked to wave 1 through at least one exact indicator. For the crews, each
piece of wave-1 infrastructure is reused in wave 2 with probability ``reuse_prob``.

The stress variants (``rta.world.stress``, docs/stress-worlds.md) can break the ring's link: with
``ring_link_prob`` below 1 a wave-2 ring campaign keeps it only with that probability, drawn from a
stream of its own. A campaign whose link breaks makes every draw the linked campaign would make,
then pays a fresh mule and works from a fresh phone whose identifiers come from another stream of
its own. So only its mule and device differ: every other event, identifier and time of the world
stays as it is, and the main world (``ring_link_prob`` 1) is unchanged.

Residential-proxy exits sit in the victim's own country and ISP, like real residential proxies.
A campaign draws its own (a hand-made session keeps one throughout) and none is carried over to
another campaign, so an IP or ISP seen in one campaign says little about the next. They are not
recorded as indicators.

A campaign is complete at its first irreversible harm: a transfer of at least
``completion_threshold_eur`` to an attacker payee, or the lockout point where a credential
(password or second factor) has been reset and both recovery channels (phone and email) have
been changed. This follows the A4 playbook in the research spec (section 7), where the SIM swap
completes at the email change; section 1's shorter rule ("email or phone changed and password
reset") would leave the owner a working recovery channel.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from rta.world.config import PLAYBOOK_REACH_HOURS
from rta.world.generator import (
    DAY,
    HOUR,
    LIMITS_EUR,
    MINUTE,
    Builder,
    Customer,
    Draft,
    Session,
    cash_out_sum,
    mfa_auth,
    residential_exit,
    small_online_sum,
)
from rta.world.infra import HOSTING_COUNTRIES, Device, Ids, Place
from rta.world.transcripts import TRANSCRIPTS

RING_ID = "R1"
CREDENTIAL_ACTIONS = ("password_reset", "password_change", "mfa_enroll", "mfa_remove")
CONTACT_ACTIONS = ("phone_change", "email_change")
TRANSFERS = ("sepa_transfer", "instant_transfer")

# Step-up factors the attacker controls (research spec, "Simulated step-up outcomes"). The phishing
# proxy (A2) relays whatever the victim uses: SMS codes it can keep relaying, but a push victim's
# login approval is a one-off, so a later push step-up reaches the real customer (see
# attacker_factors()).
ATTACKER_FACTORS: dict[str, tuple[str, ...]] = {
    "A1": (),
    "A2": ("sms_otp",),
    "A2-reordered": ("sms_otp",),
    "A3": ("authenticated_session",),
    "A4": ("sms_otp",),
    "A5": ("push",),
    "A5-slow": ("push",),
    "A6": (),
}

# Which customers each playbook can target: stuffing gets in only without a second factor, the
# phishing proxy relays SMS codes or push approvals, SIM swap needs SMS codes, MFA fatigue needs push.
VICTIM_MFA: dict[str, tuple[str, ...]] = {
    "A1": ("none",),
    "A2": ("sms", "push"),
    "A2-reordered": ("sms", "push"),
    "A4": ("sms",),
    "A6": ("push",),
}

# Templates for wave-3 devices: desktop browsers, and a phone where the playbook enrols an
# authenticator.
NOVA_DEVICE = Device("", "Chrome", "Windows", mobile=False)
NOVA_PHONE = Device("", "BankApp-Android", "Android", mobile=True)

INDICATOR_KINDS = ("payee_ids", "device_fps", "ips", "caller_numbers", "scripts")


@dataclass
class Campaign:
    campaign_id: str
    playbook: str
    crew: str
    wave: int
    ring: bool
    victim: Customer
    start: int
    ring_slot: int = 0  # order among the ring campaigns of the same wave
    stuffing_targets: list[Customer] = field(default_factory=list)
    stuffing_events: int = 0
    drafts: list[Draft] = field(default_factory=list)
    indicators: dict[str, list[str]] = field(default_factory=lambda: {kind: [] for kind in INDICATOR_KINDS})
    step: int = 0
    frozen_at: int | None = None  # when the bank froze the victim's online banking, if it did


@dataclass
class Plan:
    campaigns: list[Campaign]
    confirmed: list[str]


@dataclass
class Kit:
    """A crew's standing infrastructure, created at its first wave-1 use."""

    device: Device
    mule: str
    caller: str | None = None
    hosting: Place | None = None
    scripts: dict[str, int] = field(default_factory=dict)


# ----- planning ----------------------------------------------------------------------------------


def plan(b: Builder, avoid: set[str] | frozenset[str] = frozenset()) -> Plan:
    """Victims, days and stuffing targets of every campaign. ``avoid`` holds the customers of the
    benign look-alike episodes: they are never victims or stuffing targets, so every campaign has
    one clear story.

    Each wave is planned in turn from its own random streams, so nothing in an earlier wave (its
    victims, its stuffing targets, which campaigns get confirmed) depends on a later wave's plan.
    """
    attacks = b.config.attacks
    used: set[str] = set(avoid)
    campaigns: list[Campaign] = []
    # Campaigns that can target only one second-factor kind draw on the fixed reserve
    # (attacks.victim_reserve); a campaign that can target several kinds leaves those customers
    # alone while it has a choice. Only the fixed reserve and earlier waves count, never later ones.
    reserve = attacks.victim_reserve
    exclusive_taken: dict[str, int] = {}

    def protected(kind: str) -> bool:
        free = sum(1 for c in b.customers if c.account_id not in used and c.mfa == kind)
        return free <= reserve.get(kind, 0) - exclusive_taken.get(kind, 0)

    for wave in attacks.waves:
        rng = random.Random(f"rta-world:{b.seed}:plan:wave-{wave.wave}")
        first, last = wave.days
        wave_campaigns: list[Campaign] = []
        for number, spec in enumerate(wave.campaigns, start=1):
            allowed = VICTIM_MFA.get(spec.playbook)
            pool = [
                c for c in b.customers if c.account_id not in used and (allowed is None or c.mfa in allowed)
            ]
            if not pool:
                raise ValueError(f"no customer left for {spec.playbook} in wave {wave.wave}")
            if allowed is None or len(allowed) > 1:
                pool = [c for c in pool if not protected(c.mfa)] or pool
            victim = rng.choice(pool)
            used.add(victim.account_id)
            if allowed is not None and len(allowed) == 1:
                exclusive_taken[allowed[0]] = exclusive_taken.get(allowed[0], 0) + 1
            latest = last - 5 if spec.playbook == "A5-slow" else last  # the slow variant takes ~5 days
            # A stolen cookie needs a session at least a day old that the wave itself may create.
            earliest = first + 1 if spec.playbook == "A3" else first
            day = rng.randint(earliest, max(earliest, latest))
            if spec.playbook == "A6":
                hour = rng.randrange(1, 5)  # push bombing at night, hoping for a sleepy approval
            elif spec.playbook == "A1":
                hour = rng.randrange(0, 24)
            else:
                hour = rng.randrange(8, 19)
            wave_campaigns.append(
                Campaign(
                    campaign_id=f"W{wave.wave}-{number:02d}",
                    playbook=spec.playbook,
                    crew=spec.crew,
                    wave=wave.wave,
                    ring=spec.ring,
                    victim=victim,
                    start=day * DAY + hour * HOUR + rng.randrange(HOUR),
                )
            )
        # Stuffing bots spray a bought credential list: any account not yet taken over may be on
        # it, including one a later wave targets (a realistic precursor, not a plan leak).
        stuffing_rng = random.Random(f"rta-world:{b.seed}:stuffing:wave-{wave.wave}")
        for campaign in (c for c in wave_campaigns if c.playbook == "A1"):
            others = [c for c in b.customers if c.account_id not in used]
            share = attacks.stuffing_accounts_per_campaign
            campaign.stuffing_targets = stuffing_rng.sample(others, min(share, len(others)))
            campaign.stuffing_events = attacks.stuffing_events_per_campaign
        campaigns.extend(wave_campaigns)

    wave1 = [c.campaign_id for c in campaigns if c.wave == 1]
    confirmed_rng = random.Random(f"rta-world:{b.seed}:confirmed")
    confirmed = sorted(confirmed_rng.sample(wave1, attacks.confirmed_in_wave1))
    return Plan(campaigns, confirmed)


def wave_start(b: Builder, wave: int) -> int:
    """The first second of ``wave``."""
    return next(w.days[0] for w in b.config.attacks.waves if w.wave == wave) * DAY


# ----- emitting ----------------------------------------------------------------------------------


class Run:
    """Emits one campaign's events and records the infrastructure it touches."""

    def __init__(
        self,
        b: Builder,
        campaign: Campaign,
        kits: dict[str, Kit],
        ring_kit: Kit,
        mules: list[str],
        broken_ids: Ids | None = None,
    ):
        self.b, self.c, self.v = b, campaign, campaign.victim
        self.rng = b.attack_rng
        self.kit = kits.get(campaign.crew)
        self.ring_kit = ring_kit
        self.ring_mules = mules
        # Set for a ring campaign whose link to wave 1 broke (emit): its fresh mule and phone take
        # identifiers from this stream, so the world's other identifiers stay as they are.
        self.broken_ids = broken_ids
        self._device: Device | None = None
        self._mule: str | None = None
        self._linked_mule: str | None = None  # the ring mule the campaign pays if its link holds
        self._agents: list[str] = []

    # infrastructure: wave 1 uses the crew's kit, wave 2 reuses each piece with reuse_prob,
    # wave 3 (crew nova) is always fresh.
    def _reuse(self) -> bool:
        if self.c.wave == 1:
            return True
        if self.c.wave == 2:
            return self.rng.random() < self.b.config.attacks.reuse_prob
        return False

    def device(self) -> Device:
        if self._device is None:
            base = self.ring_kit if self.c.ring else self.kit
            ring = self.c.ring and self.c.wave < 3
            if ring:
                self.mule()  # the ring mule, chosen before the device as always; sets _linked_mule
            if ring and (self.c.wave == 1 or self._linked_mule != self.ring_mules[0]):
                self._device = self.ring_kit.device  # the link that a new mule cannot provide
            elif base is not None and self._reuse():
                self._device = base.device
            else:
                nova = NOVA_PHONE if self.c.playbook == "A5-slow" else NOVA_DEVICE
                template = base.device if base is not None else nova
                self._device = Device(self.b.ids.new("fp"), template.ua_family, template.os, template.mobile)
            if self.broken_ids is not None:
                # The link broke: the draws above were the linked campaign's, the phone is fresh.
                phone = self.ring_kit.device
                self._device = Device(self.broken_ids.new("fp"), phone.ua_family, phone.os, phone.mobile)
            self._note("device_fps", self._device.fp)
        return self._device

    def mule(self) -> str:
        if self._mule is None:
            if self.c.ring and self.c.wave < 3:
                slot = self.c.ring_slot if self.c.wave == 2 else 0
                self._linked_mule = (
                    self.ring_mules[slot] if slot < len(self.ring_mules) else self.rng.choice(self.ring_mules)
                )
                # A campaign whose link broke pays a fresh mule instead (after the same draws).
                self._mule = self._linked_mule if self.broken_ids is None else self.broken_ids.new("py")
            elif self.kit is not None and self._reuse():
                self._mule = self.kit.mule
            else:
                self._mule = self.b.ids.new("py")
            self._note("payee_ids", self._mule)
        return self._mule

    def caller(self) -> str:
        value = self.kit.caller if self.kit and self.kit.caller and self._reuse() else self.b.ids.new("ph")
        self._note("caller_numbers", value)
        return value

    def script(self, intent: str) -> int:
        if self.kit and intent in self.kit.scripts and self._reuse():
            index = self.kit.scripts[intent]
        else:
            index = self.rng.randrange(len(TRANSCRIPTS[intent]))
        self._note("scripts", f"{intent}:{index}")
        return index

    def hosting(self) -> Place:
        if self.kit and self.kit.hosting and self._reuse():
            place = self.kit.hosting
        else:
            net = self.b.network
            place = net.place(self.rng.choice(net.hosting), self.rng.choice(HOSTING_COUNTRIES))
        self._note("ips", place.ip)
        return place

    def proxy(self) -> Place:
        """A residential-proxy exit in the victim's own country and ISP; fresh every time. Proxy
        services sell exits by city, so it is usually the victim's own city."""
        return residential_exit(self.b, self.rng, self.v)

    def handset(self) -> Place:
        """Where a phone-based attacker connects: a home-ISP proxy or a mobile network in the
        victim's country, the same two kinds of network genuine phone owners use."""
        if self.rng.random() < 0.5:
            return self.proxy()
        net = self.b.network
        carrier = self.rng.choice(net.mobile)
        return net.place(carrier, self.v.home_country, net.address(carrier, self.rng.randrange(1, 40)))

    def _note(self, kind: str, value: str) -> None:
        if value not in self.c.indicators[kind]:
            self.c.indicators[kind].append(value)

    # events
    def tag(self, draft: Draft) -> Draft:
        draft.campaign_id = self.c.campaign_id
        draft.playbook = self.c.playbook
        draft.wave = self.c.wave
        draft.ring_id = RING_ID if self.c.ring else None
        draft.step_idx = self.c.step
        self.c.step += 1
        self.c.drafts.append(draft)
        return draft

    def login(self, t: int, device: Device, place: Place, **kw: Any) -> Session:
        session, draft = self.b.login(self.rng, self.v, self.at(t), device, place, record=False, **kw)
        self.tag(draft)
        return session

    def device_event(self, t: int, action: str, **kw: Any) -> None:
        self.tag(self.b.device_event(self.at(t), self.v, action, **kw))

    def payee_add(self, t: int, session: Session) -> None:
        self.tag(
            self.b.transaction(
                self.at(t),
                self.v,
                "payee_add",
                amount_eur=None,
                payee_id=self.mule(),
                payee_is_new=True,
                session=session,
            )
        )

    def transfer(
        self, t: int, session: Session, eur: float | None = None, kind: str = "instant_transfer"
    ) -> None:
        if eur is None:
            # A cash-out, drawn by the sampler genuine payments to someone new share: never below
            # the completion threshold, so every campaign that cashes out completes (the config
            # keeps the threshold within the lowest transfer limit, and _respect_limits clamps no
            # transfer below that).
            eur = cash_out_sum(self.rng, self.b.config)
        self.tag(
            self.b.transaction(
                self.at(t), self.v, kind, amount_eur=eur, payee_id=self.mule(), session=session
            )
        )

    def limit_change(self, t: int, session: Session) -> None:
        self.tag(
            self.b.transaction(
                self.at(t),
                self.v,
                "limit_change",
                amount_eur=float(self.rng.choice(LIMITS_EUR)),
                session=session,
            )
        )

    def call(self, t: int, intent: str) -> None:
        self.tag(
            self.b.support(
                self.rng,
                self.at(t),
                self.v,
                intent,
                medium="phone",
                kba_passed=True,
                caller=self.caller(),
                script=self.script(intent),
                agent=self.agent(),
            )
        )

    def chat(self, t: int, intent: str) -> None:
        self.tag(
            self.b.support(
                self.rng,
                self.at(t),
                self.v,
                intent,
                medium="chat",
                kba_passed=None,
                caller=None,
                agent=self.agent(),
            )
        )

    def agent(self) -> str:
        """A support agent this campaign has not talked to yet: social engineers retry with
        someone new rather than with the agent who already heard the story."""
        fresh = [a for a in self.b.agents if a not in self._agents]
        chosen = self.rng.choice(fresh or list(self.b.agents))
        self._agents.append(chosen)
        return chosen

    def at(self, t: int) -> int:
        """Attack steps never get squeezed onto the world's last second: that would reorder them.
        The config check keeps every campaign inside the world with PLAYBOOK_REACH_HOURS, so a step
        beyond that reach means the playbook changed and the table must follow."""
        reach = self.c.start // DAY * DAY + PLAYBOOK_REACH_HOURS[self.c.playbook] * HOUR
        if t >= reach:
            raise AssertionError(
                f"campaign {self.c.campaign_id} ({self.c.playbook}) runs past its PLAYBOOK_REACH_HOURS; "
                "update the table in rta.world.config"
            )
        if not 0 <= t < self.b.end:
            raise ValueError(
                f"campaign {self.c.campaign_id} runs past the end of the world; move its wave earlier"
            )
        return t

    def minutes(self, low: int, high: int) -> int:
        return self.rng.randrange(low * MINUTE, high * MINUTE)


def _via(device: Device) -> str:
    return "app" if device.mobile else "web"


def _a1(r: Run) -> None:
    rng, t = r.rng, r.c.start
    # The bots try the passwords the list has for the victim; once one works, the attacker comes
    # back by hand, hours later.
    for _ in range(rng.randint(1, 3)):
        r.login(t, _stuffing_device(r.b), r.proxy(), result="fail_password", auth="password")
        t += r.minutes(2, 20)
    t += r.minutes(60, 300)
    device, place = r.device(), r.proxy()
    session = r.login(t, device, place, auth="password")
    r.device_event(t + rng.randrange(5, 60), "new_device_seen", via=_via(device), device=device, place=place)
    t += r.minutes(2, 20)
    # Card testing at an online shop: a few euros, no session, like any card purchase.
    test = r.b.transaction(
        r.at(t),
        r.v,
        "card_purchase",
        amount_eur=small_online_sum(rng),
        merchant="online_retail",
        country=r.v.home_country,
    )
    test.geo_override = (r.v.home_country, r.v.home_city)
    r.tag(test)
    t += r.minutes(5, 30)
    r.payee_add(t, session)
    t += r.minutes(2, 15)
    r.transfer(t, session)
    r.transfer(t + r.minutes(5, 30), session)


def _a2(r: Run, reordered: bool = False) -> None:
    rng, t = r.rng, r.c.start
    device, relay = r.device(), r.hosting()
    session = r.login(t, device, relay, auth=mfa_auth(r.v.mfa))
    r.device_event(t + rng.randrange(5, 40), "new_device_seen", via=_via(device), device=device, place=relay)
    t += r.minutes(5, 60)
    exit_place = r.proxy()
    r.login(t, device, exit_place, auth="session_cookie", session=session)
    reused = Session(t, session.session_id, device, exit_place)
    if reordered:
        t += r.minutes(2, 10)
        r.payee_add(t, reused)
        t += r.minutes(2, 10)
        r.transfer(t, reused, eur=rng.randrange(10_000, 40_000) / 100)
        t += r.minutes(5, 30)
        r.device_event(t, "email_change", via=_via(device), device=device, place=exit_place)
        t += r.minutes(5, 30)
        r.transfer(t, reused)
        return
    if rng.random() < 0.5:
        t += r.minutes(1, 10)
        r.limit_change(t, reused)
    t += r.minutes(2, 15)
    r.payee_add(t, reused)
    t += r.minutes(2, 20)
    r.transfer(t, reused, kind=rng.choice(("sepa_transfer", "instant_transfer")))
    if rng.random() < 0.6:
        r.transfer(t + r.minutes(5, 40), reused)


def _a3(r: Run) -> None:
    rng, t = r.rng, r.c.start
    # Infostealers take browser cookies, so a laptop session is the usual target.
    earlier = [s for s in r.v.sessions if s.t < t - HOUR]
    earlier = [s for s in earlier if not s.device.mobile] or earlier
    if earlier:
        stolen = earlier[-1]
    else:
        # The victim had no session yet: add an ordinary login a few days earlier (benign), but
        # inside the wave, so that nothing before the wave depends on its plan. The plan starts
        # A3 at least a day into its wave.
        when = max(wave_start(r.b, r.c.wave), t - rng.randrange(1 * DAY, 3 * DAY))
        device = r.v.phone_device
        stolen, _ = r.b.login(rng, r.v, when, device, r.b.session_place(rng, r.v, device, when))
    # Same app and browser string, different fingerprint, new network: a replayed cookie.
    victim = stolen.device
    device = Device(r.b.ids.new("fp"), victim.ua_family, victim.os, victim.mobile)
    r._note("device_fps", device.fp)
    # Stolen cookies are replayed through residential proxies in the victim's country, so the
    # session's network looks like an ordinary home connection.
    place = r.proxy()
    session = Session(t, stolen.session_id, device, place)
    r.device_event(t, "session_seen", via="app" if device.mobile else "web", session=session)
    t += r.minutes(5, 20)
    r.payee_add(t, session)
    t += r.minutes(1, 10)
    r.limit_change(t, session)
    t += r.minutes(1, 10)
    r.transfer(t, session)
    if rng.random() < 0.6:
        r.transfer(t + r.minutes(3, 20), session)


def _a4(r: Run) -> None:
    rng, t = r.rng, r.c.start
    r.call(t, "phone_change")
    t += r.minutes(10, 40)
    r.device_event(t, "phone_change", via="support")
    t += r.minutes(10, 60)
    device, place = r.device(), r.handset()
    via = "app" if device.mobile else "web"
    r.device_event(t, "password_reset", via=via, device=device, place=place)
    r.device_event(t + rng.randrange(20, 120), "new_device_seen", via=via, device=device, place=place)
    t += r.minutes(3, 10)
    session = r.login(t, device, place, auth="password+sms")
    t += r.minutes(5, 30)
    r.device_event(t, "email_change", via=via, device=device, place=place)
    t += r.minutes(3, 20)
    r.payee_add(t, session)
    t += r.minutes(2, 15)
    r.transfer(t, session)


def _a5(r: Run, slow: bool = False) -> None:
    rng, t = r.rng, r.c.start

    def later(t: int, low: int, high: int) -> int:
        # The slow variant spreads the steps over four days to stay under window-based rules: one
        # step a day, in working hours, when the help desk answers.
        if slow:
            return (t // DAY + 1) * DAY + rng.randrange(9 * HOUR, 18 * HOUR)
        return t + r.minutes(low, high)

    r.call(t, "mfa_reset")
    t = later(t, 20, 120)
    r.chat(t, "mfa_reset")
    t += r.minutes(5, 30)
    device, place = r.device(), r.handset()
    r.device_event(t, "mfa_enroll", via="support", device=device, place=place)
    r.device_event(
        t + rng.randrange(20, 120),
        "new_device_seen",
        via="app" if device.mobile else "web",
        device=device,
        place=place,
    )
    t = later(t, 3, 12)
    session = r.login(t, device, place, auth="password+push")
    t = later(t, 3, 20)
    r.payee_add(t, session)
    t = later(t, 2, 15)
    r.transfer(t, session)
    if not slow and rng.random() < 0.6:
        r.transfer(t + r.minutes(5, 30), session)


def _a6(r: Run) -> None:
    rng, t = r.rng, r.c.start
    device, place = r.device(), r.proxy()
    prompts = rng.randint(5, 15)
    for i in range(prompts):
        r.login(t, device, place, result="fail_mfa", auth="password+push", prompts=i + 1)
        t += rng.randrange(20, 60)
    session = r.login(t, device, place, auth="password+push", prompts=prompts + 1)
    r.device_event(
        t + rng.randrange(5, 60),
        "new_device_seen",
        via="app" if device.mobile else "web",
        device=device,
        place=place,
    )
    t += r.minutes(3, 15)
    r.payee_add(t, session)
    t += r.minutes(2, 15)
    r.transfer(t, session)
    if rng.random() < 0.6:
        r.transfer(t + r.minutes(5, 30), session)


PLAYBOOK_RUNNERS = {
    "A1": _a1,
    "A2": _a2,
    "A2-reordered": lambda r: _a2(r, reordered=True),
    "A3": _a3,
    "A4": _a4,
    "A5": _a5,
    "A5-slow": lambda r: _a5(r, slow=True),
    "A6": _a6,
}


def _stuffing_device(b: Builder) -> Device:
    return Device(b.ids.new("fp"), "HeadlessChrome", "Linux", mobile=False)


def _stuffing(b: Builder, campaign: Campaign) -> None:
    """Failed logins on many accounts around an A1 campaign; nobody gets in."""
    rng, net = b.attack_rng, b.network
    targets = campaign.stuffing_targets
    # The bots start up to three hours before the takeover, but never during the warm-up days
    # and never before the campaign's wave (the calibration window ends where wave 2 begins).
    earliest = max(campaign.start - 3 * HOUR, b.config.world.warmup_days * DAY, wave_start(b, campaign.wave))
    for i in range(campaign.stuffing_events if targets else 0):
        target = targets[i % len(targets)]
        t = rng.randrange(earliest, campaign.start + HOUR)
        place = net.place(net.residential[target.home_country], target.home_country)
        _, draft = b.login(
            rng, target, t, _stuffing_device(b), place, result="fail_password", auth="password", record=False
        )
        draft.campaign_id = f"{campaign.campaign_id}-stuffing"
        draft.playbook = "A1-stuffing"
        draft.wave = campaign.wave


def emit(b: Builder, plan: Plan) -> None:
    rng, ids = b.attack_rng, b.ids
    kits = {
        "harbor": Kit(
            device=Device(ids.new("fp"), "BankApp-Android", "Android", mobile=True),
            mule=ids.new("py"),
            caller=ids.new("ph"),
            scripts={
                intent: rng.randrange(len(TRANSCRIPTS[intent])) for intent in ("mfa_reset", "phone_change")
            },
        ),
        "static": Kit(
            device=Device(ids.new("fp"), "Chrome", "Linux", mobile=False),
            mule=ids.new("py"),
            hosting=b.network.place(b.network.hosting[0], rng.choice(HOSTING_COUNTRIES)),
        ),
    }
    # The ring's shared device is a phone: it enrols authenticators, as genuine new phones do.
    ring_kit = Kit(device=Device(ids.new("fp"), "BankApp-Android", "Android", mobile=True), mule="")
    ring_mules = [ids.new("py"), ids.new("py")]
    ring_slots: dict[int, int] = {}
    # Whether each wave-2 ring campaign keeps its link to wave 1: one draw per such campaign from a
    # stream of its own, whatever ring_link_prob, so worlds that differ only in ring_link_prob share
    # every draw (a link that breaks at one probability breaks at every lower one). A broken
    # campaign's fresh mule and phone take identifiers from another stream that shares the main
    # stream's record of used tokens, so no identifier repeats and the main stream is not shifted.
    link_rng = random.Random(f"rta-world:{b.seed}:ring-link")
    broken_ids = Ids(random.Random(f"rta-world:{b.seed}:ring-link-ids"), seen=ids.seen)
    for campaign in plan.campaigns:
        broken = False
        if campaign.ring:
            campaign.ring_slot = ring_slots.get(campaign.wave, 0)
            ring_slots[campaign.wave] = campaign.ring_slot + 1
            if campaign.wave == 2:
                broken = not link_rng.random() < b.ring_link_prob
        run = Run(b, campaign, kits, ring_kit, ring_mules, broken_ids if broken else None)
        PLAYBOOK_RUNNERS[campaign.playbook](run)
        if campaign.stuffing_targets:
            _stuffing(b, campaign)
        _victim_reacts(b, campaign)


def _victim_reacts(b: Builder, campaign: Campaign) -> None:
    """The victim's own activity once the attacker has changed their phone number, password or
    second factor.

    The victim's genuine traffic was built before the attack. After a SIM swap the SMS codes go to
    the attacker, after a help-desk reset the second factor is the attacker's push app, and after
    a password reset the old password fails and open sessions end. So from then on the victim's
    fresh logins that need what the attacker took fail, and their sessions and what happens in
    them are gone. The victim calls support after the first failure (from their own, now unregistered
    number). The call opens a fraud case; the bank freezes online banking once its fraud team has
    acted, which is after both the call and the attacker's last step (banks act in hours, and an
    attacker who already holds the account finishes first). From the freeze on, nobody's session
    activity follows on the account; card purchases, which need no login, go on. Only a takeover
    victim's own events change; nobody else's do.
    """
    changed: dict[str, int] = {}
    old_phone: str | None = None
    for draft in campaign.drafts:
        action = draft.payload.get("action") if draft.channel == "device" else None
        if action == "phone_change" and "phone" not in changed:
            changed["phone"] = draft.t
            old_phone = draft.payload["old_value_hash"]
        elif action in ("password_reset", "password_change") and "password" not in changed:
            changed["password"] = draft.t
        elif (
            action == "mfa_enroll" and draft.payload["initiated_via"] == "support" and "factor" not in changed
        ):
            # Support enrolled the attacker's push app in place of the victim's second factor.
            changed["factor"] = draft.t
    if not changed:
        return
    phone_at, password_at = changed.get("phone", b.end), changed.get("password", b.end)
    factor_at = changed.get("factor", b.end)
    victim = campaign.victim
    own = sorted(
        (
            d
            for d in b.drafts
            if d.account_id == victim.account_id and d.campaign_id is None and d.t > min(changed.values())
        ),
        key=lambda d: (d.t, d.tiebreak),
    )
    rng = random.Random(f"rta-world:{b.seed}:victim:{campaign.campaign_id}")
    last_attack = max(d.t for d in campaign.drafts)
    dead: set[str] = set()  # sessions that failed to open or were ended by the password reset
    frozen_at: int | None = None  # set at the first failure; the world's end if nothing happens
    dropped: set[int] = set()
    for d in own:
        if d.session_id is None:
            continue  # card purchases and support contacts need no login
        if frozen_at is not None and d.t >= frozen_at:
            dropped.add(id(d))
            continue
        fresh_login = d.channel == "login" and d.payload["auth_method"] != "session_cookie"
        if fresh_login and d.payload["result"] == "success":
            if d.t > password_at:
                d.payload["result"], d.payload["mfa_prompts_count"] = "fail_password", 0
            elif d.t > phone_at and d.payload["auth_method"] == "password+sms":
                d.payload["result"] = "fail_mfa"  # the code went to the attacker's SIM
            elif d.t > factor_at and d.payload["auth_method"] != "password":
                # The account now asks for a push to the attacker's phone, which nobody approves
                # for the victim. A password-only login on a trusted device still works.
                d.payload.update(auth_method="password+push", result="fail_mfa", mfa_prompts_count=1)
            else:
                continue
            dead.add(d.session_id)
            if frozen_at is None:
                called = d.t + rng.randrange(10, 60) * MINUTE
                frozen_at = b.end  # a call after the world's end freezes nothing inside it
                if called < b.end:
                    b.support(
                        rng,
                        called,
                        victim,
                        "account_access",
                        medium="phone",
                        kba_passed=True,
                        caller=old_phone or victim.phone,
                    )
                    frozen_at = min(
                        b.end,
                        max(
                            called + rng.randrange(30, 120) * MINUTE,
                            last_attack + rng.randrange(30, 240) * MINUTE,
                        ),
                    )
                    if frozen_at < b.end:  # only a freeze inside the world is published
                        campaign.frozen_at = frozen_at
        elif d.session_id in dead or (d.t > password_at and not fresh_login):
            dropped.add(id(d))
            dead.add(d.session_id)
    if dropped:
        b.drafts = [d for d in b.drafts if id(d) not in dropped]


# ----- ground truth ------------------------------------------------------------------------------


def ground_truth(
    b: Builder,
    plan: Plan,
    drafts: list[Draft],
    events: list[dict[str, Any]],
    labels: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Campaign records, with completion events marked in ``labels``. ``drafts`` is sorted."""
    position = {id(d): i for i, d in enumerate(drafts)}
    threshold = b.config.attacks.completion_threshold_eur
    delay = b.config.attacks.confirmation_delay_hours * HOUR
    start = b.config.world.start
    earlier: dict[str, set[str]] = {kind: set() for kind in INDICATOR_KINDS}
    records = []
    for wave in sorted({c.wave for c in plan.campaigns}):
        in_wave = [c for c in plan.campaigns if c.wave == wave]
        for campaign in in_wave:
            ordered = sorted(campaign.drafts, key=lambda d: position[id(d)])
            completion = _completion(ordered, campaign.indicators["payee_ids"], threshold)
            if completion is None:
                raise AssertionError(f"campaign {campaign.campaign_id} never completes")
            index, kind = completion
            labels[position[id(ordered[index])]]["is_completion_event"] = True
            event_ids = [events[position[id(d)]]["event_id"] for d in ordered]
            confirmed = campaign.campaign_id in plan.confirmed
            records.append(
                {
                    "campaign_id": campaign.campaign_id,
                    "playbook": campaign.playbook,
                    "wave": campaign.wave,
                    "crew": campaign.crew,
                    "ring_id": RING_ID if campaign.ring else None,
                    "victim_account_id": campaign.victim.account_id,
                    "start_ts": events[position[id(ordered[0])]]["ts"],
                    "end_ts": events[position[id(ordered[-1])]]["ts"],
                    "completion": {
                        "event_id": event_ids[index],
                        "kind": kind,
                        "step_idx": ordered[index].step_idx,
                    },
                    "analyst_confirmed": confirmed,
                    "confirmed_at": _ts(start, ordered[-1].t + delay) if confirmed else None,
                    "online_banking_frozen_at": (
                        _ts(start, campaign.frozen_at) if campaign.frozen_at is not None else None
                    ),
                    "attacker_factors": attacker_factors(campaign),
                    "indicators": {kind: list(values) for kind, values in campaign.indicators.items()},
                    "reused_indicators": {
                        kind: [v for v in values if v in earlier[kind]]
                        for kind, values in campaign.indicators.items()
                    },
                    "event_ids": event_ids,
                }
            )
        for campaign in in_wave:
            for kind, values in campaign.indicators.items():
                earlier[kind].update(values)
    return records


def attacker_factors(campaign: Campaign) -> list[str]:
    """The step-up factors this campaign's attacker controls. A phishing proxy against a push
    customer relayed one login approval and holds no reusable factor."""
    if campaign.playbook in ("A2", "A2-reordered") and campaign.victim.mfa != "sms":
        return []
    return list(ATTACKER_FACTORS[campaign.playbook])


def _completion(ordered: list[Draft], mules: list[str], threshold: int) -> tuple[int, str] | None:
    credential = False
    contacts: set[str] = set()
    for index, draft in enumerate(ordered):
        payload = draft.payload
        is_transfer = draft.channel == "transaction" and payload["type"] in TRANSFERS
        if is_transfer and payload["payee_id"] in mules and payload["amount_eur"] >= threshold:
            return index, "cash_out"
        if draft.channel == "device":
            credential = credential or payload["action"] in CREDENTIAL_ACTIONS
            if payload["action"] in CONTACT_ACTIONS:
                contacts.add(payload["action"])
            # Locked out only when no recovery channel is left: while the owner still has the
            # registered phone or email, they can reset the password and get back in.
            if credential and contacts == set(CONTACT_ACTIONS):
                return index, "lockout"
    return None


def _ts(start: Any, seconds: int) -> str:
    return (start + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")
