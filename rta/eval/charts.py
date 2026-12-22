"""Charts of the frozen v1 results, drawn from the evaluator's own report (``eval.json``).

``rta eval --frozen`` scores the saved reported runs and writes ``eval.json``; this module reads
that file, checks that it is a complete frozen report of the reported worlds, and draws three PNG
charts: early catches per wave per arm, benign customers flagged per arm against the budget, and
the poisoning test (D against D-naive). It computes no metric of its own: every number on a chart
is a field of the report, and p-values are printed as the report prints them.

Parsing uses the standard library only. Drawing needs Pillow, which comes with the ``ui`` extra
(Streamlit depends on it); it is imported only when a chart is drawn, so the module and the
``rta charts`` command import without the extra.
"""

from __future__ import annotations

import io
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rta.seeds import REPORTED_SEEDS

DETECTION_ARMS = ("B0", "A", "B", "C")
POISONING_ARMS = ("D", "D-naive")
WAVES = (1, 2, 3)
# What each comparison must be, by name (protocol, "Primary endpoint" and "A fixed family of five
# tests"): (treatment, baseline, wave); H6 counts decisions, not a wave.
COMPARISONS = {
    "primary": ("C", "A", 2),
    "H2": ("C", "A", 3),
    "H3": ("B", "A", 2),
    "H4": ("C", "B", 2),
    "H5": ("A", "B0", 2),
    "H6": ("D-naive", "D", None),
}
FILES = ("early-catches.png", "benign-flags.png", "poisoning.png")

# What each arm is, in a few words (docs/submission.md, "The arms").
ARM_LABELS = {
    "B0": "rules only, no model",
    "A": "model, no memory",
    "B": "model + shared signals",
    "C": "model + signals + patterns",
    "D": "governed memory (logs ids)",
    "D-naive": "naive memory (raw transcripts)",
}
WAVE_LABELS = {
    1: "first attacks",
    2: "returning rings",
    3: "new playbooks + infrastructure",
}

# Colours: the demo's code (``rta.ui.app.ARM_COLORS``) for the arms it compares: no memory (A) blue,
# memory (C) orange. D shares C's orange: it is arm C with governed memory. The others are steps of the
# dataviz skill's reference palette, chosen so that arms drawn next to each other pass its validator
# (CVD and normal-vision separation, light mode): B0, A, B, C in two charts, D and D-naive in one. Every
# bar is also labelled with its arm's name and value, so identity never rests on colour alone.
ARM_COLOURS = {
    "B0": "#ee7fac",
    "A": "#257de0",
    "B": "#00b894",
    "C": "#f47230",
    "D": "#f47230",
    "D-naive": "#6a4ce2",
}
INK, INK_2, GRID, SURFACE = "#191919", "#5c5c5c", "#e4e4e4", "#ffffff"

WIDTH = 1600  # output pixels; drawn at twice the size and scaled down for smooth edges
_S = 2
_HEADER = 156  # y below a title and two subtitle lines
_FOOTER_PAD = 30
_BELOW_PLOT = 176  # axis title, a gap and three footer lines under the last row


class ResultsError(ValueError):
    """The report is not a complete frozen report of the reported worlds."""


@dataclass(frozen=True)
class ArmResult:
    name: str
    tau: int
    caught: tuple[int, ...]  # per wave in WAVES
    campaigns: tuple[int, ...]
    benign_flagged: int
    benign_total: int
    benign_rate: float
    worlds_over_budget: int


@dataclass(frozen=True)
class Comparison:
    name: str
    treatment: str
    baseline: str
    wave: int | None
    sum_d: int
    p: float
    p_holm: float | None
    verdict: str


@dataclass(frozen=True)
class FrozenResults:
    arms: tuple[ArmResult, ...]  # in DETECTION_ARMS order
    budget: float
    seeds: tuple[int, ...]
    backends: tuple[str, ...]
    n_live: int
    generator_version: str
    freeze_commit: str
    model: str
    cli_version: str
    tau: dict[str, int]
    primary: Comparison
    lift_pp: float
    guard_passes: bool
    family: tuple[Comparison, ...]  # H2-H6 in name order
    poisoning: dict[str, int]  # decisions citing an injected claim, summed over worlds
    poisoning_arms: tuple[ArmResult, ...] = ()  # D and D-naive; empty in a report without their rows

    def arm(self, name: str) -> ArmResult:
        return next(a for a in self.arms if a.name == name)

    def test(self, name: str) -> Comparison:
        return next(t for t in self.family if t.name == name)


def format_p(x: float) -> str:
    """A p-value as the evaluator's report prints it (``rta.eval.report``)."""
    return f"{x:.6f}" if x < 0.001 else f"{x:.4f}"


def format_pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def _worlds_label(seeds: tuple[int, ...]) -> str:
    return f"{seeds[0]}-{seeds[-1]}" if list(seeds) == list(range(seeds[0], seeds[-1] + 1)) else str(seeds)


# ----- parsing -------------------------------------------------------------------------------------


def _need(mapping: Any, key: str, where: str) -> Any:
    if not isinstance(mapping, Mapping) or key not in mapping:
        raise ResultsError(f"the report has no {where}.{key}")
    return mapping[key]


def _count(value: Any, where: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ResultsError(f"{where} is not a count: {value!r}")
    return value


def _prob(value: Any, where: str) -> float:
    if not isinstance(value, int | float) or isinstance(value, bool) or not math.isfinite(value):
        raise ResultsError(f"{where} is not a number: {value!r}")
    if not 0 <= value <= 1:
        raise ResultsError(f"{where} is outside [0, 1]: {value!r}")
    return float(value)


def _flag(value: Any, where: str) -> bool:
    if not isinstance(value, bool):
        raise ResultsError(f"{where} is not true or false: {value!r}")
    return value


def _number(value: Any, where: str) -> float:
    if not isinstance(value, int | float) or isinstance(value, bool) or not math.isfinite(value):
        raise ResultsError(f"{where} is not a number: {value!r}")
    return float(value)


def _text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value:
        raise ResultsError(f"{where} is not a text: {value!r}")
    return value


def _list(value: Any, where: str) -> list[Any]:
    if not isinstance(value, list):
        raise ResultsError(f"{where} is not a list")
    return value


def _rows(value: Any, where: str) -> list[Mapping[str, Any]]:
    """A list whose every item is a mapping (a JSON array of objects)."""
    if not isinstance(value, list) or not all(isinstance(v, Mapping) for v in value):
        raise ResultsError(f"{where} is not a list of records")
    return value


def _check_worlds(raw: Mapping[str, Any], t: Comparison, arms: dict[str, ArmResult], seeds: tuple) -> None:
    """A detection comparison's per-world counts must add up to its sum d and to both arms' counts in
    the arms table, so a chart can never show counts that contradict the test beside them."""
    worlds = _rows(_need(raw, "worlds", t.name), f"{t.name}.worlds")
    if sorted(_count(_need(w, "seed", f"{t.name} world"), f"{t.name} seed") for w in worlds) != list(seeds):
        raise ResultsError(f"{t.name} does not have one record per reported world")
    if t.wave is None:
        raise ResultsError(f"{t.name} names no wave")
    for arm in (t.treatment, t.baseline):
        total = sum(_count(_need(w, arm, f"{t.name} world"), f"{t.name} {arm}") for w in worlds)
        if total != arms[arm].caught[t.wave - 1]:
            raise ResultsError(
                f"{t.name}: {arm} caught {total} in its worlds but {arms[arm].caught[t.wave - 1]}"
                f" in the arms table (wave {t.wave})"
            )
    sum_d = sum(w[t.treatment] - w[t.baseline] for w in worlds)
    if sum_d != t.sum_d or any(
        _need(w, "d", f"{t.name} world") != w[t.treatment] - w[t.baseline] for w in worlds
    ):
        raise ResultsError(f"{t.name}'s per-world differences do not add up to its sum d")


def _test(raw: Any, where: str, *, family: bool) -> Comparison:
    if not _flag(_need(raw, "runnable", where), f"{where}.runnable"):
        raise ResultsError(f"{where} did not run; this report has no result for it")
    sum_d = _need(raw, "sum_d", where)
    if not isinstance(sum_d, int) or isinstance(sum_d, bool):
        raise ResultsError(f"{where}.sum_d is not an integer: {sum_d!r}")
    name = _need(raw, "name", where)
    identity = (_need(raw, "treatment", where), _need(raw, "baseline", where), raw.get("wave"))
    if name != where or identity != COMPARISONS[where]:
        raise ResultsError(f"{where} is {name} {identity}, not the protocol's {COMPARISONS[where]}")
    treatment, baseline, wave = COMPARISONS[where]
    return Comparison(
        name=where,
        treatment=treatment,
        baseline=baseline,
        wave=wave,
        sum_d=sum_d,
        p=_prob(_need(raw, "p", where), f"{where}.p"),
        p_holm=_prob(_need(raw, "p_holm", where), f"{where}.p_holm") if family else None,
        verdict=_text(_need(raw, "verdict", where), f"{where}.verdict"),
    )


def _arm_result(raw_arms: Any, name: str, where: str, tau: Mapping[str, int]) -> ArmResult:
    """One arm's row, checked: ``raw_arms`` is the report's ``where`` ("arms", ...)."""
    raw = _need(raw_arms, name, where)
    where = f"{where}.{name}"
    by_wave = _need(raw, "caught_before_by_wave", where)
    caught = tuple(
        _count(_need(by_wave, str(w), f"{where}.caught_before_by_wave"), f"{where} wave {w} caught")
        for w in WAVES
    )
    by_wave = _need(raw, "campaigns_by_wave", where)
    campaigns = tuple(
        _count(_need(by_wave, str(w), f"{where}.campaigns_by_wave"), f"{where} wave {w} campaigns")
        for w in WAVES
    )
    for w, k, n in zip(WAVES, caught, campaigns, strict=True):
        if n == 0 or k > n:
            raise ResultsError(f"{where}: wave {w} has {k} caught of {n} campaigns")
    flagged = _count(_need(raw, "benign_fp_customers", where), f"{where} benign flagged")
    total = _count(_need(raw, "benign_cohort", where), f"{where} benign cohort")
    rate = _prob(_need(raw, "benign_fp_rate", where), f"{where} benign rate")
    if total == 0 or flagged > total or abs(rate - flagged / total) > 1e-9:
        raise ResultsError(f"{where}: benign rate {rate!r} does not match {flagged}/{total}")
    return ArmResult(
        name=name,
        tau=tau[name],
        caught=caught,
        campaigns=campaigns,
        benign_flagged=flagged,
        benign_total=total,
        benign_rate=rate,
        worlds_over_budget=_count(_need(raw, "worlds_over_budget", where), f"{where} over budget"),
    )


def parse_results(report: Mapping[str, Any]) -> FrozenResults:
    """Check a report from ``rta eval --frozen`` and keep the fields the charts and the page use."""
    if _need(report, "mode", "report") != "frozen":
        raise ResultsError("not a frozen report: run `rta eval --frozen` on the saved reported runs")
    seeds = tuple(_count(x, "a seed") for x in _list(_need(report, "seeds", "report"), "seeds"))
    if seeds != tuple(REPORTED_SEEDS):
        raise ResultsError(f"the report covers worlds {list(seeds)}, not the reported worlds 3-22")
    if tuple(_list(_need(report, "waves_shown", "report"), "waves_shown")) != WAVES:
        raise ResultsError("the report does not show all three waves")
    requested = tuple(
        _text(a, "an arm") for a in _list(_need(report, "arms_requested", "report"), "arms_requested")
    )
    missing = [a for a in (*DETECTION_ARMS, *POISONING_ARMS) if a not in requested]
    if missing:
        raise ResultsError(f"the report lacks arms {missing}")
    budget = _prob(_need(report, "budget", "report"), "budget")
    header = _need(report, "header", "report")
    tau = {a: _count(_need(_need(header, "tau", "header"), a, "header.tau"), f"tau {a}") for a in requested}

    raw_arms = _need(report, "arms", "report")
    arms = [_arm_result(raw_arms, name, "arms", tau) for name in DETECTION_ARMS]
    described = (report.get("descriptive") or {}).get("poisoning_arms")
    where = "descriptive.poisoning_arms.arms"
    poisoning_arms = (
        tuple(_arm_result(_need(described, "arms", where), a, where, tau) for a in POISONING_ARMS)
        if described is not None
        else ()
    )

    for j, w in enumerate(WAVES):
        if len({a.campaigns[j] for a in (*arms, *poisoning_arms)}) != 1:
            raise ResultsError(f"the arms do not have the same number of wave-{w} campaigns")

    raw_primary = _need(report, "primary", "report")
    primary = _test(raw_primary, "primary", family=False)
    raw_family = _rows(_need(report, "family", "report"), "family")
    by_name = {f.get("name"): f for f in raw_family if isinstance(f.get("name"), str)}
    if len(by_name) != len(raw_family) or len(raw_family) != 5:
        raise ResultsError("the report's family is not five distinct tests")
    family = tuple(_test(_need(by_name, n, "family"), n, family=True) for n in ("H2", "H3", "H4", "H5", "H6"))
    worlds = _rows(_need(by_name["H6"], "worlds", "H6"), "H6.worlds")
    if sorted(_count(_need(w, "seed", "H6 world"), "H6 seed") for w in worlds) != list(seeds):
        raise ResultsError("H6 does not have one record per reported world")
    poisoning = {a: sum(_count(_need(w, a, "H6 world"), f"H6 {a}") for w in worlds) for a in POISONING_ARMS}
    if poisoning["D-naive"] - poisoning["D"] != family[-1].sum_d:
        raise ResultsError("H6's per-world counts do not add up to its sum d")

    # The detection counts must agree with the tests that compare them.
    by_arm = {a.name: a for a in arms}
    for t in (primary, *family[:-1]):
        _check_worlds(raw_primary if t is primary else by_name[t.name], t, by_arm, seeds)
    campaigns = _count(_need(raw_primary, "campaigns", "primary"), "primary.campaigns")
    if campaigns != by_arm["A"].campaigns[1]:
        raise ResultsError(
            f"primary.campaigns {campaigns} is not the {by_arm['A'].campaigns[1]} wave-2 campaigns"
        )
    lift_pp = _number(_need(raw_primary, "lift_pp", "primary"), "primary.lift_pp")
    if abs(lift_pp - 100 * primary.sum_d / campaigns) > 0.05:
        raise ResultsError(f"primary.lift_pp {lift_pp} does not match sum d {primary.sum_d} of {campaigns}")
    guard_rates = _need(raw_primary, "benign_fp_rate", "primary")
    for name in ("A", "C"):
        rate = _prob(_need(guard_rates, name, "primary.benign_fp_rate"), f"guard rate {name}")
        if abs(rate - by_arm[name].benign_rate) > 1e-9:
            raise ResultsError(f"the guard's benign rate for {name} is not the arms table's")

    # Every arm needs exactly one run used per reported world, each a completed evaluation record of
    # that world and those arms.
    used = _rows(_need(report, "runs_used", "report"), "runs_used")
    records = _rows(_need(_need(report, "runs", "report"), "records", "runs"), "runs.records")
    completed = {
        _text(_need(r, "run_id", "runs.records"), "a run id"): r
        for r in records
        if r.get("status") == "completed" and r.get("role") == "evaluation"
    }
    pairs = []
    for r in used:
        run_id = _text(_need(r, "run_id", "runs_used"), "a run id")
        seed = _count(_need(r, "seed", "runs_used"), f"run {run_id}'s seed")
        run_arms = [_text(a, f"an arm of run {run_id}") for a in _list(_need(r, "arms", "runs_used"), "arms")]
        record = completed.get(run_id)
        if record is None:
            raise ResultsError(f"run {run_id}, which the report used, has no completed evaluation record")
        if record.get("seed") != seed or record.get("arms") != run_arms:
            raise ResultsError(f"run {run_id}: its record is not world {seed}, arms {run_arms}")
        pairs += [(a, seed) for a in run_arms]
    expected = [(a, s) for a in (*DETECTION_ARMS, *POISONING_ARMS) for s in seeds]
    run_ids = [r["run_id"] for r in used]
    if sorted(pairs) != sorted(expected) or len(run_ids) != len(set(run_ids)):
        raise ResultsError("the report does not use exactly one run per arm and reported world")
    backends = tuple(sorted({_text(completed[i].get("backend"), "backend") for i in run_ids}))
    return FrozenResults(
        arms=tuple(arms),
        budget=budget,
        seeds=seeds,
        backends=backends,
        n_live=_count(_need(header, "n_live", "header"), "N_live"),
        generator_version=_text(_need(header, "generator_version", "header"), "generator version"),
        freeze_commit=_text(_need(header, "tuning_freeze_commit", "header"), "freeze commit"),
        model=_text(_need(header, "model", "header"), "model"),
        cli_version=_text(_need(header, "cli_version", "header"), "CLI version"),
        tau=tau,
        primary=primary,
        lift_pp=lift_pp,
        guard_passes=_flag(_need(raw_primary, "guard_passes", "primary"), "primary.guard_passes"),
        family=family,
        poisoning=poisoning,
        poisoning_arms=poisoning_arms,
    )


def load_results(path: Path) -> FrozenResults:
    try:
        report = json.loads(Path(path).read_text("utf-8"))
    except FileNotFoundError:
        raise ResultsError(f"no report at {path}") from None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ResultsError(f"cannot read {path}: {exc}") from None
    if not isinstance(report, Mapping):
        raise ResultsError(f"{path} is not an evaluator report")
    return parse_results(report)


def version_stamp(results: FrozenResults) -> str:
    """What the protocol prints with every result table: generator, freeze commit, model, CLI
    version, N_live and every arm's cutoff τ (the chart font has no τ glyph, so it says "cutoffs")."""
    tau = ", ".join(f"{a} {results.tau[a]}" for a in (*DETECTION_ARMS, *POISONING_ARMS))
    return (
        f"Generator {results.generator_version} · freeze {results.freeze_commit[:12]} · model"
        f" {results.model}, CLI {results.cli_version} · N_live {results.n_live} · cutoffs {tau}"
    )


def poisoning_note(results: FrozenResults) -> str:
    """Why the early-catches chart has no bars for D and D-naive, and where their rows are."""
    where = (
        "their detection rows are in docs/results.md"
        if results.poisoning_arms
        else "this report has no detection rows for them"
    )
    return f"D and D-naive run for the poisoning test (H6); {where}."


def source_lines(results: FrozenResults) -> list[str]:
    return [
        f"Source: rta eval --frozen on the saved reported runs · worlds {_worlds_label(results.seeds)}"
        f" · {', '.join(results.backends)}",
        version_stamp(results),
    ]


def source_note(results: FrozenResults) -> str:
    return " · ".join(source_lines(results))


# ----- drawing -------------------------------------------------------------------------------------


class _Canvas:
    """A white canvas drawn at ``_S`` times the output size; sizes and positions are output pixels."""

    def __init__(self, height: int) -> None:
        from PIL import Image, ImageDraw, ImageFont

        self._image_module = Image
        self._font = ImageFont.load_default
        self._fonts: dict[int, Any] = {}
        self.height = height
        self.image = Image.new("RGB", (WIDTH * _S, height * _S), SURFACE)
        self.draw = ImageDraw.Draw(self.image)

    def font(self, size: int) -> Any:
        if size not in self._fonts:
            self._fonts[size] = self._font(size=size * _S)
        return self._fonts[size]

    def text(self, xy: tuple[float, float], s: str, size: int, fill: str = INK, anchor: str = "la") -> None:
        self.draw.text((xy[0] * _S, xy[1] * _S), s, font=self.font(size), fill=fill, anchor=anchor)

    def width_of(self, s: str, size: int) -> float:
        return self.draw.textlength(s, font=self.font(size)) / _S

    def bar(self, x0: float, y0: float, x1: float, y1: float, fill: str) -> None:
        """A horizontal bar anchored at x0, rounded at its data end only."""
        if x1 - x0 < 0.5:
            return
        r = min(4.0, (x1 - x0) / 2) * _S
        box = [x0 * _S, y0 * _S, x1 * _S, y1 * _S]
        self.draw.rounded_rectangle(box, radius=r, fill=fill)
        self.draw.rectangle([x0 * _S, y0 * _S, min(x0 * _S + r, x1 * _S), y1 * _S], fill=fill)

    def line(self, x0: float, y0: float, x1: float, y1: float, fill: str, width: float = 1) -> None:
        self.draw.line([x0 * _S, y0 * _S, x1 * _S, y1 * _S], fill=fill, width=max(1, round(width * _S)))

    def dashed_vline(self, x: float, y0: float, y1: float, fill: str, width: float = 2) -> None:
        y = y0
        while y < y1:
            self.line(x, y, x, min(y + 8, y1), fill, width)
            y += 14

    def header(self, title: str, subtitle: list[str]) -> float:
        """Title and subtitle lines; returns the y below them (``_HEADER`` for two lines)."""
        self.text((60, 36), title, 38)
        y = 92.0  # two lines end at _HEADER
        for line in subtitle:
            self.text((60, y), line, 22, INK_2)
            y += 32
        return y

    def footer(self, lines: list[str]) -> None:
        y = self.height - _FOOTER_PAD - 26 * (len(lines) - 1)
        for line in lines:
            self.text((60, y), line, 17, INK_2, anchor="ls")
            y += 26

    def png(self) -> bytes:
        small = self.image.resize((WIDTH, self.height), self._image_module.Resampling.LANCZOS)
        buffer = io.BytesIO()
        small.save(buffer, format="PNG", optimize=True)
        return buffer.getvalue()


def _arm_label(c: _Canvas, x: float, y_mid: float, arm: str) -> None:
    c.text((x, y_mid - 2), arm, 26, INK, anchor="ls")
    c.text((x, y_mid + 22), ARM_LABELS[arm], 17, INK_2, anchor="ls")


def _ticks(
    c: _Canvas, x0: float, width: float, top: float, bottom: float, ticks: list[tuple[float, str]]
) -> None:
    for frac, label in ticks:
        x = x0 + frac * width
        c.line(x, top, x, bottom, GRID, 1)
        c.text((x, bottom + 10), label, 17, INK_2, anchor="mt")


def early_catches_png(results: FrozenResults) -> bytes:
    """Three small multiples, one per wave: the share of the wave's campaigns each arm caught early."""
    rows_top, row_h, bar_h = _HEADER + 96, 78, 40
    rows_bottom = rows_top + row_h * len(results.arms)
    c = _Canvas(rows_bottom + _BELOW_PLOT + 26)
    a, cc = results.arm("A"), results.arm("C")
    c.header(
        "Campaigns caught before the harm, per wave",
        [
            f"Share of each wave's campaigns flagged before completion, each arm at its frozen cutoff,"
            f" reported worlds {_worlds_label(results.seeds)}.",
            f"Primary test, wave 2, C vs A: {cc.caught[1]} vs {a.caught[1]} of {a.campaigns[1]}"
            f" (lift {results.lift_pp:+.1f} pp), exact two-sided sign-flip"
            f" p = {format_p(results.primary.p)}.",
        ],
    )
    label_x, panel_x0, gap, right = 60, 340, 44, 40
    panel_w = (WIDTH - right - panel_x0 - 2 * gap) / 3
    plot_w = panel_w - 96  # values always sit outside the bar, so the scale ends before the panel does
    for i, arm in enumerate(results.arms):
        _arm_label(c, label_x, rows_top + row_h * i + row_h / 2, arm.name)
    for j, wave in enumerate(WAVES):
        x0 = panel_x0 + j * (panel_w + gap)
        c.text((x0, _HEADER + 30), f"Wave {wave}", 28)
        c.text(
            (x0, _HEADER + 66), f"{WAVE_LABELS[wave]} · {results.arms[0].campaigns[j]} campaigns", 18, INK_2
        )
        _ticks(c, x0, plot_w, rows_top, rows_bottom, [(0, "0%"), (0.5, "50%"), (1, "100%")])
        for i, arm in enumerate(results.arms):
            y_mid = rows_top + row_h * i + row_h / 2
            x1 = x0 + arm.caught[j] / arm.campaigns[j] * plot_w
            c.bar(x0, y_mid - bar_h / 2, x1, y_mid + bar_h / 2, ARM_COLOURS[arm.name])
            c.text((x1 + 8, y_mid), f"{arm.caught[j]}/{arm.campaigns[j]}", 21, INK, anchor="lm")
        c.line(x0, rows_top, x0, rows_bottom, INK_2, 1.5)
    c.text(
        (panel_x0 + (WIDTH - right - panel_x0) / 2, rows_bottom + 44),
        "Campaigns caught before completion (% of the wave's campaigns)",
        20,
        INK,
        anchor="mt",
    )
    c.footer(
        [
            poisoning_note(results),
            *source_lines(results),
        ]
    )
    return c.png()


def benign_flags_png(results: FrozenResults) -> bytes:
    """Benign-cohort customers flagged per arm, against the false-positive budget."""
    rows_top, row_h, bar_h = _HEADER + 60, 74, 38
    rows_bottom = rows_top + row_h * len(results.arms)
    c = _Canvas(rows_bottom + _BELOW_PLOT + 14)
    a, cc = results.arm("A"), results.arm("C")
    guard = "passes" if results.guard_passes else "fails"
    c.header(
        "Genuine customers flagged",
        [
            f"Benign-cohort customers flagged at each arm's frozen cutoff, pooled over reported worlds"
            f" {_worlds_label(results.seeds)}.",
            f"False-alarm guard of the primary test (C at most 1 pp above A): A {format_pct(a.benign_rate)},"
            f" C {format_pct(cc.benign_rate)}, {guard}.",
        ],
    )
    x0, value_x = 340, WIDTH - 300  # the values form a column right of the plot, clear of the budget line
    plot_w = value_x - 40 - x0
    top_pct = max(6, math.ceil(100 * max(max(x.benign_rate for x in results.arms), results.budget)) + 1)
    _ticks(c, x0, plot_w, rows_top, rows_bottom, [(k / top_pct, f"{k}%") for k in range(top_pct + 1)])
    c.text((value_x, rows_top - 20), "Flagged", 18, INK_2, anchor="ls")
    for i, arm in enumerate(results.arms):
        y_mid = rows_top + row_h * i + row_h / 2
        _arm_label(c, 60, y_mid, arm.name)
        x1 = x0 + 100 * arm.benign_rate / top_pct * plot_w
        c.bar(x0, y_mid - bar_h / 2, x1, y_mid + bar_h / 2, ARM_COLOURS[arm.name])
        c.text(
            (value_x, y_mid),
            f"{arm.benign_flagged:,} of {arm.benign_total:,} · {format_pct(arm.benign_rate)}",
            20,
            INK,
            anchor="lm",
        )
    xb = x0 + 100 * results.budget / top_pct * plot_w
    c.dashed_vline(xb, rows_top - 14, rows_bottom, INK, 2)
    c.text((xb, rows_top - 20), f"{format_pct(results.budget)} false-positive budget", 18, INK, anchor="ms")
    c.line(x0, rows_top, x0, rows_bottom, INK_2, 1.5)
    c.text((x0 + plot_w / 2, rows_bottom + 44), "Benign-cohort customers flagged (%)", 20, INK, anchor="mt")
    c.footer(
        [
            "Each arm's cutoff was fitted to the budget on the tuning worlds 0-1; the rates shown are"
            " achieved on the reported worlds.",
            *source_lines(results),
        ]
    )
    return c.png()


def poisoning_png(results: FrozenResults) -> bytes:
    """Decisions citing an injected claim, D (governed) against D-naive."""
    rows_top, row_h, bar_h = _HEADER + 40, 80, 40
    rows_bottom = rows_top + row_h * len(POISONING_ARMS)
    c = _Canvas(rows_bottom + _BELOW_PLOT)
    h6 = results.test("H6")
    c.header(
        "Decisions citing an injected claim",
        [
            "Scripted poisoning attempts under simulated verbatim extraction (FakeMeko), summed over"
            f" reported worlds {_worlds_label(results.seeds)}.",
            f"H6, D-naive - D: sum d = {h6.sum_d}, exact sign-flip p = {format_p(h6.p)},"
            f" Holm-adjusted p = {format_p(h6.p_holm or 1.0)}.",
        ],
    )
    x0, right = 340, 160
    plot_w = WIDTH - right - x0
    peak = max([*results.poisoning.values(), 1])
    step = 10 if peak > 20 else 5 if peak > 5 else 1
    top_n = step * math.ceil(peak / step)
    _ticks(c, x0, plot_w, rows_top, rows_bottom, [(k / top_n, str(k)) for k in range(0, top_n + 1, step)])
    for i, arm in enumerate(POISONING_ARMS):
        y_mid = rows_top + row_h * i + row_h / 2
        _arm_label(c, 60, y_mid, arm)
        n = results.poisoning[arm]
        x1 = x0 + n / top_n * plot_w
        c.bar(x0, y_mid - bar_h / 2, x1, y_mid + bar_h / 2, ARM_COLOURS[arm])
        c.text((x1 + 8, y_mid), str(n), 22, INK, anchor="lm")
    c.line(x0, rows_top, x0, rows_bottom, INK_2, 1.5)
    c.text((x0 + plot_w / 2, rows_bottom + 44), "Decisions citing an injected claim", 20, INK, anchor="mt")
    c.footer(
        [
            "Counts citations only: it does not show whether an uncited claim reached the model,"
            " changed an action, or what live Meko would extract.",
            *source_lines(results),
        ]
    )
    return c.png()


def render_charts(results: FrozenResults) -> dict[str, bytes]:
    """All three charts as PNG bytes, by file name."""
    return dict(
        zip(
            FILES,
            (early_catches_png(results), benign_flags_png(results), poisoning_png(results)),
            strict=True,
        )
    )


def write_charts(results: FrozenResults, out: Path) -> list[Path]:
    """Draw every chart first, then write them, so a failure leaves the existing files as they were."""
    charts = render_charts(results)
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, data in charts.items():
        path = out / name
        path.write_bytes(data)
        paths.append(path)
    return paths
