"""The README's table "What a bank could gain" against the published report (``docs/results/eval.json``)."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = " ".join((ROOT / "README.md").read_text("utf-8").split())
DESCRIPTIVE = json.loads((ROOT / "docs" / "results" / "eval.json").read_text("utf-8"))["descriptive"]
ARMS = ("C", "A", "B0")  # with memory, without memory, fixed rules


def caught(arm: str, share: float) -> int:
    """Wave 2 caught early at the lowest cutoff that flags at most ``share`` of genuine customers."""
    rows = [row for row in DESCRIPTIVE["sweep"][arm] if row["benign_fp_rate"] <= share]
    return min(rows, key=lambda row: row["cutoff"])["caught_before_by_wave"]["2"]


def cells(start: str) -> list[str]:
    """The three cells of the README's row that starts with ``start``, without the bold marks."""
    row = README.partition(f"| {start}")[2].split(" | ")
    return [cell.strip("* |") for cell in (*row[1:3], row[3].partition(" |")[0])]


def test_the_catches_with_at_most_one_percent_flagged():
    found = cells("Returning crews caught if [at most 1% of genuine customers]")
    assert found == [f"{caught(arm, 0.01)} of 120" for arm in ARMS]


def test_the_money_sent_after_the_first_flag():
    value = DESCRIPTIVE["avoidable_transfer_value"]
    assert cells("[Money sent after the first flag]") == [
        f"€{round(value[arm]['avoidable_eur'], -3):,.0f}" for arm in ARMS
    ]
    assert {f"€{value[arm]['total_eur'] / 1e6:.2f} million" for arm in ARMS} == {"€1.36 million"}
    assert "of €1.36 million sent to attackers" in README
