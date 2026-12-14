"""Stress variants of the synthetic world: harder for shared memory, closer to published evidence.

A stress variant is a descriptive sensitivity analysis (docs/stress-worlds.md), not a new version
of the main world. ``generate`` builds the main world unchanged (``world-v1.1``), and nothing here
is called from it. A variant changes two things that the realism research (PR #30,
``docs/research/world-realism.md``: rows W5-W8, W10 and W6, proposals P4 and P2) found to favour
memory, and may change a third, the ring's link (below):

* **Reuse across victims.** The main world reuses each piece of a crew's wave-1 infrastructure in
  wave 2 with ``reuse_prob`` 0.5, a design choice no source supports with a rate. A variant
  generates with its own ``reuse_prob``. The ring's structural link to wave 1 does not depend on
  it, so it survives any rate unless ``ring_link_prob`` breaks it.
* **Hidden callers.** In the main world every attack phone call shows a number the crew may reuse.
  In a variant a share of attack calls is withheld (no number at all) and a share shows the
  victim's own registered number (spoofed). A share of genuine calls is withheld too, so a
  withheld call is not an attack-only shape.

A third setting, ``ring_link_prob``, breaks the ring's structural link to wave 1: a wave-2 ring
campaign keeps it (mule M1 or the ring's phone FP-X) only with that probability, and otherwise pays
a fresh mule from a fresh phone. It is passed to the generator (``generate(..., ring_link_prob=)``,
see ``rta.world.attacks.emit``), which draws the links from a stream of their own. Its default, 1,
keeps every link, and a variant records it only when it differs from 1, so the variants that leave
it alone keep their manifests and reports byte for byte.

The callers are changed after generation, on a copy of the world, from a random stream of their
own: one draw per phone call, whatever the shares, so variants that differ only in their shares
share every call's draw (common random numbers). The shares are thresholds on that draw, so the
withheld calls of a smaller withheld share are a subset of a larger one's, and a call spoofed
under one variant can be withheld under another. The campaigns' recorded caller numbers
(``indicators`` and ``reused_indicators``) are then recomputed from the calls as the bank heard
them, and the manifest's file hashes follow. A variant with zero shares, ``reuse_prob`` 0.5 and
``ring_link_prob`` 1 gives exactly the main world's files, and only the manifest says which
variant it is; with ``ring_link_prob`` below 1 the broken campaigns' mule and device differ.

Only the tuning seeds 0-1 and the development seeds 100-119 of the protocol's pilot may be
generated; the reported seeds 3-22 are refused before the tuning freeze, the burned seed 2
always, and so is every other seed.
"""

from __future__ import annotations

import copy
import random
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from rta.seeds import TUNING_SEEDS
from rta.world.config import WorldConfig, load_config
from rta.world.generator import (
    WorldData,
    _sha,
    check_seed,
    dumps_json,
    dumps_jsonl,
    generate,
)

# The development seeds of the protocol's pilot ("Pilot on development worlds"), as in
# rta.detect.run.DEVELOPMENT_SEEDS, which this module does not import (the world never depends on
# the detector).
DEVELOPMENT_SEEDS = tuple(range(100, 120))
STRESS_SEEDS = (*TUNING_SEEDS, *DEVELOPMENT_SEEDS)


class StressVariant(BaseModel):
    """The parameters of one stress variant. Every value is a design choice; see
    docs/stress-worlds.md for where each comes from."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1)
    # Chance that a wave-2 crew campaign reuses each piece of its crew's wave-1 infrastructure.
    reuse_prob: float = Field(ge=0, le=1)
    # Shares of attack phone calls with no number, and with the victim's registered number.
    attack_withheld_share: float = Field(ge=0, le=1)
    attack_victim_number_share: float = Field(ge=0, le=1)
    # Share of genuine phone calls with no number.
    benign_withheld_share: float = Field(ge=0, le=1)
    # Chance that a wave-2 ring campaign keeps its link to wave 1 (mule M1 or phone FP-X); 1 keeps
    # every link, as the main world does.
    ring_link_prob: float = Field(default=1.0, ge=0, le=1)

    @model_validator(mode="after")
    def _shares(self) -> StressVariant:
        if self.attack_withheld_share + self.attack_victim_number_share > 1 + 1e-9:
            raise ValueError("the attack call shares must not add up to more than 1")
        return self

    def record(self) -> dict[str, Any]:
        """The variant as manifests and reports record it: ``ring_link_prob`` only when it is not
        1, so a variant that keeps every link is recorded exactly as before the setting existed."""
        data = self.model_dump()
        if self.ring_link_prob == 1:
            del data["ring_link_prob"]
        return data

    @property
    def hides_callers(self) -> bool:
        return bool(
            self.attack_withheld_share or self.attack_victim_number_share or self.benign_withheld_share
        )


# The main world's settings as a variant: generate_stress(seed, MAIN) gives generate(seed)'s files.
MAIN = StressVariant(
    name="main",
    reuse_prob=0.5,
    attack_withheld_share=0.0,
    attack_victim_number_share=0.0,
    benign_withheld_share=0.0,
)

# The named stress variant, fixed before any stress world was generated (docs/stress-worlds.md):
# half the main world's reuse, 58% of attack calls withheld and 10% showing the victim's number,
# 2.8% of genuine calls withheld. 58% and 2.8% are a vendor's figures for suspicious and for all
# inbound contact-centre calls (research note, source S18); 25% and 10% are illustrative.
STRESS_V1 = StressVariant(
    name="stress-v1",
    reuse_prob=0.25,
    attack_withheld_share=0.58,
    attack_victim_number_share=0.10,
    benign_withheld_share=0.028,
)


def check_stress_seed(seed: int) -> None:
    """Refuse every seed but the tuning seeds 0-1 and the development seeds 100-119.

    A seed must be a plain int: `True == 1` and `100.0 == 100` would pass the set test, but the
    generator seeds its random streams from the seed's text, so they would make other worlds."""
    if type(seed) is not int:
        raise ValueError(f"seed {seed!r} is not a plain integer")
    check_seed(seed)
    if seed not in STRESS_SEEDS:
        raise ValueError(
            f"seed {seed} is neither a tuning seed (0-1) nor a development seed (100-119); "
            "stress variants are generated on those only"
        )


def variant_config(variant: StressVariant, base: WorldConfig | None = None) -> WorldConfig:
    """The world config with the variant's reuse rate, validated like any config."""
    raw = (base or load_config()).model_dump()
    raw["attacks"]["reuse_prob"] = variant.reuse_prob
    return WorldConfig.model_validate(raw)


def generate_stress(seed: int, variant: StressVariant = STRESS_V1) -> WorldData:
    """Build one world of ``variant``: the main generator at the variant's reuse rate and ring link
    probability, then its callers hidden (``hide_callers``)."""
    check_stress_seed(seed)
    world = generate(seed, variant_config(variant), ring_link_prob=variant.ring_link_prob)
    if variant.hides_callers:
        world = hide_callers(world, variant)
    world.manifest["variant"] = variant.record()
    return world


def hide_callers(world: WorldData, variant: StressVariant) -> WorldData:
    """A copy of ``world`` with the variant's attack and genuine calls withheld or spoofed."""
    events = copy.deepcopy(world.events)
    campaigns = copy.deepcopy(world.campaigns)
    rng = random.Random(f"rta-world-stress:{world.seed}:callers")
    registered = {a["account_id"]: a["registered_phone_hash"] for a in world.accounts}
    withheld_attack = variant.attack_withheld_share
    spoofed_attack = withheld_attack + variant.attack_victim_number_share
    for event, label in zip(events, world.labels, strict=True):
        payload = event["payload"]
        if event["event_type"] == "phone_change":
            registered[event["account_id"]] = payload["new_value_hash"]
        if event["event_type"] != "support_contact" or payload["medium"] != "phone":
            continue
        draw = rng.random()  # one draw per call, whatever the shares
        if label["is_attack"]:
            if draw < withheld_attack:
                payload["caller_number_hash"] = None
            elif draw < spoofed_attack:
                payload["caller_number_hash"] = registered[event["account_id"]]
        elif draw < variant.benign_withheld_share:
            payload["caller_number_hash"] = None
    _recompute_callers(campaigns, {e["event_id"]: e for e in events})
    manifest = copy.deepcopy(world.manifest)
    manifest["sha256"]["events.jsonl"] = _sha(dumps_jsonl(events))
    manifest["sha256"]["campaigns.json"] = _sha(dumps_json(campaigns))
    return WorldData(world.seed, world.accounts, events, world.labels, campaigns, manifest, world.config)


def _recompute_callers(campaigns: list[dict[str, Any]], events: dict[str, dict[str, Any]]) -> None:
    """Each campaign's caller numbers as the bank heard them, in the order of its calls, and those
    an earlier wave already used (as ``attacks.ground_truth`` records them)."""
    earlier: set[str] = set()
    for wave in sorted({c["wave"] for c in campaigns}):
        in_wave = [c for c in campaigns if c["wave"] == wave]
        for campaign in in_wave:
            heard = [
                events[i]["payload"]["caller_number_hash"]
                for i in campaign["event_ids"]
                if events[i]["event_type"] == "support_contact"
                and events[i]["payload"]["caller_number_hash"] is not None
            ]
            numbers = list(dict.fromkeys(heard))
            campaign["indicators"]["caller_numbers"] = numbers
            campaign["reused_indicators"]["caller_numbers"] = [n for n in numbers if n in earlier]
        for campaign in in_wave:
            earlier.update(campaign["indicators"]["caller_numbers"])
