"""Network places, devices and identifiers of the synthetic world.

All addresses are in the IPv6 documentation range ``2001:db8::/32`` and all AS numbers in the
documentation ranges 64496-64511 and 65536-65551 (RFC 5398), so nothing points at a real network.

Only integer and plain float arithmetic from :class:`random.Random` is used anywhere in the
generator: no ``math.exp`` or ``math.log`` (``lognormvariate``, ``expovariate``, ``gauss``), whose
last bits can differ between C libraries. That keeps the output byte-identical on Windows and
Linux for the same seed and Python version.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from itertools import pairwise
from typing import Literal

AsnType = Literal["residential", "mobile", "hosting", "corporate", "university", "vpn"]

CITIES: dict[str, tuple[str, ...]] = {
    "SK": ("Bratislava", "Kosice", "Zilina"),
    "CZ": ("Prague", "Brno", "Ostrava"),
    "AT": ("Vienna", "Graz", "Linz"),
    "DE": ("Berlin", "Munich", "Hamburg"),
    "PL": ("Warsaw", "Krakow", "Wroclaw"),
    "HU": ("Budapest", "Debrecen", "Szeged"),
    # Travel destinations and VPN or hosting exits.
    "ES": ("Barcelona", "Malaga"),
    "IT": ("Rome", "Milan"),
    "PT": ("Lisbon", "Porto"),
    "GR": ("Athens", "Heraklion"),
    "HR": ("Split", "Zagreb"),
    "FR": ("Paris", "Lyon"),
    "GB": ("London", "Manchester"),
    "US": ("New York", "Ashburn"),
    "TH": ("Bangkok", "Phuket"),
    "NL": ("Amsterdam", "Rotterdam"),
    "CH": ("Zurich", "Geneva"),
    "RO": ("Bucharest", "Cluj-Napoca"),
}
TRAVEL_COUNTRIES = ("ES", "IT", "PT", "GR", "HR", "FR", "GB", "US", "TH")
VPN_COUNTRIES = ("NL", "CH", "DE", "GB", "US")
HOSTING_COUNTRIES = ("NL", "DE", "US", "RO")


@dataclass(frozen=True, slots=True)
class Asn:
    number: int
    kind: AsnType
    country: str | None  # None: the AS spans several countries


@dataclass(frozen=True, slots=True)
class Place:
    """Where a session comes from: one address and what an IP lookup would say about it."""

    ip: str
    asn: int
    asn_type: AsnType
    country: str
    city: str


@dataclass(frozen=True, slots=True)
class Device:
    fp: str
    ua_family: str
    os: str
    mobile: bool


class Network:
    """Fixed AS catalogue plus seeded address allocation."""

    def __init__(self, rng: random.Random, home_countries: tuple[str, ...]) -> None:
        self._rng = rng
        numbers = iter([*range(64496, 64512), *range(65536, 65552)])
        self.residential = {country: Asn(next(numbers), "residential", country) for country in home_countries}
        self.mobile = tuple(Asn(next(numbers), "mobile", None) for _ in range(3))
        self.corporate = tuple(Asn(next(numbers), "corporate", None) for _ in range(2))
        self.university = Asn(next(numbers), "university", None)
        self.vpn = Asn(next(numbers), "vpn", None)
        self.hosting = tuple(Asn(next(numbers), "hosting", None) for _ in range(3))
        self.foreign = Asn(next(numbers), "residential", None)  # hotel and roaming networks abroad
        self._used: set[str] = set()
        self._index = {asn.number: i for i, asn in enumerate(self.all())}

    def all(self) -> list[Asn]:
        return [
            *self.residential.values(),
            *self.mobile,
            *self.corporate,
            self.university,
            self.vpn,
            *self.hosting,
            self.foreign,
        ]

    def address(self, asn: Asn, subnet: int | None = None) -> str:
        """A fresh address in ``asn``; ``subnet`` pins a /64 (shared mobile or NAT ranges)."""
        while True:
            net = subnet if subnet is not None else self._rng.randrange(1, 0xFFFF)
            ip = f"2001:db8:{self._index[asn.number] + 1:x}:{net:x}::{self._rng.randrange(1, 0xFFFF):x}"
            if ip not in self._used:
                self._used.add(ip)
                return ip

    def place(self, asn: Asn, country: str, ip: str | None = None) -> Place:
        return Place(
            ip=ip or self.address(asn),
            asn=asn.number,
            asn_type=asn.kind,
            country=country,
            city=self._rng.choice(CITIES[country]),
        )


class Ids:
    """Opaque identifiers. Hex tokens from the seeded generator; never derived from labels."""

    def __init__(self, rng: random.Random, seen: set[str] | None = None) -> None:
        self._rng = rng
        # Two streams that share ``seen`` never hand out the same token.
        self._seen: set[str] = set() if seen is None else seen

    @property
    def seen(self) -> set[str]:
        """Every token handed out so far, by this stream and any stream sharing the set."""
        return self._seen

    def new(self, prefix: str, length: int = 12) -> str:
        while True:
            token = f"{prefix}-{self._rng.getrandbits(4 * length):0{length}x}"
            if token not in self._seen:
                self._seen.add(token)
                return token


PHONE_APPS = (("BankApp-iOS", "iOS"), ("BankApp-Android", "Android"))
BROWSERS = (
    ("Chrome", "Windows"),
    ("Chrome", "Windows"),
    ("Edge", "Windows"),
    ("Safari", "macOS"),
    ("Chrome", "macOS"),
    ("Firefox", "Windows"),
    ("Firefox", "Linux"),
    ("Chrome", "Linux"),
)


def new_device(rng: random.Random, ids: Ids, mobile: bool) -> Device:
    ua_family, os_name = rng.choice(PHONE_APPS if mobile else BROWSERS)
    return Device(fp=ids.new("fp"), ua_family=ua_family, os=os_name, mobile=mobile)


def binomial(rng: random.Random, mean: float, trials: int = 60) -> int:
    """A count with the given mean, from Bernoulli trials (no transcendental functions)."""
    if mean <= 0:
        return 0
    trials = max(trials, int(mean * 4) + 1)
    p = mean / trials
    return sum(1 for _ in range(trials) if rng.random() < p)


# Multipliers around a median, roughly log-normal with a long right tail: sixteen equally likely
# points. Each stands for the range halfway to its neighbours (the outer two reach 10% beyond
# themselves), and an amount is drawn evenly within the chosen range, so every amount between the
# smallest and the largest can occur. Drawing within 10% of each point instead left gaps where two
# points lie far apart (eleventh review: no genuine transfer of 4,356-4,950 euros around a median
# of 1,100, where attackers' cash-outs fall).
_SPREAD = (0.2, 0.35, 0.5, 0.65, 0.8, 0.9, 1.0, 1.0, 1.15, 1.3, 1.5, 1.8, 2.2, 2.8, 3.6, 5.0)
_HALFWAY = tuple((a + b) / 2 for a, b in pairwise(_SPREAD))
_SPREAD_RANGES = tuple(zip((_SPREAD[0] * 0.9, *_HALFWAY), (*_HALFWAY, _SPREAD[-1] * 1.1), strict=True))


def amount(rng: random.Random, median_eur: float, low: float = 1.0) -> float:
    """A euro amount around ``median_eur``, rounded to cents, at least ``low``; continuous between
    0.18 and 5.5 times the median."""
    bottom, top = _SPREAD_RANGES[rng.randrange(len(_SPREAD_RANGES))]
    cents = int(median_eur * 100 * (bottom + (top - bottom) * rng.random()))
    return max(int(low * 100), cents) / 100
