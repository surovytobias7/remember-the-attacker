"""The ``world-v2`` generator and its scenarios (docs/v2-worlds.md).

Opt-in and separate from v1: nothing here changes a v1 world. Import the generator from
``rta.world.v2.generator``; this package only names what the rest of the code needs.
"""

from rta.world.v2.scenarios import GENERATOR_VERSION, Scenario, check_manifests, load_scenarios

__all__ = ["GENERATOR_VERSION", "Scenario", "check_manifests", "load_scenarios"]
