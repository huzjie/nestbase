"""Evaluation: score the fleet, not the model.

The metric set exists because "accuracy" alone is gameable by a fleet that
claims everything and verifies nothing. Every headline number here has an
adversarial twin:

  solved          vs  false_success      (claims without evidence)
  usd_per_solve   vs  tokens            (cheap by doing less)
  done_fraction   vs  abandoned_visible (hiding the failures)
"""

from nestbase.eval.suite import Suite, Case, run_case
from nestbase.eval.rubric import Rubric, grade_run
from nestbase.eval.report import EvalReport

__all__ = ["Suite", "Case", "run_case", "Rubric", "grade_run", "EvalReport"]
