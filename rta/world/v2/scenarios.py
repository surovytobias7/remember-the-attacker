"""The v2 scenarios: identifiers, internal seeds, infrastructure pools and wave-3 families.

``docs/v2-protocol.md`` reserves **v2/cal/01-08** for calibration and **v2/test/01-20** for one
paired evaluation, as identifiers of a separate generator version (``world-v2``), never aliases
for v1 seeds. The committed manifests in ``manifests/`` record, for every scenario, its internal
seed, its infrastructure pool and the novel families its wave 3 runs. ``check_manifests`` is the
overlap check: it fails when calibration and test share a world, a seed, a novel family or an
infrastructure pool, and when anything in the manifests disagrees with the code. It reads metadata
only and never builds a world.

Internal seeds are negative: v2/cal/NN is ``-(20000 + NN)`` and v2/test/NN is ``-(21000 + NN)``.
The v1 generator refuses every negative seed (``rta.world.generator.check_seed``), so no v1 command
can build a world from a v2 seed, and no v2 seed can equal a v1 seed (tuning 0-1, burned 2,
reported 3-22, development 100-399, or any other non-negative seed). Every random stream of a v2
world is keyed by a string: v1's builder and attack streams contain the seed, and the v2 streams
(pool identifiers and addresses, new customers, wave 3) contain the scenario identifier. So no
stream is shared with a v1 world, a negative seed never shares one with its positive counterpart,
and no two scenarios share one.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from importlib import resources
from typing import Any, Literal

from rta.seeds import BURNED_SEEDS, REPORTED_SEEDS, TUNING_SEEDS

GENERATOR_VERSION = "world-v2"
MANIFEST_SCHEMA = "rta-world-v2-manifest-v1"

Split = Literal["cal", "test"]
SPLITS: tuple[Split, ...] = ("cal", "test")
SCENARIO_COUNT: dict[str, int] = {"cal": 8, "test": 20}
MANIFEST_FILES: dict[str, str] = {"cal": "calibration.json", "test": "test.json"}
# Internal seed of scenario NN of a split: -(base + NN).
SEED_BASE: dict[str, int] = {"cal": 20_000, "test": 21_000}
# Infrastructure pool of scenario NN of a split: base + NN. Pools are at most 0xfff (three hex
# digits of every identifier, see rta.world.v2.infra).
POOL_BASE: dict[str, int] = {"cal": 0, "test": 100}
# How many wave-3 campaigns every v2 world runs (as many as v1's held-out wave).
WAVE3_CAMPAIGNS = 5

# The v1 seeds the protocol names, which a v2 seed must never equal (docs/evaluation-protocol.md):
# tuning, burned, reported and the development range.
DEVELOPMENT_SEEDS = tuple(range(100, 400))
V1_RESERVED_SEEDS = frozenset({*TUNING_SEEDS, *BURNED_SEEDS, *REPORTED_SEEDS, *DEVELOPMENT_SEEDS})

_ID = re.compile(r"v2/(cal|test)/([0-9]{2})")


class ManifestError(ValueError):
    """The committed manifests disagree with each other or with the code."""


class UnknownScenarioError(ValueError):
    """Not a v2 scenario identifier (exactly ``v2/cal/01``-``v2/cal/08`` or ``v2/test/01``-``v2/test/20``)."""


@dataclass(frozen=True)
class Scenario:
    id: str
    split: Split
    index: int
    seed: int
    pool: int
    wave3_families: tuple[str, ...]


def scenario_id(split: str, index: int) -> str:
    return f"v2/{split}/{index:02d}"


def expected_seed(split: str, index: int) -> int:
    return -(SEED_BASE[split] + index)


def expected_pool(split: str, index: int) -> int:
    return POOL_BASE[split] + index


def parse_id(text: str) -> tuple[Split, int]:
    """The split and index of a canonical scenario identifier; anything else is refused."""
    match = _ID.fullmatch(text) if isinstance(text, str) else None
    if match is None:
        raise UnknownScenarioError(f"not a v2 scenario: {text!r} (examples: v2/cal/01, v2/test/20)")
    split, index = match.group(1), int(match.group(2))
    if not 1 <= index <= SCENARIO_COUNT[split]:
        raise UnknownScenarioError(
            f"not a v2 scenario: {text!r} (v2/{split}/ runs from 01 to {SCENARIO_COUNT[split]:02d})"
        )
    return split, index  # type: ignore[return-value]


def is_held_out(text: str) -> bool:
    """Whether ``text`` names a v2 test scenario; decided from the identifier alone."""
    return parse_id(text)[0] == "test"


def held_out_seeds() -> frozenset[int]:
    """The internal seeds of every v2 test world, from the formula alone (no manifest needed)."""
    return frozenset(expected_seed("test", i) for i in range(1, SCENARIO_COUNT["test"] + 1))


def read_manifest(split: str) -> dict[str, Any]:
    text = resources.files("rta.world.v2").joinpath("manifests", MANIFEST_FILES[split]).read_text("utf-8")
    return json.loads(text, object_pairs_hook=_no_repeated_keys)


def _no_repeated_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ManifestError(f"repeated key in a v2 manifest: {sorted(k for k in keys if keys.count(k) > 1)}")
    return dict(pairs)


def load_scenarios(manifests: dict[str, dict[str, Any]] | None = None) -> tuple[Scenario, ...]:
    """Every scenario of both manifests, after the overlap check."""
    manifests = manifests if manifests is not None else {split: read_manifest(split) for split in SPLITS}
    check_manifests(manifests)
    return tuple(
        Scenario(
            id=row["id"],
            split=split,
            index=parse_id(row["id"])[1],
            seed=row["seed"],
            pool=row["infrastructure_pool"],
            wave3_families=tuple(row["wave3_families"]),
        )
        for split in SPLITS
        for row in manifests[split]["scenarios"]
    )


def resolve(text: str) -> Scenario:
    """The scenario a canonical identifier names."""
    parse_id(text)
    return next(s for s in load_scenarios() if s.id == text)


def calibration_scenarios() -> tuple[Scenario, ...]:
    return tuple(s for s in load_scenarios() if s.split == "cal")


def check_manifests(manifests: dict[str, dict[str, Any]]) -> None:
    """The overlap check. Raises ``ManifestError`` unless all of these hold:

    1. Both manifests have the schema, the generator version and their split, and list exactly
       their scenario identifiers once each.
    2. Every seed and pool follows the formula; seeds and pools are unique across both splits,
       negative (seeds) and outside every v1 seed the protocol names.
    3. Each split declares novel families that the family registry (rta.world.v2.families) gives
       to that split and only to it; calibration and test share none, and none is a v1 playbook
       or one of the known playbooks waves 1 and 2 repeat.
    4. Every scenario's wave 3 runs ``WAVE3_CAMPAIGNS`` campaigns, all of its own split's
       families, and every declared family is used by some scenario of its split.
    5. The infrastructure namespaces of all pools are distinct (rta.world.v2.infra).
    """
    from rta.world.config import PLAYBOOKS
    from rta.world.v2.families import FAMILIES, KNOWN_PLAYBOOKS
    from rta.world.v2.infra import namespace

    if set(manifests) != set(SPLITS):
        raise ManifestError(f"need exactly the manifests {SPLITS}, got {sorted(manifests)}")
    seeds: dict[int, str] = {}
    pools: dict[int, str] = {}
    ids: set[str] = set()
    declared: dict[str, set[str]] = {}
    for split in SPLITS:
        manifest = manifests[split]
        if not isinstance(manifest, dict):
            raise ManifestError(f"the {split} manifest is not an object")
        expected_keys = {"schema", "generator_version", "split", "novel_families", "scenarios"}
        if set(manifest) != expected_keys:
            raise ManifestError(f"the {split} manifest needs exactly the keys {sorted(expected_keys)}")
        if manifest["schema"] != MANIFEST_SCHEMA:
            raise ManifestError(
                f"the {split} manifest has schema {manifest['schema']!r}, not {MANIFEST_SCHEMA!r}"
            )
        if manifest["generator_version"] != GENERATOR_VERSION:
            raise ManifestError(
                f"the {split} manifest is for {manifest['generator_version']!r}, not {GENERATOR_VERSION!r}"
            )
        if manifest["split"] != split:
            raise ManifestError(f"the {MANIFEST_FILES[split]} manifest says split {manifest['split']!r}")
        families = manifest["novel_families"]
        if not _names(families) or len(families) != len(set(families)):
            raise ManifestError(f"the {split} manifest must list each novel family once")
        declared[split] = set(families)
        rows = manifest["scenarios"]
        if not isinstance(rows, list):
            raise ManifestError(f"the {split} manifest's scenarios must be a list")
        row_ids = [row.get("id") if isinstance(row, dict) else None for row in rows]
        wanted = [scenario_id(split, i) for i in range(1, SCENARIO_COUNT[split] + 1)]
        if row_ids != wanted:
            raise ManifestError(f"the {split} manifest must list exactly {wanted[0]}-{wanted[-1]} in order")
        used: set[str] = set()
        for row in rows:
            if set(row) != {"id", "seed", "infrastructure_pool", "wave3_families"}:
                raise ManifestError(
                    f"{row['id']}: needs exactly id, seed, infrastructure_pool, wave3_families"
                )
            sid, seed, pool = row["id"], row["seed"], row["infrastructure_pool"]
            if sid in ids:
                raise ManifestError(f"{sid} appears in more than one manifest")
            ids.add(sid)
            index = parse_id(sid)[1]
            for value, what in ((seed, "seed"), (pool, "infrastructure_pool")):
                if type(value) is not int:
                    raise ManifestError(f"{sid}: {what} must be an integer")
            if seed != expected_seed(split, index):
                raise ManifestError(f"{sid}: seed {seed} is not {expected_seed(split, index)}")
            if seed >= 0 or seed in V1_RESERVED_SEEDS:
                raise ManifestError(f"{sid}: seed {seed} could be a v1 seed")
            if seed in seeds:
                raise ManifestError(f"{sid} and {seeds[seed]} share seed {seed}")
            seeds[seed] = sid
            if pool != expected_pool(split, index) or not 1 <= pool <= 0xFFF:
                raise ManifestError(f"{sid}: infrastructure pool {pool} is not {expected_pool(split, index)}")
            if pool in pools:
                raise ManifestError(f"{sid} and {pools[pool]} share infrastructure pool {pool}")
            pools[pool] = sid
            wave3 = row["wave3_families"]
            if not _names(wave3) or len(wave3) != WAVE3_CAMPAIGNS:
                raise ManifestError(f"{sid}: wave 3 must run {WAVE3_CAMPAIGNS} campaigns")
            strays = sorted(set(wave3) - declared[split])
            if strays:
                raise ManifestError(f"{sid}: wave 3 runs families its split does not declare: {strays}")
            used.update(wave3)
        unused = sorted(declared[split] - used)
        if unused:
            raise ManifestError(f"the {split} manifest declares families no scenario runs: {unused}")
    shared = sorted(declared["cal"] & declared["test"])
    if shared:
        raise ManifestError(f"calibration and test share novel families: {shared}")
    for split in SPLITS:
        for name in sorted(declared[split]):
            if name in PLAYBOOKS or name in KNOWN_PLAYBOOKS or name == "A1-stuffing":
                raise ManifestError(f"novel family {name!r} is a v1 or known playbook")
            family = FAMILIES.get(name)
            if family is None:
                raise ManifestError(f"novel family {name!r} has no implementation")
            if family.split != split:
                raise ManifestError(f"novel family {name!r} belongs to {family.split}, not {split}")
    registry = {split: {n for n, f in FAMILIES.items() if f.split == split} for split in SPLITS}
    for split in SPLITS:
        if registry[split] != declared[split]:
            raise ManifestError(
                f"the {split} manifest declares {sorted(declared[split])}, the code {sorted(registry[split])}"
            )
    spaces = [namespace(pool) for pool in pools]
    if len(set(spaces)) != len(spaces):
        raise ManifestError("two infrastructure pools share a namespace")


def _names(value: Any) -> bool:
    """Whether ``value`` is a list of family names (strings), as the manifests need."""
    return isinstance(value, list) and all(isinstance(name, str) for name in value)
