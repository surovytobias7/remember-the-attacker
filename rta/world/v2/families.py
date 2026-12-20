"""The novel wave-3 families of the v2 worlds, and how wave 3 is planned and emitted.

Waves 1 and 2 of every v2 world run v1's known repertoire (``KNOWN_PLAYBOOKS``, with v1's crews,
ring and reuse rules): wave 1 supplies the delayed analyst confirmations, wave 2 repeats that
behaviour. Wave 3 runs only **novel** families with fresh infrastructure. Two families are used
only in calibration worlds and three only in test worlds; ``rta.world.v2.scenarios.check_manifests``
checks that the two sets are disjoint and that neither contains a v1 playbook.

Each family is a story told with v1's event vocabulary (logins, device events, transactions and
support contacts), so the detector needs no new field. How each differs from every v1 playbook:

==========================  =====  =========================================================
Family                      Split  Observable sequence (what no v1 playbook does)
==========================  =====  =========================================================
``cal-mfa-downgrade``       cal    Relayed-SMS login on a new desktop, the attacker removes the
                                   second factor and changes the password, then comes back the
                                   next day on a second new device with a password-only login and
                                   cashes out by SEPA. (v1 never removes a factor, and no v1
                                   takeover spans two days on two devices.)
``cal-chat-recovery``       cal    Account recovery entirely by chat: support changes the email,
                                   a password reset follows from a hosting address, a second chat
                                   gets the phone number changed. No login and no payment: the
                                   campaign completes at the lockout. (v1's SIM swap starts with
                                   a phone call and cashes out; no v1 playbook uses only chat.)
``test-remote-access``      test   A coached victim lets a "support" caller drive their own
                                   device: the session comes from a device and network the bank
                                   knows, the transfer limit is reset and money goes to a new payee. Only
                                   the mule is new. (Every v1 playbook brings a new device, a
                                   stolen cookie or a support reset.)
``test-sleeper-enrol``      test   Relayed login on a new phone that enrols itself as an
                                   authenticator in the app, then nothing for two or three days;
                                   the phone returns on a mobile network, approves its own push,
                                   pays a small test sum and cashes out. (v1's push playbooks
                                   need a help-desk reset or prompt bombing; none goes dormant.)
``test-mule-fanout``        test   One relayed session on a new desktop adds three or four new
                                   payees and sends a SEPA cash-out to each in turn. (Every v1
                                   playbook pays one mule.)
==========================  =====  =========================================================

Every family completes as v1 defines completion (``rta.world.attacks._completion``): a transfer of
at least the completion threshold to an attacker payee, or the lockout. The test families are
implemented and checked statically here; no test world is generated (``rta.world.v2.gate``).
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass

from rta.world import attacks
from rta.world.attacks import NOVA_DEVICE, NOVA_PHONE, Campaign, Run
from rta.world.generator import DAY, HOUR, Builder, Customer, Session, mfa_auth
from rta.world.infra import Device

# The known playbooks waves 1 and 2 repeat, as in v1's world.toml. A novel family is never one.
KNOWN_PLAYBOOKS = ("A1", "A2", "A4", "A5")
WAVE3_CREW = "nova"


@dataclass(frozen=True)
class Family:
    name: str
    split: str
    # Second factors of the customers it can target; None: anyone.
    victim_mfa: tuple[str, ...] | None
    # Hours after midnight of its start day by which its last step has happened (as v1's
    # PLAYBOOK_REACH_HOURS); planning keeps every campaign inside the world with it.
    reach_hours: int
    # Start hours [low, high).
    start_hours: tuple[int, int]
    attacker_factors: tuple[str, ...]
    emit: Callable[[V2Run], None]


class V2Run(Run):
    """v1's campaign runner for a wave-3 campaign: no crew kit, its own random stream and the
    family's reach instead of PLAYBOOK_REACH_HOURS."""

    def __init__(self, b: Builder, campaign: Campaign, family: Family, rng: random.Random) -> None:
        super().__init__(b, campaign, kits={}, ring_kit=None, mules=[])  # type: ignore[arg-type]
        self.rng = rng
        self.family = family

    def at(self, t: int) -> int:
        reach = self.c.start // DAY * DAY + self.family.reach_hours * HOUR
        if t >= reach:
            raise AssertionError(
                f"campaign {self.c.campaign_id} ({self.c.playbook}) runs past its reach_hours"
            )
        if not 0 <= t < self.b.end:
            raise ValueError(f"campaign {self.c.campaign_id} runs past the end of the world")
        return t

    def fresh_device(self, template: Device) -> Device:
        device = Device(self.b.ids.new("fp"), template.ua_family, template.os, template.mobile)
        self._note("device_fps", device.fp)
        return device

    def fresh_mule(self) -> str:
        """A new mule; later payee additions and transfers go to it."""
        self._mule = self.b.ids.new("py")
        self._note("payee_ids", self._mule)
        return self._mule


def _via(device: Device) -> str:
    return "app" if device.mobile else "web"


def _new_device_seen(r: V2Run, t: int, device: Device, session: Session) -> None:
    r.device_event(t, "new_device_seen", via=_via(device), device=device, place=session.place)


def _mfa_downgrade(r: V2Run) -> None:
    rng, t = r.rng, r.c.start
    device, place = r.fresh_device(NOVA_DEVICE), r.proxy()
    session = r.login(t, device, place, auth="password+sms")
    _new_device_seen(r, t + rng.randrange(5, 60), device, session)
    t += r.minutes(3, 15)
    r.device_event(t, "mfa_remove", via="web", session=session)
    t += r.minutes(2, 10)
    r.device_event(t, "password_change", via="web", session=session)
    # Back the next day, on another new device, with the password alone.
    t = (t // DAY + 1) * DAY + rng.randrange(8 * HOUR, 20 * HOUR)
    second, place = r.fresh_device(NOVA_PHONE), r.handset()
    session = r.login(t, second, place, auth="password")
    _new_device_seen(r, t + rng.randrange(5, 60), second, session)
    t += r.minutes(3, 20)
    r.payee_add(t, session)
    t += r.minutes(2, 15)
    r.transfer(t, session, kind="sepa_transfer")


def _chat_recovery(r: V2Run) -> None:
    t = r.c.start
    r.chat(t, "email_change")
    t += r.minutes(10, 40)
    r.device_event(t, "email_change", via="support")
    t += r.minutes(20, 90)
    device, place = r.fresh_device(NOVA_DEVICE), r.hosting()
    r.device_event(t, "password_reset", via="web", device=device, place=place)
    t += r.minutes(10, 60)
    r.chat(t, "phone_change")
    t += r.minutes(10, 40)
    r.device_event(t, "phone_change", via="support")


def _remote_access(r: V2Run) -> None:
    rng, t, v = r.rng, r.c.start, r.v
    laptops = [d for d in v.devices if not d.mobile]
    device = laptops[0] if laptops else v.phone_device
    place = v.home  # the victim's own device at home: nothing new for the bank to see
    session = r.login(t, device, place, auth=mfa_auth(v.mfa))
    t += r.minutes(4, 15)
    r.limit_change(t, session)
    t += r.minutes(2, 10)
    r.payee_add(t, session)
    t += r.minutes(1, 8)
    r.transfer(t, session)
    if rng.random() < 0.5:
        r.transfer(t + r.minutes(3, 15), session)


def _sleeper_enrol(r: V2Run) -> None:
    rng, t, v = r.rng, r.c.start, r.v
    phone, place = r.fresh_device(NOVA_PHONE), r.proxy()
    session = r.login(t, phone, place, auth=mfa_auth(v.mfa))
    _new_device_seen(r, t + rng.randrange(5, 60), phone, session)
    t += r.minutes(2, 10)
    r.device_event(t, "mfa_enroll", via="app", session=session)
    # Dormant for two or three days, then back on a mobile network, approving its own push.
    day = t // DAY + rng.randint(2, 3)
    t = day * DAY + rng.randrange(7 * HOUR, 22 * HOUR)
    net = r.b.network
    carrier = rng.choice(net.mobile)
    place = net.place(carrier, v.home_country, net.address(carrier, rng.randrange(1, 40)))
    session = r.login(t, phone, place, auth="password+push")
    t += r.minutes(2, 10)
    r.payee_add(t, session)
    t += r.minutes(1, 6)
    r.transfer(t, session, eur=rng.randrange(1_000, 9_000) / 100)
    t += r.minutes(10, 40)
    r.transfer(t, session)


def _mule_fanout(r: V2Run) -> None:
    rng, t, v = r.rng, r.c.start, r.v
    device, place = r.fresh_device(NOVA_DEVICE), r.proxy()
    session = r.login(t, device, place, auth=mfa_auth(v.mfa))
    _new_device_seen(r, t + rng.randrange(5, 60), device, session)
    for _ in range(rng.randint(3, 4)):
        t += r.minutes(2, 8)
        r.fresh_mule()
        r.payee_add(t, session)
        t += r.minutes(1, 6)
        r.transfer(t, session, kind="sepa_transfer")


FAMILIES: dict[str, Family] = {
    family.name: family
    for family in (
        Family("cal-mfa-downgrade", "cal", ("sms",), 46, (8, 19), ("sms_otp",), _mfa_downgrade),
        Family("cal-chat-recovery", "cal", None, 26, (8, 19), (), _chat_recovery),
        Family("test-remote-access", "test", None, 21, (9, 18), ("coached_victim",), _remote_access),
        Family("test-sleeper-enrol", "test", ("sms", "push"), 96, (8, 19), ("push",), _sleeper_enrol),
        Family("test-mule-fanout", "test", ("sms", "push"), 22, (8, 19), ("sms_otp",), _mule_fanout),
    )
}


# Families whose attacker relays the victim's own login: an SMS code can be relayed again, a push
# approval is a one-off, so a push victim leaves the attacker no reusable factor (as v1's
# rta.world.attacks.attacker_factors says for the phishing proxy).
RELAYED_LOGIN = frozenset({"test-mule-fanout"})


def attacker_factors(campaign: Campaign) -> list[str]:
    """The step-up factors this wave-3 campaign's attacker controls."""
    if campaign.playbook in RELAYED_LOGIN and campaign.victim.mfa != "sms":
        return []
    return list(FAMILIES[campaign.playbook].attacker_factors)


def latest_start_day(b: Builder, family: Family, last_day: int) -> int:
    """The last day a campaign of ``family`` may start so that all its steps fall in the world."""
    return min(last_day, (b.config.world.days * 24 - family.reach_hours) // 24)


def plan_wave3(b: Builder, scenario_id: str, names: tuple[str, ...], used: set[str]) -> list[Campaign]:
    """Victims and start times of the wave-3 campaigns, from a stream of their own. ``used`` holds
    every customer an earlier wave, a look-alike episode or the new-customer cohort took; the
    chosen victims are added to it."""
    wave = next(w for w in b.config.attacks.waves if w.wave == 3)
    first, last = wave.days
    rng = random.Random(f"rta-world-v2:{scenario_id}:plan:wave-3")
    campaigns: list[Campaign] = []
    for number, name in enumerate(names, start=1):
        family = FAMILIES[name]
        pool = [
            c
            for c in b.customers
            if c.account_id not in used and (family.victim_mfa is None or c.mfa in family.victim_mfa)
        ]
        if not pool:
            raise ValueError(f"no customer left for {name} in wave 3 of {scenario_id}")
        victim: Customer = rng.choice(pool)
        used.add(victim.account_id)
        latest = latest_start_day(b, family, last)
        day = rng.randint(first, max(first, latest))
        low, high = family.start_hours
        start = day * DAY + rng.randrange(low, high) * HOUR + rng.randrange(HOUR)
        campaigns.append(
            Campaign(
                campaign_id=f"W3-{number:02d}",
                playbook=name,
                crew=WAVE3_CREW,
                wave=3,
                ring=False,
                victim=victim,
                start=start,
            )
        )
    return campaigns


def emit_wave3(b: Builder, scenario_id: str, campaigns: list[Campaign]) -> None:
    rng = random.Random(f"rta-world-v2:{scenario_id}:attacks:wave-3")
    for campaign in campaigns:
        family = FAMILIES[campaign.playbook]
        family.emit(V2Run(b, campaign, family, rng))
        attacks._victim_reacts(b, campaign)
