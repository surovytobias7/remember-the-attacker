"""The tuning freeze record: the values the freeze commit fixes, in one file that code reads.

The evaluation protocol asks the tuning freeze commit to fix many values: every arm's τ per
backend, the settle time, the poll sample, the probes, the measured costs, the allocation, the
available budget, N_live, the named month, the end date, the confirmatory backend and world lists
and more (``docs/tuning-freeze.md``, section 1). Under decision 5 (a) the freeze commit is the merge
commit of a record-only PR, tagged ``tuning-freeze``, that adds ``RECORD_PATH``. The file is absent
until then. See ``docs/freeze-record.md`` for its fields.

The record is also the **gate**. The reported seeds 3-22 stay refused while no record exists, and
also while the record is invalid. A valid record unlocks the reported seeds that its world lists
name, and only those (``unlocked_seeds``). ``rta.world.generator.check_seed`` asks that function,
and every other refusal of a reported seed goes through ``check_seed``. The burned seed 2
(``rta.seeds.BURNED_SEEDS``) is never unlocked: no world list may name it.

A record is **valid** only when all of these hold:

1. The file is UTF-8 JSON with no repeated key. Every field is present with the right type, and
   the file has no field the schema does not name (pydantic, strict, ``extra="forbid"``). A
   boolean or a float is never taken for an integer, also where only certain integers are allowed.
2. Its values agree with each other and with the protocol: the allocation is 1.25 times the cost,
   rounded up; the available budget is the cap minus the calls used, the reserve of 500 and two
   allocations, and N_live allocations fit in it. The settle time is at least twice the longest
   time-to-searchable and at least the last tuning wait. Every confirmatory world list (the
   primary test and H2-H6) is FakeMeko over all of seeds 3-22, whatever N_live is (step 5 as the
   owner's decision of 13 Dec 2026 amends it; "A fixed family of five tests"). Arm C's descriptive
   live replication runs from seed 3 on and fits in the available budget (step 6). No list names
   the burned seed 2.
3. Its values agree with the code: the generator version and the golden digests of seeds 0 and 1
   (both worlds are generated and hashed), the model pin's digest and the pin's retry schedule.

A record that fails any check raises ``FreezeRecordError``, so a hand edit that breaks it locks
the reported seeds again rather than unlocking something. No environment variable can point the
code at another record.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, model_validator

from rta.seeds import BURNED_SEEDS, LIVE_REPLICATION_START, REPORTED_RANGE, REPORTED_SEEDS

RECORD_PATH = Path(__file__).with_name("tuning-freeze.json")
SCHEMA = "rta-tuning-freeze-v1"

ArmName = Literal["B0", "A", "B", "C", "D", "D-naive"]
MEMORY_ARMS = ("B", "C", "D", "D-naive")  # the arms that read and write Meko
Backend = Literal["none", "fake", "live"]  # "none": an arm with no memory, the same on both backends
WorldBackend = Literal["fake", "live"]
Contrast = Literal["primary", "H2", "H3", "H4", "H5", "H6"]
CONTRASTS: tuple[str, ...] = ("primary", "H2", "H3", "H4", "H5", "H6")
# The metered buckets that step 1 ("Cost") names, as the quota ledger counts them. The ledger also
# meters buckets that no arm uses (``kb_upload``, the demo's playbook uploads), and those are not
# part of an arm's cost.
BUCKETS: tuple[str, ...] = ("context_search", "kb_search", "memory_add", "memory_search", "turns")
REPORTED = REPORTED_SEEDS  # rta.seeds, which imports nothing, so the generator is not imported
DEVELOPMENT_RESERVE = 500  # step 3
REPEAT_ALLOCATIONS = 2  # step 3
# The named month (step 3): January 2027, by the owner's decision of 13 Dec 2026 ("The named month
# is January 2027, with the polls made in December 2026").
NAMED_MONTH = "2027-01"
N_LIVE_CHOICES = frozenset({0, 8, 10, 15, 20})  # step 4; 0: none fits
TUNING_FP_BUDGET = Fraction(5, 100)  # "Operating point": at most 5% of the pooled benign cohort
MODEL_ARMS = ("A", "B", "C", "D", "D-naive")  # the arms whose agents are the model
MIN_M = 10  # "Poll budget": M, memories per turn, is at least 10
MEKO_RETRIES = 3  # "Failed calls and usage limits": up to 3 times with the same input

Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Count = Annotated[int, Field(ge=0)]
Text = Annotated[str, Field(min_length=1)]


def _one_of(allowed: frozenset[int]):
    """An integer that must be one of ``allowed``. ``Literal[0, 1]`` would also take ``false``,
    ``true`` and ``0.0`` from JSON, because they compare equal; a strict int refuses them first."""

    def check(value: int) -> int:
        if value not in allowed:
            raise ValueError(f"must be one of {', '.join(map(str, sorted(allowed)))}")
        return value

    return AfterValidator(check)


def _true(value: bool) -> bool:
    if value is not True:
        raise ValueError("must be true")
    return value


class FreezeRecordError(ValueError):
    """The record exists but is not valid; the reported seeds stay refused."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class TauFit(_Strict):
    """One arm's τ on one backend, fitted on the pooled benign cohorts of tuning worlds 0 and 1."""

    arm: ArmName
    backend: Backend
    tau: Annotated[int, Field(ge=1, le=101)]  # the cutoff grid; 101 never flags
    tuning_benign_fp_customers: Count
    tuning_benign_cohort: Annotated[int, Field(ge=1)]


class Settle(_Strict):
    """The settle time (L3, L11, L12) and what it came from."""

    seconds: Annotated[int, Field(ge=1)]
    assumption_held: bool  # the settle-time assumption held in every live tuning run
    longest_time_to_searchable_seconds: Annotated[float, Field(ge=0)] | None
    # In seconds as the tuning log holds it (``rta searchable``'s ``last_wait_seconds``): a wait is
    # twice a measured time, so it is rarely whole. A whole number is taken too.
    last_tuning_wait_seconds: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None

    @model_validator(mode="after")
    def _at_least(self) -> Settle:
        longest, last_wait = self.longest_time_to_searchable_seconds, self.last_tuning_wait_seconds
        if self.assumption_held and longest is None:
            raise ValueError("an assumption that held needs the longest time-to-searchable")
        if self.assumption_held and last_wait is None:
            raise ValueError("an assumption that held needs the last tuning wait")
        # "Measuring time-to-searchable": the frozen settle time is at least twice the longest time
        # and at least the last tuning wait, whether the assumption held or not.
        if longest is not None and self.seconds < 2 * longest:
            raise ValueError("the settle time is less than twice the longest time-to-searchable")
        if last_wait is not None and self.seconds < last_wait:
            raise ValueError("the settle time is less than the last tuning wait")
        return self


class Poll(_Strict):
    """The time-to-searchable sample (L5, L6, L8)."""

    # 0 when the poll budget left no room for a poll (docs/time-to-searchable.md, "The poll
    # budget"): no live tuning run was measured, and the settle-time assumption failed.
    S: Count
    M: Annotated[int, Field(ge=MIN_M)]
    worst_case_per_bucket: dict[str, Count]
    writes_measured: Count
    turns_measured: Count
    portal_meters: dict[Text, bool]  # per poll tool: whether the portal meters it


class Probe(_Strict):
    """One fixed probe search (L2)."""

    datapack: Text
    tool: Text
    query: Text
    top_k: Annotated[int, Field(ge=1)]


class TuningCost(_Strict):
    """One bucket's count on each tuning world: the larger of the ledger's and the portal's
    increase over that world's isolated run, polls subtracted (step 1)."""

    world_0: Count
    world_1: Count

    @property
    def cost(self) -> int:
        return max(self.world_0, self.world_1)


class Budget(_Strict):
    """One bucket's available budget in the named month (step 3)."""

    cap: Count
    used_at_freeze: Count  # the larger of the ledger's and the portal's count
    reserve: Annotated[int, _one_of(frozenset({DEVELOPMENT_RESERVE}))]
    available: int  # may be negative: then no world fits


def _reported_seed(seed: int) -> int:
    """A seed of a world list: one of the reported seeds 3-22, and never the burned seed 2."""
    if seed in BURNED_SEEDS:
        raise ValueError(f"seed {seed} is burned and never a reported world")
    if seed not in REPORTED_SEEDS:
        raise ValueError(f"seed {seed} is not a reported seed ({REPORTED_RANGE})")
    return seed


class WorldList(_Strict):
    backend: WorldBackend
    seeds: list[Annotated[int, AfterValidator(_reported_seed)]]

    @model_validator(mode="after")
    def _distinct(self) -> WorldList:
        if not self.seeds:
            raise ValueError("a world list is never empty")
        if len(set(self.seeds)) != len(self.seeds) or self.seeds != sorted(self.seeds):
            raise ValueError("a world list names each seed once, in seed order")
        return self


class Generator(_Strict):
    version: Text
    golden_digests: dict[Literal["0", "1"], Sha256]


class MekoRetry(_Strict):
    """The Meko retry schedule (F2)."""

    waits_seconds: list[Count]
    rate_limit_wait_seconds: Count
    retried: Text
    not_retried: Text

    @model_validator(mode="after")
    def _three(self) -> MekoRetry:
        if len(self.waits_seconds) != MEKO_RETRIES:
            raise ValueError(f"the Meko retry schedule has {MEKO_RETRIES} waits")
        return self


class Retry(_Strict):
    model: dict[str, Any]  # equal to model_pin.json's "retry"
    meko: MekoRetry


class HashExclusions(_Strict):
    """The parts left out of the configuration hash (M5)."""

    left_out: list[Text]
    no_backend_value_in_prompts: Annotated[bool, AfterValidator(_true)]


class ModelUsage(_Strict):
    """One model-using arm's usage on one tuning world (step 4, A12, B8)."""

    arm: ArmName
    seed: Annotated[int, _one_of(frozenset({0, 1}))]
    calls: Count
    input_tokens: Count
    output_tokens: Count
    usage_limit_pauses: Count


class FreezeRecord(_Strict):
    schema_: Literal["rta-tuning-freeze-v1"] = Field(alias="schema")
    generator: Generator
    model_pin_sha256: Sha256
    taus: list[TauFit]
    settle: Settle
    poll: Poll
    probes: list[Probe]
    costs: dict[str, TuningCost]
    allocation: dict[str, Count]
    budget: dict[str, Budget]
    n_live: Annotated[int, _one_of(N_LIVE_CHOICES)]
    named_month: Annotated[str, Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]
    end_date: datetime
    confirmatory: dict[Contrast, WorldList]
    live_replication: WorldList | None
    model_usage: list[ModelUsage]
    live_world_hours: Annotated[float, Field(gt=0)] | None  # wall-clock estimate per live world
    retry: Retry
    hash_exclusions: HashExclusions

    def tau(self, arm: str, backend: str) -> int:
        """The frozen τ of ``arm`` on ``backend`` (``fake`` or ``live``). Arms B0 and A make no
        Meko call, so their one τ serves both backends."""
        if arm not in MEMORY_ARMS:
            backend = "none"
        for fit in self.taus:
            if fit.arm == arm and fit.backend == backend:
                return fit.tau
        raise KeyError(f"the freeze record has no τ for arm {arm} on backend {backend}")

    @property
    def reported_seeds(self) -> frozenset[int]:
        """Every reported seed a world list names: the seeds the record unlocks."""
        lists = [*self.confirmatory.values(), *([self.live_replication] if self.live_replication else [])]
        return frozenset(seed for world_list in lists for seed in world_list.seeds)

    @model_validator(mode="after")
    def _consistent(self) -> FreezeRecord:
        _check_taus(self)
        for name, keys in (("costs", self.costs), ("allocation", self.allocation), ("budget", self.budget)):
            if set(keys) != set(BUCKETS):
                raise ValueError(f"{name} must name exactly the buckets {', '.join(BUCKETS)}")
        if not set(self.poll.worst_case_per_bucket) <= set(BUCKETS):
            raise ValueError("poll.worst_case_per_bucket names an unknown bucket")
        if self.poll.S == 0 and (
            self.poll.writes_measured
            or self.poll.turns_measured
            or self.settle.longest_time_to_searchable_seconds is not None
        ):
            raise ValueError("with S = 0 no write or turn was measured, and no time-to-searchable")
        if self.poll.S == 0 and self.settle.assumption_held:
            raise ValueError(
                "with S = 0 no live tuning run was measured, so the settle-time assumption failed"
            )
        if not self.probes:
            raise ValueError("the record names the probe searches")
        if not self.hash_exclusions.left_out:
            raise ValueError("the record names the parts left out of the hash")
        for bucket in BUCKETS:
            cost, allocation, budget = self.costs[bucket].cost, self.allocation[bucket], self.budget[bucket]
            if (
                allocation != (cost * 5 + 3) // 4
            ):  # 1.25 times the cost, rounded up, in integers (no float overflow)
                raise ValueError(f"the allocation of {bucket} is not 1.25 times its cost {cost}, rounded up")
            held = DEVELOPMENT_RESERVE + REPEAT_ALLOCATIONS * allocation
            expected = budget.cap - budget.used_at_freeze - held
            if budget.available != expected:
                raise ValueError(f"the available budget of {bucket} is not the cap minus the used calls, "
                                 "the reserve and two allocations")  # fmt: skip
            if self.n_live > 0 and self.n_live * allocation > budget.available:  # 0: none fits
                raise ValueError(f"{self.n_live} allocations do not fit in the available budget of {bucket}")
        _check_month(self)
        _check_worlds(self)
        _check_usage(self)
        return self


def _check_taus(record: FreezeRecord) -> None:
    pairs = [(fit.arm, fit.backend) for fit in record.taus]
    if len(set(pairs)) != len(pairs):
        raise ValueError("each arm has one τ per backend")
    for arm, backend in pairs:
        if (arm in MEMORY_ARMS) == (backend == "none"):
            raise ValueError(f"arm {arm} cannot have a τ on backend {backend!r}")
    for arm in ("B0", "A"):
        if (arm, "none") not in pairs:
            raise ValueError(f"the record has no τ for arm {arm}")
    for arm in MEMORY_ARMS:
        if (arm, "fake") not in pairs:
            raise ValueError(f"the record has no τ for arm {arm} on FakeMeko")
    if record.live_replication is not None and ("C", "live") not in pairs:
        raise ValueError("the live replication needs τ(C, live)")
    # Every fit pools the same two tuning worlds, so every τ has the same benign cohort.
    if len({fit.tuning_benign_cohort for fit in record.taus}) > 1:
        raise ValueError("every τ is fitted on the same pooled benign cohort of tuning worlds 0 and 1")
    for fit in record.taus:
        if fit.tuning_benign_fp_customers > fit.tuning_benign_cohort:
            raise ValueError(f"τ({fit.arm}, {fit.backend}) flags more benign customers than its cohort has")
        # τ is the smallest cutoff within the budget, or 101 (never flags) if none is.
        within = fit.tuning_benign_fp_customers <= TUNING_FP_BUDGET * fit.tuning_benign_cohort
        if fit.tau < 101 and not within:
            raise ValueError(f"τ({fit.arm}, {fit.backend}) flags more than 5% of the benign cohort")
        if fit.tau == 101 and fit.tuning_benign_fp_customers != 0:
            raise ValueError(f"τ({fit.arm}, {fit.backend}) = 101 never flags, so it has no false positive")


def _check_month(record: FreezeRecord) -> None:
    if record.named_month != NAMED_MONTH:
        raise ValueError(f"the named month is {NAMED_MONTH}")
    if record.end_date.tzinfo is None or record.end_date.utcoffset() != UTC.utcoffset(None):
        raise ValueError("the end date is a UTC time (with a Z or +00:00 offset)")
    if record.end_date.strftime("%Y-%m") != record.named_month:
        raise ValueError("the end date lies in the named month")


def _check_worlds(record: FreezeRecord) -> None:
    if set(record.confirmatory) != set(CONTRASTS):
        raise ValueError(f"the record has a world list for each of {', '.join(CONTRASTS)}")
    # Step 5 (the owner's decision of 13 Dec 2026): the primary test and H2 run on FakeMeko over all
    # twenty worlds, whatever N_live is. H3, H4 and H6 run on FakeMeko over all twenty, and H5 uses
    # all twenty ("A fixed family of five tests"). N_live is only reported.
    for name in CONTRASTS:
        world_list = record.confirmatory[name]
        if world_list.backend != "fake" or world_list.seeds != list(REPORTED):
            raise ValueError(f"the world list of {name} is FakeMeko over seeds {REPORTED_RANGE}")
    # Step 6: arm C's descriptive live replication, from seed 3 on, within the available budget.
    replication = record.live_replication
    if replication is not None:
        count = len(replication.seeds)
        start = LIVE_REPLICATION_START
        if replication.backend != "live" or replication.seeds != list(range(start, start + count)):
            raise ValueError(f"the live replication runs live from seed {start} on, in seed order")
        for bucket in BUCKETS:
            if count * record.allocation[bucket] > record.budget[bucket].available:
                raise ValueError(f"the live replication does not fit in the available budget of {bucket}")


def _check_usage(record: FreezeRecord) -> None:
    # Step 4: each model-using arm's model usage on each tuning world, once.
    pairs = [(usage.arm, usage.seed) for usage in record.model_usage]
    expected = {(arm, seed) for arm in MODEL_ARMS for seed in (0, 1)}
    if len(set(pairs)) != len(pairs) or set(pairs) != expected:
        raise ValueError(
            "model_usage has one entry per model-using arm (A, B, C, D, D-naive) and tuning world"
        )


def model_pin_digest() -> str:
    """The digest the record holds for ``rta/detect/model_pin.json``: SHA-256 of its canonical JSON
    (sorted keys, no spaces), so a line-ending change on checkout does not alter it."""
    from rta.detect.model_pin import PIN_FILE

    pin = json.loads(PIN_FILE.read_text("utf-8"))
    return hashlib.sha256(json.dumps(pin, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def world_digest(seed: int) -> str:
    """The golden digest of a generated world: SHA-256 of the canonical JSON of its manifest's file
    digests (as ``tests/test_world.py`` computes it)."""
    from rta.world import generate

    manifest = generate(seed).manifest
    return hashlib.sha256(json.dumps(manifest["sha256"], sort_keys=True).encode()).hexdigest()


def _no_repeated_keys(pairs: Iterable[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise FreezeRecordError(f"the key {key!r} appears twice")
        out[key] = value
    return out


def _check_code(record: FreezeRecord) -> None:
    from rta.detect.model_pin import PIN_FILE
    from rta.world.generator import GENERATOR_VERSION

    if record.generator.version != GENERATOR_VERSION:
        raise FreezeRecordError(
            f"the record's generator version {record.generator.version!r} is not the code's "
            f"{GENERATOR_VERSION!r}"
        )
    if set(record.generator.golden_digests) != {"0", "1"}:
        raise FreezeRecordError("the record holds the golden digests of seeds 0 and 1")
    for key, expected in sorted(record.generator.golden_digests.items()):
        if world_digest(int(key)) != expected:
            raise FreezeRecordError(f"the golden digest of seed {key} does not match the generated world")
    if record.model_pin_sha256 != model_pin_digest():
        raise FreezeRecordError("the record's model pin digest does not match rta/detect/model_pin.json")
    if record.retry.model != json.loads(PIN_FILE.read_text("utf-8"))["retry"]:
        raise FreezeRecordError("the record's model retry schedule is not the pin's")


# Verified records by their bytes: generating the two tuning worlds once per process is enough.
_verified: dict[bytes, FreezeRecord] = {}


def parse_record(raw: bytes) -> FreezeRecord:
    """Validate a record's bytes (checks 1-3 of the module docstring); raise FreezeRecordError."""
    if raw in _verified:
        return _verified[raw]
    try:
        record = _parse(raw)
    except FreezeRecordError as exc:
        raise FreezeRecordError(f"the tuning freeze record is not valid: {exc}") from None
    _verified[raw] = record
    return record


def _parse(raw: bytes) -> FreezeRecord:
    try:
        text = raw.decode("utf-8")
        json.loads(text, object_pairs_hook=_no_repeated_keys)
    except FreezeRecordError:
        raise
    except (ValueError, RecursionError) as exc:  # bad UTF-8 or JSON, an integer too long, too deep
        raise FreezeRecordError(f"not UTF-8 JSON that can be read: {exc}") from None
    try:
        record = FreezeRecord.model_validate_json(text, strict=True)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in error['loc']) or 'record'}: {error['msg']}" for error in exc.errors()
        )
        raise FreezeRecordError(problems) from None
    _check_code(record)
    return record


def load_record(path: Path | None = None) -> FreezeRecord | None:
    """The valid freeze record, or ``None`` while it does not exist (before the freeze). A record
    that exists but is not valid raises ``FreezeRecordError``. ``path`` is for tests and tools;
    the code reads ``RECORD_PATH``."""
    target = RECORD_PATH if path is None else path
    try:
        raw = target.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise FreezeRecordError(f"the tuning freeze record cannot be read: {exc.strerror or exc}") from None
    return parse_record(raw)


def unlocked_seeds() -> frozenset[int]:
    """The gate: the reported seeds that may be generated and run. Empty before the freeze;
    after it, the seeds the valid record's world lists name. Raises ``FreezeRecordError`` for a
    record that is not valid, so a broken record never unlocks anything."""
    record = load_record()
    return frozenset() if record is None else record.reported_seeds
