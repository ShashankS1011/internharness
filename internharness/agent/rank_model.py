"""Features and coefficients for within-eligibility ranking."""

FEATURE_NAMES = (
    "shrunk_coverage",
    "covered_count",
    "missing_required_count",
    "partial_credit_share",
    "preferred_coverage",
    "fallback_mention_balance",
    "field_distance",
    "eligibility_group",
)

# tools/fit_ranking.py, five student-grouped folds. Learned 150/216 (69.4%);
# hand-set 163/216 (75.5%). Within the same eligibility prefix: 43/77 vs 56/77.
# These are the all-development coefficients. Serving keeps the hand-set scorer.
FITTED_WEIGHTS = (
    0.0625214667282,
    0.362734855865,
    -0.171635675337,
    -0.00745985651337,
    -0.046796531405,
    -0.00814740358808,
    0.0,
    0.0,
)
USE_LEARNED_RANKING = False
ACTIVE_WEIGHTS = FITTED_WEIGHTS if USE_LEARNED_RANKING else None
