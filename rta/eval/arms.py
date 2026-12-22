"""The arms of the research report's "Evaluation compares five arms" and the protocol.

| Arm     | Channel agents | Shared memory                         |
|---------|----------------|---------------------------------------|
| B0      | rules          | none                                  |
| A       | model          | none                                  |
| B       | model          | raw signals (``rta-signals``)         |
| C       | model          | signals plus confirmed patterns       |
| D       | model          | C plus scripted poisoning, governed   |
| D-naive | model          | C plus scripted poisoning, raw logged |

Arms D and D-naive (``rta.detect.poisoning``, docs/poisoning.md, command ``rta poisoning``) run in
the harness for H6: each is fitted on the tuning worlds like every arm (decision 4 of the
protocol) and replays every evaluation world once for its count of decisions citing an injected
claim; its τ decides whether H6 can run (τ = 101 enters H6 with p = 1). Their detection and
descriptive rows are a description only (``rta.eval.added_rows``). ``available`` is true for the arms
that the detection tests compare, with a row in the arms table.

**Rules shape.** Model agents cost the developer's Claude Code subscription time, so development
runs can replace every arm's channel agents with the rules agents (``agents="rules"``). Such a
run has the arms' memory but not their agents: A then equals B0 exactly, and nothing it shows is
a result about the arms as the protocol defines them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Agents = Literal["rules", "model"]


@dataclass(frozen=True)
class Arm:
    name: str
    agents: Agents
    memory: Literal["off", "signals", "patterns"]
    poisoning: Literal["none", "governed", "naive"] = "none"
    question: str = ""

    @property
    def available(self) -> bool:
        return self.poisoning == "none"

    def with_agents(self, agents: Agents | None) -> Arm:
        """This arm with every channel agent replaced (``None`` keeps the arm's own agents)."""
        if agents is None or agents == self.agents:
            return self
        return Arm(self.name, agents, self.memory, self.poisoning, self.question)

    @property
    def run_key(self) -> tuple[str, str, str]:
        """Two arms with the same key produce the same replay, so one run serves both."""
        return (self.agents, self.memory, self.poisoning)


ARMS: tuple[Arm, ...] = (
    Arm("B0", "rules", "off", question="Is the LLM worth it at all?"),
    Arm("A", "model", "off", question="Baseline: four channel agents, no shared memory"),
    Arm("B", "model", "signals", question="Does cross-channel sharing catch attacks earlier?"),
    Arm("C", "model", "patterns", question="Does remembering the attacker help on waves 2 and 3?"),
    Arm("D", "model", "patterns", "governed", question="Does governance stop poisoning?"),
    Arm("D-naive", "model", "patterns", "naive", question="What poisoning does without governance"),
)


def arm_by_name(name: str) -> Arm:
    for arm in ARMS:
        if arm.name == name:
            return arm
    raise ValueError(f"unknown arm {name!r}; the arms are {', '.join(a.name for a in ARMS)}")
