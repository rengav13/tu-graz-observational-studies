"""Settings and the data hand-off between the phase-2 notebooks.

03_corrected_study_panel builds the panel, explores it and estimates the IPW weights (sections 1-2), then
saves the analysis data with `write_study_data`. The 04_* experiments and 05_build_study_panel load it
with `read_study_data`; 05 adds the repository flags (study_flags.py) for 06_event_study_did. Every file
stores the settings it was built with, and the readers refuse files built with other settings, so no
notebook silently runs on stale data.
"""
import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

WINDOW_START, WINDOW_END = "2024-01", "2026-03"  # collected window (0001)
ANALYSIS_START = "2024-04"  # decision 0004: Jan – Mar 2024 only screens for established repositories
CLEAN_END = "2025-12"  # last month in which every control repository is still untreated
EVENT_MIN, EVENT_MAX = -12, 6  # event window used in the trend analyses and the event study
MERGE_CAP_DAYS = 30  # decision 0001: merged within 30 days, time to merge capped at 30 days
SEED = 42

TREATED_COLOR, CONTROL_COLOR, MUTED = "#2a78d6", "#eb6834", "#52514e"

DATA_DIR = Path(__file__).parent / "data"
PANEL_PATH = DATA_DIR / "study_panel.parquet"
IPW_PATH = DATA_DIR / "ipw_weights.parquet"
# Increase when 03 changes in a way that changes the panel or the weights, so that later notebooks ask for a rerun.
DATA_VERSION = 1


def month_index(s):
    """'YYYY-MM' -> months since January 2024 (2024-01 = 0)."""
    s = pd.Series(s, dtype="str")
    return (s.str[:4].astype(int) - 2024) * 12 + s.str[5:7].astype(int) - 1


def month_label(i):
    return f"{2024 + i // 12}-{i % 12 + 1:02d}"


CLEAN_END_IDX = int(month_index([CLEAN_END]).iloc[0])
ANALYSIS_START_IDX = int(month_index([ANALYSIS_START]).iloc[0])
N_MONTHS = int(month_index([WINDOW_END]).iloc[0]) + 1


def set_plot_style():
    plt.style.use("default")  # ignore any dark theme from the editor or a matplotlibrc
    plt.rcParams.update({
        "figure.facecolor": "white", "axes.facecolor": "white", "savefig.facecolor": "white",
        "text.color": "#0b0b0b", "axes.titlecolor": "#0b0b0b", "xtick.color": MUTED, "ytick.color": MUTED,
        "figure.dpi": 110, "axes.spines.top": False, "axes.spines.right": False,
        "axes.grid": True, "grid.color": "#e4e3df", "grid.linewidth": 0.6,
        "axes.edgecolor": MUTED, "axes.labelcolor": "#0b0b0b", "lines.linewidth": 2,
    })


def data_settings():
    return {"data_version": DATA_VERSION, "window_start": WINDOW_START, "window_end": WINDOW_END,
            "analysis_start": ANALYSIS_START, "clean_end": CLEAN_END, "event_window": [EVENT_MIN, EVENT_MAX],
            "merge_cap_days": MERGE_CAP_DAYS, "seed": SEED}


def _write(df, path, extra=None, settings=None):
    settings = data_settings() if settings is None else settings
    table = pa.Table.from_pandas(df)
    meta = {**(table.schema.metadata or {}),
            b"study_data": json.dumps({"settings": settings, **(extra or {})}).encode()}
    pq.write_table(table.replace_schema_metadata(meta), path)


def _read(path, settings=None, producer="03_corrected_study_panel.ipynb"):
    settings = data_settings() if settings is None else settings
    if not path.exists():
        raise FileNotFoundError(f"{path} not found: run {producer} first.")
    meta = json.loads((pq.read_schema(path).metadata or {}).get(b"study_data", b"{}"))
    if meta.get("settings") != settings:
        raise ValueError(f"{path} was built with {meta.get('settings')}, but the current settings are "
                         f"{settings}: rerun {producer}.")
    return pd.read_parquet(path), meta


def write_study_data(panel, ipw, rng):
    """Save the analysis panel, the cohort IPW weights {cohort: Series} and the state of the random stream."""
    DATA_DIR.mkdir(exist_ok=True)
    _write(panel, PANEL_PATH, {"rng_state": rng.bit_generator.state})
    _write(pd.DataFrame({str(g): w for g, w in ipw.items()}), IPW_PATH)


def read_study_data():
    """-> panel, ipw, rng. The rng continues the random stream where 03 left it."""
    panel, meta = _read(PANEL_PATH)
    weights, _ = _read(IPW_PATH)
    ipw = {int(g): weights[g] for g in weights.columns}
    rng = np.random.default_rng(SEED)
    rng.bit_generator.state = meta["rng_state"]
    return panel, ipw, rng
