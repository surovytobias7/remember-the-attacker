"""Account-local deviations from a trusted snapshot, evaluated in replay order."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from rta.detect.features import TRANSFERS, WINDOW_SECONDS, epoch


@dataclass(frozen=True)
class Profile:
    devices: frozenset[str]
    payees: frozenset[str]
    country: str | None
    phone: str | None

    def deviations(self, event: Mapping[str, Any]) -> set[str]:
        payload = event["payload"]
        channel = event["channel"]
        reasons = set()
        if channel == "device" or (channel == "login" and payload["result"] == "success"):
            device = event.get("device_fp")
            if device and self.devices and device not in self.devices:
                reasons.add("device")
            country = event.get("geo_country")
            if country and self.country and country != self.country and event.get("asn_type") != "vpn":
                reasons.add("country")
        elif channel == "transaction" and payload["type"] in ("payee_add", *TRANSFERS):
            payee = payload.get("payee_id")
            if payee and self.payees and payee not in self.payees:
                reasons.add("payee")
        elif channel == "support":
            caller = payload.get("caller_number_hash")
            if caller and self.phone and caller != self.phone:
                reasons.add("caller")
        return reasons


class Profiles:
    """One instance per world. Observations never change trusted membership."""

    def __init__(self, accounts: Sequence[Mapping[str, Any]]) -> None:
        self.profiles = {
            a["account_id"]: Profile(
                frozenset(a.get("known_devices") or ()),
                frozenset(a.get("payees") or ()),
                a.get("home_country"),
                a.get("registered_phone_hash"),
            )
            for a in accounts
        }
        self.recent: dict[str, dict[tuple[str, str], int]] = {}
        self.last: tuple[int, str] | None = None

    def observe(self, event: Mapping[str, Any]) -> bool:
        """Include this event, then require two distinct reasons across distinct channels."""
        now = epoch(event["ts"])
        key = (now, event["event_id"])
        if self.last is not None and key <= self.last:
            raise ValueError("profile events must follow replay order")
        self.last = key
        account = event["account_id"]
        recent = self.recent.setdefault(account, {})
        for reason in self.profiles[account].deviations(event):
            recent[reason, event["channel"]] = now
        active = [(r, c) for (r, c), t in recent.items() if now - t <= WINDOW_SECONDS]
        return any(r != other and c != channel for r, c in active for other, channel in active)
