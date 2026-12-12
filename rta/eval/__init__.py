"""The evaluation harness: arms, operating points, the primary test, the family of five secondary
tests and the descriptive results of docs/evaluation-protocol.md.

Evaluation only: the detection pipeline never imports this package.
"""

from rta.eval.arms import ARMS, Arm, arm_by_name
from rta.eval.harness import run_eval

__all__ = ["ARMS", "Arm", "arm_by_name", "run_eval"]
