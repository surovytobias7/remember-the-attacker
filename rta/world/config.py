"""Typed parameters of the synthetic world, loaded from ``world.toml``."""

from __future__ import annotations

import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DEFAULT_CONFIG = Path(__file__).with_name("world.toml")

Playbook = Literal["A1", "A2", "A3", "A4", "A5", "A6", "A5-slow", "A2-reordered"]
Crew = Literal["harbor", "static", "nova"]
Lookalike = Literal[
    "travel",
    "new_phone",
    "forgotten_password",
    "new_legit_payee",
    "salary_burst",
    "helpdesk_mfa_reset",
    "push_retry",
    "vpn_geo_jump",
    "device_upgrade",
    "contact_update",
    "fingerprint_drift",
    "relative_calls",
    "household_device",
    "shared_new_payee",
]
# Look-alike episodes that span several customers (generator.SharedEpisode), and how many each takes.
SHARED_LOOKALIKE_SIZES: dict[str, int] = {"relative_calls": 2, "household_device": 2, "shared_new_payee": 2}
PLAYBOOKS: tuple[str, ...] = get_args(Playbook)
LOOKALIKES: tuple[str, ...] = get_args(Lookalike)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _check_shares(shares: dict[str, float], what: str) -> dict[str, float]:
    if not shares or any(value < 0 for value in shares.values()) or abs(sum(shares.values()) - 1) > 1e-9:
        raise ValueError(f"{what} shares must be non-negative and sum to 1")
    return shares


class Benign(_Strict):
    exempt_login_share: float = Field(ge=0, le=1)
    other_number_call_share: float = Field(ge=0, le=1)
    support_agents: int = Field(ge=2)
    medium: dict[Literal["phone", "chat", "email"], float]
    vpn_users: int = Field(ge=0)
    hosting_vpn_users: int = Field(ge=0)
    corporate_nat_users: tuple[int, int]
    corporate_login_share: float = Field(ge=0, le=1)
    university_login_share: float = Field(ge=0, le=1)
    night_share: float = Field(ge=0, le=1)
    typo_share: float = Field(ge=0, le=1)
    visit_share: float = Field(ge=0, le=1)
    updated_on_resume_share: dict[Literal["app", "browser"], float]
    large_transfer_share: float = Field(ge=0, le=1)
    large_transfer_eur: tuple[int, int]
    large_payment_share: float = Field(ge=0, le=1)
    new_payee_large_share: float = Field(ge=0, le=1)
    new_device_payee_share: dict[Literal["sms", "push", "passkey", "none"], float]
    small_online_share: float = Field(ge=0, le=1)
    new_device_login_share: float = Field(ge=0, le=1)

    @field_validator("large_transfer_eur")
    @classmethod
    def _large_range(cls, value: tuple[int, int]) -> tuple[int, int]:
        if not 0 < value[0] < value[1]:
            raise ValueError("large_transfer_eur must be [low, high) with 0 < low < high")
        return value

    @field_validator("updated_on_resume_share")
    @classmethod
    def _update_shares(cls, value: dict[str, float]) -> dict[str, float]:
        if set(value) != {"app", "browser"} or not all(0 <= share <= 1 for share in value.values()):
            raise ValueError("updated_on_resume_share needs an app and a browser share between 0 and 1")
        return value

    @field_validator("new_device_payee_share")
    @classmethod
    def _per_factor(cls, value: dict[str, float]) -> dict[str, float]:
        if set(value) != {"sms", "push", "passkey", "none"} or not all(0 <= s <= 1 for s in value.values()):
            raise ValueError("new_device_payee_share needs a share between 0 and 1 for every second factor")
        return value

    @field_validator("medium")
    @classmethod
    def _medium_sums_to_one(cls, value: dict[str, float]) -> dict[str, float]:
        return _check_shares(value, "support medium")


class World(_Strict):
    start: datetime
    days: int = Field(ge=10, le=90)
    customers: int = Field(ge=60, le=2000)
    warmup_days: int = Field(ge=0)
    home_countries: dict[str, float]
    mfa: dict[Literal["sms", "push", "passkey", "none"], float]
    benign: Benign

    @field_validator("start")
    @classmethod
    def _utc(cls, value: datetime) -> datetime:
        if value.utcoffset() is None or value.utcoffset().total_seconds() != 0:
            raise ValueError("start must be a UTC timestamp")
        return value.astimezone(UTC)

    @field_validator("home_countries", "mfa")
    @classmethod
    def _shares(cls, value: dict[str, float]) -> dict[str, float]:
        return _check_shares(value, "home country and MFA")


class Persona(_Strict):
    share: float = Field(gt=0, le=1)
    logins: float = Field(ge=0)
    resumes: float = Field(ge=0)
    device_checks: float = Field(ge=0)
    card: float = Field(ge=0)
    transfers: float = Field(ge=0)
    new_payees: float = Field(ge=0)
    support: float = Field(ge=0)
    active_hours: tuple[int, int]
    second_device: float = Field(ge=0, le=1)
    payees: tuple[int, int]
    transfer_eur: int = Field(gt=0)
    card_eur: int = Field(gt=0)

    @model_validator(mode="after")
    def _ranges(self) -> Persona:
        start, end = self.active_hours
        if not 0 <= start < end <= 24:
            raise ValueError("active_hours must be [start, end) within 0-24")
        low, high = self.payees
        if not 1 <= low <= high:
            raise ValueError("payees must be [low, high] with 1 <= low <= high")
        return self


# The transfer limits customers (and attackers, before a cash-out) can set. Every transfer stays
# within the limit last set, so a completion threshold above the lowest one could make a cash-out
# impossible.
TRANSFER_LIMITS_EUR = (2000, 5000, 10000, 15000)

# How many hours after midnight of the day a campaign starts its last step can fall: its latest
# start hour plus the longest delays between its steps in rta.world.attacks. A1 starts at any hour
# and its attacker comes back up to five hours after the bots; the slow help-desk takeover takes a
# step a day for four days. The config check uses it to keep every campaign inside the world, and
# attacks.Run.at refuses a step beyond it, so the table cannot fall behind the playbooks.
PLAYBOOK_REACH_HOURS: dict[str, int] = {
    "A1": 32,
    "A2": 22,
    "A2-reordered": 22,
    "A3": 20,
    "A4": 22,
    "A5": 23,
    "A5-slow": 114,
    "A6": 7,
}


class CampaignSpec(_Strict):
    playbook: Playbook
    crew: Crew
    ring: bool = False


class Wave(_Strict):
    wave: int = Field(ge=1, le=3)
    days: tuple[int, int]
    campaigns: tuple[CampaignSpec, ...]


class Attacks(_Strict):
    completion_threshold_eur: int = Field(gt=0, le=min(TRANSFER_LIMITS_EUR))
    confirmed_in_wave1: int = Field(ge=0)
    confirmation_delay_hours: int = Field(ge=0)
    reuse_prob: float = Field(ge=0, le=1)
    stuffing_accounts_per_campaign: int = Field(ge=0)
    stuffing_events_per_campaign: int = Field(ge=0)
    victim_reserve: dict[Literal["none", "sms", "push", "passkey"], int] = Field(default_factory=dict)
    waves: tuple[Wave, ...]

    @model_validator(mode="after")
    def _waves(self) -> Attacks:
        numbers = [wave.wave for wave in self.waves]
        if numbers != sorted(set(numbers)) or numbers != list(range(1, len(numbers) + 1)):
            raise ValueError("waves must be numbered 1, 2, 3 in order")
        wave1 = self.waves[0].campaigns if self.waves else ()
        if self.confirmed_in_wave1 > len(wave1):
            raise ValueError("cannot confirm more wave-1 campaigns than there are")
        if any(spec.crew == "nova" for wave in self.waves[:2] for spec in wave.campaigns):
            raise ValueError("crew 'nova' is reserved for the held-out wave 3")
        if any(count < 0 for count in self.victim_reserve.values()):
            raise ValueError("victim_reserve counts must be non-negative")
        return self


class WorldConfig(_Strict):
    world: World
    personas: dict[str, Persona]
    lookalikes: dict[Lookalike, int]
    attacks: Attacks

    @model_validator(mode="after")
    def _consistent(self) -> WorldConfig:
        _check_shares({name: p.share for name, p in self.personas.items()}, "persona")
        days = self.world.days
        previous_last = -1
        for wave in self.attacks.waves:
            first, last = wave.days
            if not self.world.warmup_days <= first <= last < days:
                raise ValueError(f"wave {wave.wave} days must lie after the warm-up and inside the world")
            # Waves run in order without overlap: a later wave must not reach into the days an
            # earlier wave is calibrated or learned on.
            if first <= previous_last:
                raise ValueError(f"wave {wave.wave} must start after wave {wave.wave - 1} ends")
            previous_last = last
            if any(spec.playbook == "A5-slow" for spec in wave.campaigns) and last - 5 < first:
                raise ValueError(f"wave {wave.wave} is too short for the five-day A5-slow campaign")
            # A stolen cookie needs a session at least a day old, so A3 starts a day into its wave.
            if any(spec.playbook == "A3" for spec in wave.campaigns) and last < first + 1:
                raise ValueError(f"wave {wave.wave} is too short for A3, which starts on its second day")
            # Every step of every campaign falls inside the world: a campaign may start on its
            # wave's last day (five days earlier for A5-slow) and runs on from there.
            for playbook in dict.fromkeys(spec.playbook for spec in wave.campaigns):
                slack = 5 if playbook == "A5-slow" else 0
                reach = PLAYBOOK_REACH_HOURS[playbook]
                if (last - slack) * 24 + reach > days * 24:
                    raise ValueError(
                        f"wave {wave.wave} ends too late for its {playbook} campaign, whose steps run until "
                        f"{reach} hours after the start of the day it starts: end the wave by day "
                        f"{(days * 24 - reach) // 24 + slack} (the world's days are 0-{days - 1})"
                    )
        if any(count < 0 for count in self.lookalikes.values()):
            raise ValueError("look-alike counts must be non-negative")
        # Every look-alike episode and every campaign takes customers of its own (a shared episode
        # several), so a world too small for both would fail on every seed (fifteenth review).
        # Which second factors are left is drawn per seed, so a shortage of one kind is still
        # reported by the generator.
        episodes = sum(count * SHARED_LOOKALIKE_SIZES.get(name, 1) for name, count in self.lookalikes.items())
        campaigns = sum(len(wave.campaigns) for wave in self.attacks.waves)
        if episodes + campaigns > self.world.customers:
            raise ValueError(
                f"world.customers is {self.world.customers}, but the look-alike episodes need {episodes} "
                f"customers and the {campaigns} campaigns one each"
            )
        return self


def load_config(path: Path | None = None) -> WorldConfig:
    """Load and validate a world config; the default is the bundled ``world.toml``."""
    with (path or DEFAULT_CONFIG).open("rb") as handle:
        raw = tomllib.load(handle)
    return WorldConfig.model_validate(raw)
