"""The v2 generator leaves every v1 world byte-identical.

The hashes below were taken from all five files of seeds 0, 1 and 100 on main at 4589f57, before
any v2 code existed. ``world-v2`` lives in its own package and changes no v1 module, so these files
must stay exactly as they were, generator version included.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from rta.world import generate, write_world

V1_FILES = {
    0: {
        "accounts.jsonl": "cce6c50558422bf12c4e1fef784d58a4e8cbb9f7821a97bb5996d027da4abca8",
        "events.jsonl": "22f899f6a9209463c843bfee553c8d1bedacc6c138ee8f23e588424eaf4ffe3c",
        "labels.jsonl": "7f2d5a736cc4b333eaa6b44c3fe37b2c27fbdab9fbdf273a4e7fcc31cee77416",
        "campaigns.json": "c91b61156e7cc119ca722460b4ce81b94db5afacf99b00f80c736cac4e70cfdb",
        "manifest.json": "997b71104c7ec71f0fecc4014d827852d37e523dbcb43bfe1afe0f658a30e9c5",
    },
    1: {
        "accounts.jsonl": "1ac635e5ee95b0d9ccca9ecf77732d9dd801ec4b73a33a67dcfaa8b258fae77b",
        "events.jsonl": "3d8ca2eb2d51e46d2c74fd4315f5341be6dd9618200ee0f4cc4126d98b99a8b2",
        "labels.jsonl": "2c7469af7ac9161da11191c19d1adda78879faffc34a4cb45df3b7338b1122fd",
        "campaigns.json": "103880a62ffabdf4791c7b4cc5057e324930b02ef59a9f31ae39f35c2869bce4",
        "manifest.json": "ed13ee0bbbb03b40359b6949072658e65ec8d2964b279e36eb96754d3242f939",
    },
    100: {
        "accounts.jsonl": "b7a8c8609cbacab940c9f93a8c5ad0b1e2cc17b5abf3adc3137cadabe68315e9",
        "events.jsonl": "69e08d5a4d2f18d808e0c58f8df3757c892e0bf7ba85657dc2f8d94257f39034",
        "labels.jsonl": "bbb2a73acb16148066340768f75d7b385fb98659baa34fd3fd6c0689d2d908f8",
        "campaigns.json": "8c328637957dd801edfbd65dcae848f3844457496871318a7044399bf37bc232",
        "manifest.json": "6a8d6293f35fc97714869c75b0daf6177b92e7274b93848a840bb63b8dc4bd01",
    },
}


@pytest.mark.parametrize("seed", sorted(V1_FILES))
def test_v1_files_are_byte_identical(seed: int, tmp_path: Path) -> None:
    import rta.world.v2.generator  # noqa: F401  # loaded first: importing v2 must change nothing in v1

    world = generate(seed)
    paths = write_world(world, tmp_path)
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths} == V1_FILES[seed]
    assert world.manifest["generator_version"] == "world-v1.1"


def test_v1_and_v2_versions_differ() -> None:
    from rta.world.generator import GENERATOR_VERSION as V1
    from rta.world.v2 import GENERATOR_VERSION as V2

    assert (V1, V2) == ("world-v1.1", "world-v2")
