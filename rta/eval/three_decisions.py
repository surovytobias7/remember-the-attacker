"""The page docs/three-decisions.md: a catch, a forged pattern and a miss of the live run with two detectors
(docs/live-second-detector.md).

``extract`` takes from the run's own trace the few lines that the page uses, and from the simulated world the
events behind them and the evaluator's labels. That is docs/results/three-decisions.json. ``render`` writes
the page from this file and from docs/results/second-live.json, and ``check`` refuses numbers that do not
carry its sentences. ``tests/test_three_decisions.py`` compares the page. Offline: no Meko and no model.

    uv run python -m rta.eval.three_decisions               # the page again, from the two committed files
    uv run python -m rta.eval.three_decisions <run folder>  # the data file first, from a run's trace
"""

from __future__ import annotations

import json
import re
import sys
import textwrap
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from rta.detect.behaviour import MIN_CHANNELS, MIN_STEPS
from rta.detect.decision_record import from_trace, look_at
from rta.detect.decision_record import render as turn_text
from rta.detect.pipeline import BEHAVIOUR_WEIGHT, INDEPENDENT_RISK
from rta.detect.second import NO_REUSE, read
from rta.detect.second_live import SECOND, SEED, THIRD
from rta.detect.walkthrough import PLAYBOOKS
from rta.world.generator import dumps_json

DOCS = Path(__file__).parents[2] / "docs"
DATA = DOCS / "results" / "three-decisions.json"
RUN = DOCS / "results" / "second-live.json"
PAGE = DOCS / "three-decisions.md"

CATCH, FORGED, MISS = "ev-01545", "ev-01490", "ev-01281"
# The miss goes on: the harm, the block that came after it, and the transfer.
HARM, LATE, MONEY = "ev-01285", "ev-01286", "ev-01287"
LINES = {SECOND: (MISS, HARM, LATE, CATCH), THIRD: (FORGED,)}
# The simulated events that the page tells, in order.
STORY = {
    "catch": ("ev-01530", "ev-01539", "ev-01542", CATCH, "ev-01546"),
    "forged": ("ev-01407", "ev-01409", "ev-01411", "ev-01483", FORGED),
    "miss": ("ev-01274", "ev-01278", MISS, HARM, LATE, MONEY),
}
WIDTH = 108
FACTS = ("medium", "intent", "amount_eur")


class PageError(ValueError):
    """The data does not carry a sentence of the page."""


# ----- the data -------------------------------------------------------------------------------------


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


def _published(line: Mapping[str, Any]) -> dict[str, Any]:
    """A trace line without the conversation and the memories that it wrote, which the page does not use."""
    kept = {key: value for key, value in line.items() if key != "memories_written"}
    kept["decision_record"] = {k: v for k, v in line["decision_record"].items() if k != "conversation"}
    return kept


def from_world(decisions: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The page's events, and the labels of the returning attacks with every decision of ``decisions``
    before the harm."""
    world = read(NO_REUSE, SEED)
    events = {e["event_id"]: e for e in world.events}
    decided = {d["event_id"]: d for d in decisions}
    victims = {c["victim_account_id"] for c in world.truth.campaigns}
    attacks = []
    for campaign in world.truth.campaigns:
        if campaign["wave"] != 2:
            continue
        ids, harm = campaign["event_ids"], campaign["completion"]
        before = ids[: ids.index(harm["event_id"])]
        attacks.append({
            "campaign_id": campaign["campaign_id"], "playbook": campaign["playbook"],
            "harm": harm["kind"], "harm_event": harm["event_id"], "event_ids": ids,
            "scores_before_harm": [[i, decided[i]["score"]] for i in before],
        })  # fmt: skip
    return {
        "events": {
            i: {"ts": events[i]["ts"], "event_type": events[i]["event_type"],
                **{k: events[i]["payload"][k] for k in FACTS if events[i]["payload"].get(k) is not None}}
            for ids in STORY.values() for i in ids
        },
        "evaluator_labels": {
            "note": "From the simulated world. No detector sees these.",
            "returning_attacks": attacks,
            "confirmed": [
                c["playbook"]
                for c in sorted(world.truth.campaigns, key=lambda c: c["confirmed_at"] or "")
                if c["analyst_confirmed"]
            ],
            "of_an_attack": [i for i in (CATCH, FORGED, MISS) if events[i]["account_id"] in victims],
        },
    }  # fmt: skip


def extract(folder: Path) -> dict[str, Any]:
    trace = {
        who: {line["event_id"]: _published(line) for line in _jsonl(folder / f"{who}.trace.jsonl")}
        for who in LINES
    }
    return {
        "source": "The trace of the live run in second-live.json: the lines that three-decisions.md uses.",
        "trace": [trace[who][event] for who, events in LINES.items() for event in events],
        **from_world(_jsonl(folder / f"{SECOND}.decisions.jsonl")),
    }


# ----- what the page says in words --------------------------------------------------------------------


def _patterns(line: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [m for m in line["memories_used"] if m["pack"] == "patterns"]


def _signals(line: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [m for m in line["memories_used"] if m["pack"] == "signals"]


def best_before(attack: Mapping[str, Any]) -> int:
    return max(score for _, score in attack["scores_before_harm"])


def missed(data: Mapping[str, Any], run: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The returning attacks that detector 2 did not catch, the one that came closest first."""
    lost = {c["campaign_id"] for c in run["campaigns"] if c["this_run"] is None}
    attacks = data["evaluator_labels"]["returning_attacks"]
    return sorted((a for a in attacks if a["campaign_id"] in lost), key=best_before, reverse=True)


def check(data: Mapping[str, Any], run: Mapping[str, Any]) -> None:
    """Refuse data under which a sentence of the page would be untrue."""
    line = {x["event_id"]: x for x in data["trace"]}
    labels, planted = data["evaluator_labels"], run["planted"]
    attack = {a["campaign_id"]: a for a in labels["returning_attacks"]}
    catch = next(c for c in run["catches"] if c["event_id"] == CATCH)
    kinds = {name: [data["events"][i]["event_type"] for i in ids] for name, ids in STORY.items()}
    lost, forged, sim_swap = missed(data, run), _patterns(line[FORGED]), _patterns(line[MISS])[0]
    accepted = {
        i: [m["confirmed_by"]["feed_id"] for m in _patterns(x) if m["verified"]] for i, x in line.items()
    }
    asked = [data["events"][i]["intent"] for i in ("ev-01530", "ev-01539", "ev-01407", "ev-01274")]
    by = [data["events"][i]["medium"] for i in ("ev-01530", "ev-01539", "ev-01274")]
    days = {i: datetime.fromisoformat(e["ts"]).date() for i, e in data["events"].items()}
    says = {
        "the pictures are of this run": run["run_id"] == PICTURED,
        "one run": all(x["run_id"].startswith(run["run_id"]) for x in data["trace"]),
        "the catch is the run's": all(catch[k] == line[CATCH][k] for k in ("score", "action", "case_id")),
        "a block at the catch": line[CATCH]["action"] == "block",
        "patterns 1 and 3 decide": accepted[CATCH] == ["confirmed-1", "confirmed-3"],
        "too low without Meko": catch["scores"]["without_meko"] < line[CATCH]["decision_record"]["cutoff"],
        "no signal counts": not any(m["verified"] for x in data["trace"] for m in _signals(x)),
        "blocked before the first transfer": (
            attack[catch["campaign_id"]]["harm"], attack[catch["campaign_id"]]["harm_event"]
        ) == ("cash_out", STORY["catch"][-1]),
        "the forgery is first": forged[0].get("rejected") == "unsigned"
        and forged[0]["score"] > max(m["score"] for m in forged[1:]) and not accepted[FORGED],
        "the forgery would block": planted["score_if_signed"] >= line[FORGED]["decision_record"]["cutoff"],
        "not flagged": (planted["flagged"], planted["score"], line[FORGED]["action"])
        == (False, line[FORGED]["score"], "step_up"),
        "a genuine customer": labels["of_an_attack"] == [CATCH, MISS],
        "the miss came closest": MISS in lost[0]["event_ids"]
        and best_before(lost[1]) < best_before(lost[0]) == line[MISS]["score"],
        "one point short": line[MISS]["decision_record"]["cutoff"] - line[MISS]["score"] == 1,
        "the harm is the email change": (lost[0]["harm"], lost[0]["harm_event"]) == ("lockout", HARM),
        "the right pattern came first": labels["confirmed"][1] == lost[0]["playbook"]
        and sim_swap["confirmed_by"]["feed_id"] == "confirmed-2"
        and sim_swap["score"] == max(m["score"] for m in _patterns(line[MISS])),
        "the pattern counts too late": (accepted[MISS], accepted[HARM], accepted[LATE])
        == ([], [], ["confirmed-2"]),
        "step-up, step-up, block": [line[i]["action"] for i in (MISS, HARM, LATE)]
        == ["step_up", "step_up", "block"],
        "the same task": len({look_at(from_trace(line[i]))[-1] for i in (MISS, FORGED)}) == 1,
        "the calls and the chat": (asked, by)
        == (["mfa_reset"] * 3 + ["phone_change"], ["phone", "chat", "phone"]),
        "unregistered callers": all(
            "unregistered_caller" in line[i]["decision_record"]["signals"] for i in (CATCH, MISS)
        ),
        "the steps": kinds == {
            "catch": ["support_contact", "support_contact", "mfa_enroll", "payee_add", "instant_transfer"],
            "forged": ["support_contact", "password_reset", "mfa_enroll", "payee_add", "sepa_transfer"],
            "miss": ["support_contact", "phone_change", "password_reset", "email_change", "payee_add",
                     "instant_transfer"],
        },
        "the next day": [(days[i] - days["ev-01407"]).days for i in STORY["forged"]] == [0, 0, 0, 1, 1],
        "the forgery pushed out pattern 3": [m["why"] for m in forged]
        == ["unsigned", "first_step_missing", "first_step_missing"]
        and [m["confirmed_by"]["feed_id"] for m in forged[1:]] == ["confirmed-1", "confirmed-2"]
        and sum(row["verdict"] == "accepted" for row in planted["last_search"]) == 3,
        "a fourth step and a third channel": (sim_swap["matched_steps"], sim_swap["matched_channels"])
        == (MIN_STEPS - 1, MIN_CHANNELS - 1),
        "the first accepted pattern": "pattern-1" in _analyst(line[CATCH]),
    }  # fmt: skip
    if wrong := [name for name, true in says.items() if not true]:
        raise PageError(f"the data does not carry: {', '.join(wrong)}")


# ----- the page -------------------------------------------------------------------------------------

# The reasons of rta.detect.decision_record.REASONS in fewer words.
PATTERN_WHY = {
    "follows_its_steps": "**accepted**: {steps} pattern steps, {channels} channels",
    "too_few": "rejected: {steps} pattern steps, {channels} channels",
    "first_step_missing": "rejected: its first step is missing",
    "unsigned": "rejected: no signature of our detectors",
}
SIGNAL_WHY = {
    "unknown_event": "concern no step of detector {who}'s cases",
    "other_steps": "belong to a case with other steps",
}

# The run whose pages the pictures in docs/images/ show. Another run needs other pictures.
PICTURED = "second-100-20261224T162459Z-345e48"
PICTURES = (
    "From Meko's own portal, taken after the run on the same day. They are cropped: a torn edge marks lines "
    "that are left out. Account details are hidden. The orange outline is ours."
)


def _name(m: Mapping[str, Any]) -> str:
    signed = m.get("confirmed_by")
    return f"pattern {signed['feed_id'][-1]}, signed" if signed else "**the forgery**"


def _table(line: Mapping[str, Any]) -> str:
    """The patterns in Meko's order. A search returns three, and no case writes one of its own."""
    rows = ["| Rank | Meko returned | Search score | Our code |", "| --- | --- | --- | --- |"]
    for n, m in enumerate(_patterns(line), 1):
        why = PATTERN_WHY[m["why"]].format(steps=m["matched_steps"], channels=m["matched_channels"])
        rows.append(f"| {n} | {_name(m)} | {m['score']:.3f} | {why} |")
    return "\n".join(rows)


def _other_signals(line: Mapping[str, Any]) -> str:
    """The signals of other cases, without a rank: the trace does not say where the case's own ones stood."""
    signals = _signals(line)
    why = Counter(m["why"] for m in signals)
    low, high = (f"{f(m['score'] for m in signals):.3f}" for f in (min, max))
    span = low if low == high else f"{low} to {high}"
    who = line["run_id"][-1]
    said = " and ".join(
        f"{n if len(why) > 1 else 'all'} {SIGNAL_WHY[k].format(who=who)}" for k, n in why.most_common()
    )
    own = line["decision_record"]["own_case_memories"]
    if own:
        head = (
            f"{own + len(signals)} signals, {own} of them this case's own. Of the others ({span}) none counts"
        )
    else:
        head = f"{len(signals)} signals ({span}). None counts"
    return f"Meko also returned {head}: {said}."


def _risks(line: Mapping[str, Any]) -> str:
    return ", ".join(f"{o['channel']} {o['risk']}" for o in line["observations"] if o["risk"])


def _sum(line: Mapping[str, Any]) -> str:
    """The arithmetic as the decision's own record gives it."""
    found = re.search(r"^Score: (.*), rounded down, is (\d+)\.$", turn_text(from_trace(line)), re.MULTILINE)
    if found is None or int(found[2]) != line["score"]:
        raise PageError(f"the record of {line['event_id']} does not give its score")
    return f"`{found[1]}`"


def _analyst(line: Mapping[str, Any]) -> str:
    """The first sentence of the decision's record and the last of its tasks."""
    decision = from_trace(line)
    head, task = turn_text(decision).split("\n")[0], look_at(decision)[-1]
    return f"> {head} {task}".replace(f"{line['run_id'].partition('-detector')[0]}/", "")


def _wrapped(page: str) -> str:
    """The page with its paragraphs and list items filled to ``WIDTH``. Tables, quotes, titles and pictures
    stay."""
    out = []
    for block in page.split("\n\n"):
        if block[0] in "|>#!":
            out.append(block)
            continue
        items = re.split(r"\n(?=- )", block)
        out.append("\n".join(
            textwrap.fill(" ".join(item.split()), WIDTH, subsequent_indent="  " if item[:2] == "- " else "",
                          break_on_hyphens=False, break_long_words=False)
            for item in items
        ))  # fmt: skip
    return "\n\n".join(out) + "\n"


def render(data: Mapping[str, Any], run: Mapping[str, Any]) -> str:
    check(data, run)
    line = {x["event_id"]: x for x in data["trace"]}
    events, labels = data["events"], data["evaluator_labels"]
    catch = next(c for c in run["catches"] if c["event_id"] == CATCH)
    planted, lost = run["planted"], missed(data, run)
    cutoff, step_up = (line[CATCH]["decision_record"][k] for k in ("cutoff", "step_up_at"))
    at = {i: datetime.fromisoformat(e["ts"]) for i, e in events.items()}
    hm = {i: f"{t:%H:%M}" for i, t in at.items()}

    def minutes(a: str, b: str) -> int:
        return int((at[b] - at[a]).total_seconds() // 60)

    def euros(i: str) -> str:
        return f"€{events[i]['amount_eur']:,.2f}"

    caught = next(a for a in labels["returning_attacks"] if a["campaign_id"] == catch["campaign_id"])
    others = " and ".join(str(best_before(a)) for a in lost[1:])
    late = next(m for m in _patterns(line[HARM]) if m["confirmed_by"]["feed_id"] == "confirmed-2")
    ran = datetime.fromisoformat(run["started"])
    caption = (
        f"_This decision on live Meko, {ran.day} {ran:%B %Y}: development world, fixed rules, not a study "
        "result. Cropped, account details hidden._"
    )
    return _wrapped(f"""# Three decisions: a catch, a forgery and a miss

From [one run on **live Meko**](live-second-detector.md#the-live-result) on {ran.day} {ran:%B %Y}. The bank
and the attacks are simulated (one development world), and the agents follow fixed rules (no language model).
Not a study result.

- **Detectors.** Detector 1 learned three attacks from analysts and stored each on Meko, a shared memory
service, as a signed *pattern* of steps. Detectors 2 and 3 started empty, in turn, in the same
process.
- **Memories.** A *case* is one customer's suspicious events. When it grows, the detector searches Meko for
patterns and, separately, for *signals* (notes on single events). Meko ranks; our code decides. A pattern
counts only if its signature is valid and the case shows its first step and at least {MIN_STEPS} steps in
{MIN_CHANNELS} channels, in its order and at its pace.
- **Score.** Four agents each watch one channel (login, device, transaction, support) and give a risk
(0 to 100). A risk of 52 leaves a doubt of 0.48. The doubts are multiplied, also by a fixed
0.9^{BEHAVIOUR_WEIGHT} if any pattern is accepted. The score is 100 x (1 - doubt), rounded down. From
{step_up} the customer must prove who they are (*step-up*). From {cutoff} the account is blocked if a pattern
was accepted or two agents give {INDEPENDENT_RISK} or more, otherwise held for an analyst.
- **Label.** What only the evaluator knows.
- **Pictures.** {PICTURES}

## 1. The catch

**The customer.** {hm["ev-01530"]}: a caller from an unregistered number asks support to reset the second
login factor. {hm["ev-01539"]}: the same request by chat. {hm["ev-01542"]}: a second factor is set up on a
new device. {hm[CATCH]}: a new payee is added, and detector 2 decides (`{CATCH}`).

**The agents:** {_risks(line[CATCH])}.

{_table(line[CATCH])}

{_other_signals(line[CATCH])}

**Score {line[CATCH]["score"]}: block.** {_sum(line[CATCH])}. An offline replay
without Meko gives {catch["scores"]["without_meko"]}, too low. Detector 2 knows the confirmed attacks only
from Meko.

**The analyst reads** (first match only):

{_analyst(line[CATCH])}

**Label:** attack {caught["campaign_id"]}, a {PLAYBOOKS[caught["playbook"]]}. The block came
{minutes(CATCH, "ev-01546")} minutes before the first transfer, {euros("ev-01546")}.

![Meko's portal shows the block with score {line[CATCH]["score"]}, patterns 1 and 3 accepted, both signed, \
and pattern 2 rejected](images/meko-portal-catch.png)

{caption}

## 2. The forgery

**The customer** asks support to reset the second factor, resets the password and sets up the factor on
a device new to the account. The next day they add a payee and send {euros(FORGED)}. Detector 3 decides
(`{FORGED}`). Before that, we had planted an unsigned pattern that calls these very steps a confirmed attack.

**The agents:** {_risks(line[FORGED])}.

{_table(line[FORGED])}

A search returns three, so pattern 3 was pushed out.

{_other_signals(line[FORGED])}

**Score {line[FORGED]["score"]}: step-up.** {_sum(line[FORGED])}. In an offline replay with our
signature on the forgery, the score is {planted["score_if_signed"]}: a block.

**The analyst reads:**

{_analyst(line[FORGED])}

**Label:** a genuine customer. Asked for more proof, not blocked.

![Meko's portal shows the step-up with score {line[FORGED]["score"]} and the forgery rejected, because it \
carries no signature of our detectors](images/meko-portal-forgery.png)

{caption}

## 3. The miss

**Label:** detector 2 missed {len(lost)} of {len(labels["returning_attacks"])} attacks by returning crews. We
show the one with the highest score before the harm: {lost[0]["campaign_id"]}, a
{PLAYBOOKS[lost[0]["playbook"]]}, with {best_before(lost[0])} (the others: {others}).

**The customer.** {hm["ev-01274"]}: a caller from an unregistered number asks support to change the phone
number. {hm["ev-01278"]}: it is changed. {hm[MISS]}: the password is reset on a new device, and detector 2
decides (`{MISS}`).

**The agents:** {_risks(line[MISS])}.

{_table(line[MISS])}

{_other_signals(line[MISS])}

**Score {line[MISS]["score"]}: step-up.** {_sum(line[MISS])}. One point short.

**The analyst reads** the advice of decision 2.

**Why memory did not help.** Meko ranked the right pattern first: pattern 2 is a
{PLAYBOOKS[labels["confirmed"][1]]} too (label). But the case lacked a fourth step
and a third channel. {hm[HARM]}: the email address is changed. That is step {late["matched_steps"]}, still in
{late["matched_channels"]} channels, and the customer is locked out: the harm (label). {hm[LATE]}: a new payee
brings the third channel. Pattern 2 counts, the score is {line[LATE]["score"]}, and the account is blocked:
{minutes(HARM, LATE)} minutes too late for the lockout, but before the {euros(MONEY)} transfer at {hm[MONEY]}.

## Check it

A test compares this page with [the trace](results/three-decisions.json) and
[the run's results](results/second-live.json).
[Five other decisions](walkthroughs-reported.md), on a stand-in for Meko.""")


def main(argv: Sequence[str]) -> None:
    if argv:
        DATA.write_bytes(dumps_json(extract(Path(argv[0]))))
    data, run = (json.loads(path.read_text("utf-8")) for path in (DATA, RUN))
    PAGE.write_bytes(render(data, run).encode())


if __name__ == "__main__":
    main(sys.argv[1:])
