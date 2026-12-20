"""Infrastructure pools of the v2 worlds: identifiers and addresses that no two scenarios share.

Every v2 scenario has an infrastructure pool (1-8 for calibration, 101-120 for test; see
``rta.world.v2.scenarios``). Its namespace is the pool number as three hex digits. Every opaque
identifier the world hands out (device fingerprints, payees and mules, phone and email hashes,
session ids, credential hashes) starts with that namespace after its prefix, and every IPv6 address
carries the pool number in its fifth group. So two worlds of different pools can never share a
device, payee, caller number or address, whatever their random draws, and in particular no
calibration world shares any of them with a test world. Genuine and attack infrastructure follow
the same rule, so the namespace says nothing about who used an identifier.

What is not a pool: the account ids (``C0001``...; each world has its own bank and accounts), the
AS numbers, cities and countries (a fixed catalogue of documentation ranges, as in v1), the support
agents and the support transcripts. They are shared vocabulary, not attacker infrastructure.
"""

from __future__ import annotations

import random

from rta.world.infra import Asn, Ids, Network

NAMESPACE_DIGITS = 3


def namespace(pool: int) -> str:
    """The three hex digits every identifier of ``pool`` starts with."""
    if not 1 <= pool <= 0xFFF:
        raise ValueError(f"infrastructure pool must lie in 1-4095, not {pool}")
    return f"{pool:0{NAMESPACE_DIGITS}x}"


class PoolIds(Ids):
    """Opaque identifiers of one pool: ``<prefix>-<namespace><random hex>``, as long as v1's."""

    def __init__(self, rng: random.Random, pool: int, seen: set[str] | None = None) -> None:
        super().__init__(rng, seen)
        self.pool = pool
        self._space = namespace(pool)

    def new(self, prefix: str, length: int = 12) -> str:
        rest = length - NAMESPACE_DIGITS
        while True:
            token = f"{prefix}-{self._space}{self._rng.getrandbits(4 * rest):0{rest}x}"
            if token not in self._seen:
                self._seen.add(token)
                return token


class PoolNetwork(Network):
    """v1's AS catalogue, with addresses of one pool: ``2001:db8:<AS>:<subnet>:<pool>::<host>``."""

    def __init__(self, rng: random.Random, home_countries: tuple[str, ...], pool: int) -> None:
        super().__init__(rng, home_countries)
        namespace(pool)  # checks the range
        self.pool = pool

    def address(self, asn: Asn, subnet: int | None = None) -> str:
        while True:
            net = subnet if subnet is not None else self._rng.randrange(1, 0xFFFF)
            host = self._rng.randrange(1, 0xFFFF)
            ip = f"2001:db8:{self._index[asn.number] + 1:x}:{net:x}:{self.pool:x}::{host:x}"
            if ip not in self._used:
                self._used.add(ip)
                return ip


def pool_of_identifier(value: str) -> int | None:
    """The pool an identifier or address belongs to, or None if it carries none."""
    if value.startswith("2001:db8:"):
        head = value.split("::", 1)[0].split(":")
        return int(head[4], 16) if len(head) == 5 else None
    _, dash, token = value.partition("-")
    if not dash or len(token) <= NAMESPACE_DIGITS:
        return None
    try:
        return int(token[:NAMESPACE_DIGITS], 16)
    except ValueError:
        return None
