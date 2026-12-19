"""The ``world-v2`` generator: v1's bank with fresh scenarios, new customers and novel wave-3 families.

It reuses v1's machinery as it is (``rta.world.generator`` and ``rta.world.attacks``, unchanged, so
every v1 world stays byte-identical) and differs in four ways:

1. A world is named by a scenario identifier (``v2/cal/01``...), never by a seed; its internal seed
   is negative, so v1 can never build it (``rta.world.v2.scenarios``).
2. Identifiers and addresses come from the scenario's infrastructure pool (``rta.world.v2.infra``).
3. A cohort of genuine customers opens their accounts during the month (``rta.world.v2.onboarding``).
4. Waves 1 and 2 run v1's known playbooks with v1's crews and ring; wave 3 runs the novel families
   its manifest row names, with fresh infrastructure (``rta.world.v2.families``).

The output has v1's five files and fields, so the detector, the analyst feed and scoring read it
unchanged. Every v2 test world is refused before anything is built (``rta.world.v2.gate``).
"""

from __future__ import annotations

import hashlib
import json
import random
from typing import Any

import rta.world.generator as v1
from rta.world import attacks
from rta.world.config import WorldConfig, load_config
from rta.world.generator import WorldData, dumps_json, dumps_jsonl
from rta.world.v2 import families, onboarding
from rta.world.v2.gate import check_generation_allowed
from rta.world.v2.infra import PoolIds, PoolNetwork, namespace
from rta.world.v2.scenarios import GENERATOR_VERSION, Scenario, resolve


def bank_config() -> WorldConfig:
    """v1's bank (world.toml) with wave 3 emptied: waves 1 and 2, the population, the look-alikes and
    the attack constants stay v1's; wave 3 keeps its days and gets its campaigns from the manifest."""
    data = load_config().model_dump()
    waves = data["attacks"]["waves"]
    if [w["wave"] for w in waves] != [1, 2, 3]:
        raise AssertionError("world-v2 expects v1's three waves")
    waves[2]["campaigns"] = []
    for wave in waves[:2]:
        names = {spec["playbook"] for spec in wave["campaigns"]}
        if not names <= set(families.KNOWN_PLAYBOOKS):
            raise AssertionError(f"waves 1-2 must run only the known playbooks, not {sorted(names)}")
    return WorldConfig.model_validate(data)


def generate(scenario_id: str) -> WorldData:
    """Build one v2 world. A test scenario is refused before anything is built."""
    scenario = resolve(scenario_id)
    check_generation_allowed(scenario)
    return _build(scenario, bank_config())


def _build(scenario: Scenario, config: WorldConfig) -> WorldData:
    check_generation_allowed(scenario)  # again, for any caller that reaches here directly
    # Looked up on the module at call time, so the tests' builder guard (tests/reported_guard.py)
    # sees every v2 world too.
    b = v1.Builder(config, scenario.seed)
    _use_pool(b, scenario)
    v1.build_customers(b)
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
    episodes = v1.choose_lookalikes(b)
    single = {customer.account_id for _, customer, _, _ in episodes}
    shared = v1.choose_shared_lookalikes(b, single)
    taken = single | {c.account_id for e in shared for c in e.customers}
    cohort = onboarding.choose_cohort(b, scenario.id, taken)
    taken |= {o.customer.account_id for o in cohort}
    plan = attacks.plan(b, avoid=taken)
    used = taken | {c.victim.account_id for c in plan.campaigns}
    used |= {t.account_id for c in plan.campaigns for t in c.stuffing_targets}
    wave3 = families.plan_wave3(b, scenario.id, scenario.wave3_families, used)
    v1.build_benign(b)
    v1.build_lookalikes(b, episodes)
    v1.build_shared_lookalikes(b, shared)
    v1._settle_new_devices(b)
    v1._larger_sums(b)
    v1._new_device_payees(b, accounts)
    v1._end_sessions_at_resets(b)
    v1._apply_factor_switches(b)
    v1._forget_lost_phones(b)
    v1._follow_number_changes(b)
    v1._drop_orphan_payments(b)
    v1._keep_updated_fingerprints(b)
    onboarding.apply_cohort(b, scenario.id, cohort, accounts)
    attacks.emit(b, plan)
    families.emit_wave3(b, scenario.id, wave3)
    v1._respect_limits(b)
    return _finish(b, scenario, config, accounts, plan, wave3, cohort)


def _use_pool(b: v1.Builder, scenario: Scenario) -> None:
    """Replace the builder's identifier and address streams by the scenario's pool, before anything
    uses them (the six shared payees v1's builder made are drawn again from the pool)."""
    b.ids = PoolIds(random.Random(f"rta-world-v2:{scenario.id}:ids"), scenario.pool)
    b.network = PoolNetwork(
        random.Random(f"rta-world-v2:{scenario.id}:network"),
        tuple(b.config.world.home_countries),
        scenario.pool,
    )
    b.shared_payees = [b.ids.new("py") for _ in range(v1.SHARED_PAYEES)]


def _finish(
    b: v1.Builder,
    scenario: Scenario,
    config: WorldConfig,
    accounts: list[dict[str, Any]],
    plan: attacks.Plan,
    wave3: list[attacks.Campaign],
    cohort: list[onboarding.Onboarding],
) -> WorldData:
    """v1's envelope and campaign records for waves 1-2, the same records for wave 3."""
    world = v1._finish(b, config, accounts, plan)
    drafts = sorted(b.drafts, key=lambda d: (d.t, d.tiebreak))
    world.campaigns.extend(_wave3_truth(b, wave3, world.campaigns, drafts, world.events, world.labels))
    world.manifest = _manifest(b, scenario, config, world, cohort)
    return world


def _wave3_truth(
    b: v1.Builder,
    wave3: list[attacks.Campaign],
    earlier_records: list[dict[str, Any]],
    drafts: list[v1.Draft],
    events: list[dict[str, Any]],
    labels: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Campaign records of wave 3 in v1's format (rta.world.attacks.ground_truth), with completion
    events marked in ``labels``."""
    position = {id(d): i for i, d in enumerate(drafts)}
    threshold = b.config.attacks.completion_threshold_eur
    earlier: dict[str, set[str]] = {kind: set() for kind in attacks.INDICATOR_KINDS}
    for record in earlier_records:
        for kind, values in record["indicators"].items():
            earlier[kind].update(values)
    records = []
    for campaign in wave3:
        ordered = sorted(campaign.drafts, key=lambda d: position[id(d)])
        completion = attacks._completion(ordered, campaign.indicators["payee_ids"], threshold)
        if completion is None:
            raise AssertionError(f"campaign {campaign.campaign_id} never completes")
        index, kind = completion
        labels[position[id(ordered[index])]]["is_completion_event"] = True
        event_ids = [events[position[id(d)]]["event_id"] for d in ordered]
        records.append(
            {
                "campaign_id": campaign.campaign_id,
                "playbook": campaign.playbook,
                "wave": campaign.wave,
                "crew": campaign.crew,
                "ring_id": None,
                "victim_account_id": campaign.victim.account_id,
                "start_ts": events[position[id(ordered[0])]]["ts"],
                "end_ts": events[position[id(ordered[-1])]]["ts"],
                "completion": {
                    "event_id": event_ids[index],
                    "kind": kind,
                    "step_idx": ordered[index].step_idx,
                },
                "analyst_confirmed": False,
                "confirmed_at": None,
                "online_banking_frozen_at": (
                    attacks._ts(b.config.world.start, campaign.frozen_at)
                    if campaign.frozen_at is not None
                    else None
                ),
                "attacker_factors": list(families.FAMILIES[campaign.playbook].attacker_factors),
                "indicators": {kind: list(values) for kind, values in campaign.indicators.items()},
                "reused_indicators": {
                    kind: [v for v in values if v in earlier[kind]]
                    for kind, values in campaign.indicators.items()
                },
                "event_ids": event_ids,
            }
        )
    return records


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def config_digest(config: WorldConfig, scenario: Scenario) -> str:
    """What fixes a v2 world besides its seed and pool: the bank config, the wave-3 families and
    their parameters, and the onboarding constants."""
    fam = {
        name: {"split": f.split, "victim_mfa": f.victim_mfa, "reach_hours": f.reach_hours,
               "start_hours": f.start_hours, "attacker_factors": f.attacker_factors}
        for name, f in sorted(families.FAMILIES.items())
    }  # fmt: skip
    payload = {
        "bank": json.loads(config.model_dump_json()),
        "wave3_families": list(scenario.wave3_families),
        "families": fam,
        "known_playbooks": families.KNOWN_PLAYBOOKS,
        "cohort": {"size": onboarding.COHORT_SIZE, "days": onboarding.ONBOARDING_DAYS},
    }
    return _sha(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())


def _manifest(
    b: v1.Builder,
    scenario: Scenario,
    config: WorldConfig,
    world: WorldData,
    cohort: list[onboarding.Onboarding],
) -> dict[str, Any]:
    channels: dict[str, int] = {}
    for event in world.events:
        channels[event["channel"]] = channels.get(event["channel"], 0) + 1
    return {
        "generator_version": GENERATOR_VERSION,
        "scenario": scenario.id,
        "split": scenario.split,
        "seed": scenario.seed,
        "infrastructure_pool": scenario.pool,
        "infrastructure_namespace": namespace(scenario.pool),
        "config_sha256": config_digest(config, scenario),
        "start": config.world.start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "days": config.world.days,
        "customers": len(world.accounts),
        "new_customers": onboarding.manifest_rows(cohort),
        "wave3_families": list(scenario.wave3_families),
        "events": len(world.events),
        "events_by_channel": dict(sorted(channels.items())),
        "attack_events": sum(1 for label in world.labels if label["is_attack"]),
        "campaigns": len(world.campaigns),
        "sha256": {
            "accounts.jsonl": _sha(dumps_jsonl(world.accounts)),
            "events.jsonl": _sha(dumps_jsonl(world.events)),
            "labels.jsonl": _sha(dumps_jsonl(world.labels)),
            "campaigns.json": _sha(dumps_json(world.campaigns)),
        },
    }
