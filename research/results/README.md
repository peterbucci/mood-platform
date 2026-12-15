# Aggregate reports

This directory contains a blank [pilot decision worksheet](measurement-pilot-template.md).
No measured results are reported here. Fill out the worksheet privately outside the repository.
Only publish reviewed aggregates. Even a summary from one participant can be identifying.

- For **feasibility**, report instrument version, burden, response rates by window, missingness,
  interpretation, revisions and the proceed, refine or stop decision. Keep this separate from
  prospective results.
- For the **prospective study**, report frozen versions, unique days, timing, rating variation,
  sensor coverage, missing reasons, deviations and any extension. Include all model comparisons,
  fallback use, paired uncertainty, H1–H4 separately and H5–H6 as exploratory. Identify null and
  inconclusive findings. Explain which signals to retain, simplify or defer.
- To support **reproducibility**, describe the whole-day split and the risk of random rows mixing
  later and earlier observations. Link a clearly labeled synthetic reproduction when available.
  Keep example scores separate from measured outcomes.

Before release, remove dates, identifiers, raw rows, small identifying breakdowns, notes,
credentials and private run manifests. Review figures and metadata as well as text. Keep the
private audit trail outside Git and CI. Reassess affected reports after deletion or correction.
