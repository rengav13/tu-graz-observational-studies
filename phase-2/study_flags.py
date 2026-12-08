"""Repository flags from the 04_* experiments (decision 0005).

The definitions live here so that 05_build_study_panel.ipynb and the experiments use exactly the same ones.
05 adds the flags to the panel of 03 and saves it with `write_flagged_panel`; 06_event_study_did.ipynb
loads it with `read_analysis_data`.

| flag                      | measured        | source experiment                         |
| ------------------------- | --------------- | ----------------------------------------- |
| real_adopter              | after adoption  | 04_experiment_real_adopters               |
| always_merging            | whole window    | 04_experiment_time_to_merge_composition, option 1 |
| regular_before_adoption   | before adoption | 04_experiment_time_to_merge_composition, option 3 |
"""
import numpy as np
import pandas as pd

from study_config import (ANALYSIS_START_IDX, CLEAN_END_IDX, DATA_DIR, EVENT_MAX, EVENT_MIN, SEED, _read, _write,
                          data_settings, read_study_data)

ADOPTION_USE_WINDOW = (1, 3)  # months after adoption in which continued agent use is measured
PRE_PERIOD = (ANALYSIS_START_IDX, ANALYSIS_START_IDX + 11)  # April 2024 – March 2025 (the covariate window)
REGULAR_MIN_MONTHS = 10  # months with a merge, out of the 12 pre-period months

FLAGGED_PANEL_PATH = DATA_DIR / "study_panel_flagged.parquet"
FLAGS = ["real_adopter", "always_merging", "regular_before_adoption"]


def agentic_months_after_adoption(panel, window=ADOPTION_USE_WINDOW):
    """Treated repositories -> number of months in `window` (event time) with at least one agentic PR.

    Every cohort is observed through e = 3 (the December 2025 cohort through March 2026)."""
    t = panel[(panel.treated == 1) & panel.event_time.between(*window)]
    return t.assign(used=t.opened_agentic > 0).groupby("repo_id").used.sum()


def real_adopter(panel):
    """True: at least one agentic PR in months 1-3 after adoption; False: one-off trier.

    Missing (<NA>) for the controls: their months 1-3 after adoption lie partly after March 2026."""
    flag = pd.Series(pd.NA, index=pd.Index(panel.repo_id.unique(), name="repo_id"), dtype="boolean")
    used = agentic_months_after_adoption(panel)
    flag.loc[used.index] = used >= 1
    return flag


def always_merging(panel, col="merged"):
    """A merge (`col` > 0) in every month the repository is observed in the event study: April 2024 – December
    2025 for the controls, e = -12 … 6 within that range for the treated repositories.

    `col="merged_human"` gives the version for non-agentic PRs. Measured after adoption too."""
    w = panel[panel.time.between(ANALYSIS_START_IDX, CLEAN_END_IDX)
              & ((panel.treated == 0) | panel.event_time.between(EVENT_MIN, EVENT_MAX))]
    return (w[col] > 0).groupby(w.repo_id).all()


def pre_period_merge_months(panel):
    """Number of months with a merge in April 2024 – March 2025, before every cohort's adoption."""
    pre = panel[panel.time.between(*PRE_PERIOD)]
    return (pre.merged > 0).groupby(pre.repo_id).sum()


def regular_before_adoption(panel, min_months=REGULAR_MIN_MONTHS):
    """A merge in at least `min_months` of the 12 pre-period months (pre-treatment)."""
    return pre_period_merge_months(panel) >= min_months


def add_flags(panel):
    """Panel -> the same panel with one column per flag (constant within a repository)."""
    flags = pd.DataFrame({"real_adopter": real_adopter(panel), "always_merging": always_merging(panel),
                          "regular_before_adoption": regular_before_adoption(panel)})
    flags["always_merging"] = flags["always_merging"].fillna(False).astype(bool)
    flags["regular_before_adoption"] = flags["regular_before_adoption"].fillna(False).astype(bool)
    return panel.drop(columns=FLAGS, errors="ignore").join(flags, on="repo_id")


def flag_settings():
    return {**data_settings(), "flags": {"adoption_use_window": list(ADOPTION_USE_WINDOW),
                                         "pre_period": list(PRE_PERIOD), "regular_min_months": REGULAR_MIN_MONTHS}}


def write_flagged_panel(panel, rng):
    """Save the flagged panel; the random stream of 03 is passed through so 06 continues it."""
    _write(panel, FLAGGED_PANEL_PATH, {"rng_state": rng.bit_generator.state}, settings=flag_settings())


def read_analysis_data():
    """-> flagged panel (05), IPW weights (03), rng continuing the random stream of 03."""
    panel, meta = _read(FLAGGED_PANEL_PATH, settings=flag_settings(), producer="05_build_study_panel.ipynb")
    _, ipw, _ = read_study_data()
    rng = np.random.default_rng(SEED)
    rng.bit_generator.state = meta["rng_state"]
    return panel, ipw, rng
