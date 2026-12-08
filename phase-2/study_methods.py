"""Estimators and plot helpers shared by the phase-2 notebooks (03, the 04_* experiments and 06)."""
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from linearmodels.panel import PanelOLS
from scipy import stats

from study_config import ANALYSIS_START_IDX, CLEAN_END_IDX, EVENT_MIN

OUTCOMES = {
    "y_merged": "log(1 + merged PRs)",
    "y_merged_human": "log(1 + merged non-agentic PRs)",
    "y_hours": "log(1 + median hours to merge)",
    "y_hours_human": "log(1 + median hours to merge, non-agentic)",
}


def outcome_axes():
    fig, axes = plt.subplots(2, 2, figsize=(12, 8))
    return fig, axes.ravel()


def att_event_study(df, y, rng, ctrl_weights=None, n_boot=499, e_min=EVENT_MIN):
    """Cohort-by-cohort DiD against the controls. `ctrl_weights`: {cohort: Series of control weights} (IPW).

    `rng` draws the Poisson bootstrap weights (repository-level bootstrap)."""
    d = df[df.time <= CLEAN_END_IDX]
    # one column per calendar month 0 … CLEAN_END_IDX, so column position = time (months before the window are empty)
    wide = d.pivot(index="repo_id", columns="time", values=y).reindex(columns=range(CLEAN_END_IDX + 1))
    info = d.drop_duplicates("repo_id").set_index("repo_id").loc[wide.index]
    Y = wide.to_numpy()
    M = ~np.isnan(Y)
    Y0 = np.where(M, Y, 0.0)

    ctrl = (info.treated == 0).to_numpy()
    groups = {"c": ctrl}
    for g in sorted(info.loc[info.treated == 1, "group"].unique()):
        groups[g] = ((info.treated == 1) & (info.group == g)).to_numpy()

    def wmean(W, mask):
        # W: (B, N) -> (B, T) weighted means of the repositories in `mask`
        return (W[:, mask] @ Y0[mask]) / np.maximum(W[:, mask] @ M[mask], 1e-12)

    N = len(info)
    W_all = np.vstack([np.ones(N), rng.poisson(1.0, size=(n_boot, N))]).astype(float)
    # row 0 = point estimate, rows 1.. = bootstrap draws (the propensity scores are kept fixed)
    means, ctrl_means = {}, {}
    for g in [k for k in groups if k != "c"]:
        means[g] = wmean(W_all, groups[g])
        cw = (np.ones(N) if ctrl_weights is None
              else ctrl_weights[g].reindex(info.index).fillna(0).to_numpy())
        ctrl_means[g] = wmean(W_all * cw[None, :], ctrl)

    rows = []
    cohorts = [g for g in groups if g != "c"]
    sizes = {g: groups[g].sum() for g in cohorts}
    for e in range(e_min, CLEAN_END_IDX - min(cohorts) + 1):
        if e == -1:
            continue
        parts, ws = [], []
        for g in cohorts:
            t, base = g + e, g - 1
            if ANALYSIS_START_IDX <= t <= CLEAN_END_IDX:
                mg, mc = means[g], ctrl_means[g]
                parts.append((mg[:, t] - mg[:, base]) - (mc[:, t] - mc[:, base]))
                ws.append(sizes[g])
        ws = np.array(ws, float) / sum(ws)
        est = np.sum(np.vstack(parts).T * ws, axis=1)
        rows.append({"event_time": e, "att": est[0], "se": np.nanstd(est[1:], ddof=1),
                     "ci_low": np.nanpercentile(est[1:], 2.5), "ci_high": np.nanpercentile(est[1:], 97.5),
                     "cohorts": len(ws)})
    rows.append({"event_time": -1, "att": 0.0, "se": 0.0, "ci_low": 0.0, "ci_high": 0.0, "cohorts": len(cohorts)})
    return pd.DataFrame(rows).sort_values("event_time").set_index("event_time")


EFFECTS = {"repo_id": "EntityEffects", "time": "TimeEffects"}


def fe_ols(df, y, xs, fes=("repo_id",)):
    """OLS of y on xs with the fixed effects `fes` absorbed (PanelOLS); SEs clustered by repository."""
    d = df.dropna(subset=[y, *xs]).set_index(["repo_id", "time"])
    formula = f"{y} ~ {' + '.join(xs)} + {' + '.join(EFFECTS[fe] for fe in fes)}"
    # auto_df=False + count_effects=True: count the absorbed effects in the degrees of freedom in every model.
    # (By default PanelOLS skips them when a single effect is nested in the clusters, so the one-way and
    # two-way models would use different small-sample corrections.)
    fit = PanelOLS.from_formula(formula, data=d).fit(
        cov_type="clustered", cluster_entity=True, debiased=True, group_debias=True,
        auto_df=False, count_effects=True)
    ci = fit.conf_int()
    res = pd.DataFrame({"coef": fit.params, "se": fit.std_errors,
                        "ci_low": ci["lower"], "ci_high": ci["upper"], "p": fit.pvalues})
    res.attrs.update(n_obs=int(fit.nobs), n_clusters=int(fit.entity_info.total),
                     V=fit.cov, df_resid=int(fit.df_resid))
    return res


def lincom(res, weights):
    """Estimate and SE of a linear combination of coefficients, e.g. {'event_time': 1, 'event_time_post': 1}."""
    w = pd.Series(weights).reindex(res.index).fillna(0)
    est = float(w @ res.coef)
    se = float(np.sqrt(w @ res.attrs["V"] @ w))
    df = res.attrs["df_resid"]
    half = stats.t.ppf(0.975, df) * se
    return pd.Series({"coef": est, "se": se, "ci_low": est - half, "ci_high": est + half,
                      "p": float(2 * stats.t.sf(abs(est / se), df))})
