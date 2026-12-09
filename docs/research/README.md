# Research

Background research for the ContextCon Challenge 3 entry.

- **Final report:** [reports/Meko výskum Remember the Attacker.md](reports/Meko%20výskum%20Remember%20the%20Attacker.md) covers how Meko works, existing solutions and their gaps, the target project design, the problem breakdown and the schedule.
- **Research notes** (sources for the report), in [research_notes/](research_notes/Meko%20výskum%20Remember%20the%20Attacker/):
  - `meko_features_internals.md`: Meko features, docs and source code
  - `meko_hands_on_tests.md`: experiments against the live Meko API
  - `agent_memory_landscape.md`: other agent-memory systems and research
  - `ato_fraud_domain.md`: account takeover attacks, vendors, datasets, evaluation, synthetic data spec
  - `architecture_build_plan.md`: stack, sub-problems, schedule
  - `research_phase_2.md`: gaps closed before the build (ranking under noise, AMP features, structured output with Haiku and Opus, fact checks)
- **Test scripts** for the hands-on experiments: [`spikes/meko/`](../../spikes/meko/README.md) and [`spikes/llm/`](../../spikes/llm/haiku_structured.py)

Hands-on results take precedence over documentation where the two disagree.
