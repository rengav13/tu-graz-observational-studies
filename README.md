# AI Coding Agents and Pull Request Productivity

Group project for **Observational Studies (VU) 706.128** / **Data Science in Business 2 (PS) 355.610** at TU Graz.

**Group 1:** Ines Hodžić, Harriet Elisabeth Marie Jansen, Katharina Lienhart, Vagner Luciano da Costa Silva

## Research question

> How does the intensity of AI coding agent use in a repository affect pull request throughput and review cycle time, controlling for developer experience?

- **H1:** higher adoption → more merged PRs per month
- **H2:** higher adoption → longer time to merge

| Role | Variable |
| --- | --- |
| Treatment (X) | agentic PRs per repo-month |
| Outcomes (Y) | merged PRs per repo-month; time to merge (`merged_at - created_at`) |
| Controls | developer experience (account age, followers of the PR author), repository language |

## Data

[AIDev v5](https://huggingface.co/datasets/hao-li/AIDev) (Li, Zhang & Hassan), Hugging Face dataset `hao-li/AIDev`, pinned to revision `v5` (cutoff 2026-03-31).

- 7.69M agentic PRs, 957k repositories, 400k authors (Dec 2024 – Mar 2026)
- Six agents: OpenAI Codex, Claude Code, GitHub Copilot, Cursor, Google Jules, Devin
- Unit of analysis: pull request, aggregated to repository × month

Known limitations: the dataset only contains agent-authored PRs (no human-PR baseline); Copilot, Devin and Jules PRs (~25%) come from bot accounts, so developer experience can't be measured for them; and time to merge is not the same as review time (Codex's median is ~40 s, which suggests automated merges).

## Repository structure

```
phase-1/
  descriptive_statistics.ipynb   # downloads AIDev and reproduces the Phase 1 figures and headline numbers
  figures/                       # plots exported by the notebook
  data/                          # local slim copy of the PR table (git-ignored, created on first run)
phase-2/
  01_explore_study_timeline.ipynb    # AIDev facts behind the study timeline (decision 0001)
  02_prepare_aidev_for_study.ipynb   # builds the AIDev extract data/aidev_study_prs.csv (decision 0002)
  03_corrected_study_panel.ipynb     # sections 1-2: builds the repo x month panel from dataset/study_prs.csv, EDA, established repos (0004), balance, IPW weights
  04_experiment_trend_before_event.ipynb         # section 3: trend before vs. after the event (treated repositories only)
  04_experiment_real_adopters.ipynb              # section 3 with real adopters vs. one-off triers
  04_experiment_time_to_merge_composition.ipynb  # time to merge without composition effects (fixed composition, PR level, pre-period selection)
  05_build_study_panel.ipynb         # adds the repository flags real_adopter, always_merging, regular_before_adoption (0005)
  06_event_study_did.ipynb           # sections 4-5: static DiD, IPW event study, robustness on the flagged samples, experience, intensity, summary
  study_config.py                    # settings shared by all notebooks, and the data hand-off files with their settings check
  study_flags.py                     # definitions of the repository flags (used by 05 and the experiments)
  study_methods.py                   # estimators shared by the notebooks: event study (bootstrap), fixed-effects OLS
dataset/
  download_dataset.py            # step 1 of setup: downloads the two files below from Google Drive
  study_prs.csv                  # one row per PR, all study repositories (git-ignored, ~4.2 GB)
  study_repos.csv                # one row per repository: name, status, PR counts (git-ignored)
  collect_github_prs.py          # how study_prs.csv was collected from the GitHub API (decision 0003)
  collect_pr_sizes.py            # optional second pass: PR additions / deletions / changed files
decisions/                       # decision records: timeline, AIDev extract, GitHub API collection, established repositories, repository flags
results/
  Phase-1-ResearchDesignPresentation.pptx
```

## Getting started

Requires Python 3.12+ (the project was developed with 3.14).

### 1. Download the study dataset

The study dataset is too large for git and is shared on Google Drive:

| File | Size | Contents |
| --- | ---: | --- |
| [`study_prs.csv`](https://drive.google.com/file/d/1P4nch627Cy1WbhRPYa5z0YpLzUoWxBgv/view?usp=sharing) | ~4.2 GB | one row per PR (13.3M PRs, 24,749 repositories, January 2024 – March 2026) |
| [`study_repos.csv`](https://drive.google.com/file/d/1x46Tzl3VcEQQOy0Ey_iDGVcicDItPc6A/view?usp=sharing) | ~3.3 MB | one row per repository: current name, collection status, PR counts |

Download both into `dataset/` first:

```bash
python dataset/download_dataset.py                   
```

The script needs only the Python standard library. It resumes an interrupted download if you run it again, and it checks each file against a SHA-256 checksum. Running it when the files are already there just verifies them.

You don't need to re-collect the data from the GitHub API. `dataset/collect_github_prs.py` and [decisions/0003](decisions/0003-github-api-collection.md) document how it was built.

### 2. Install the dependencies

```bash
python -m venv .venv
source .venv/bin/activate
pip install pandas pyarrow matplotlib scikit-learn linearmodels huggingface_hub jupyter
```

### 3. Phase 1 notebook

Open and run the notebook from inside `phase-1/` (it uses relative `data/` and `figures/` paths):

```bash
cd phase-1
jupyter notebook descriptive_statistics.ipynb
```

On the first run the notebook downloads `all_pull_request.parquet` (~6.7 GB) into the Hugging Face cache (`~/.cache/huggingface`), then streams only the columns it needs into `phase-1/data/prs_light.parquet`. Later runs read the slim copy, so they're fast and use little memory (~350 MB).

### 4. Phase 2 analysis

Run the notebooks from inside `phase-2/`, in order:

1. `03_corrected_study_panel.ipynb` reads the 4.2 GB `study_prs.csv`, runs sections 1–2 and saves the corrected panel and the IPW weights to `phase-2/data/` (`study_panel.parquet`, `ipw_weights.parquet`).
2. `04_experiment_*.ipynb` (optional, any order) load that panel. `04_3_experiment_time_to_merge_composition.ipynb` also reads `study_prs.csv` for its PR-level model.
3. `05_build_study_panel.ipynb` adds the repository flags and saves `study_panel_flagged.parquet`.
4. `06_event_study_did.ipynb` loads the flagged panel for sections 4–5.

Rerun 03 when the dataset, 03 itself or `study_config.py` changes, and 05 when `study_flags.py` changes; the later notebooks stop with an error if their input files were built with other settings.

```bash
cd phase-2
jupyter notebook 03_corrected_study_panel.ipynb   # then 05_build_study_panel.ipynb, then 06_event_study_did.ipynb
```

## Phase 1 results

The notebook produces three figures in `phase-1/figures/`:

- `prs_per_month_by_agent.png`: agentic PRs per month by agent
- `repos_by_first_agentic_pr_month.png`: repositories by the month of their first agentic PR
- `hours_to_merge_and_close.png`: hours to merge / close per agent (box = IQR, whiskers = p10–p90)

Headline numbers:

- Monthly agentic PRs grew from ~0 in early 2025 to more than 1.5M in March 2026. In that month Claude Code (674k) overtook Codex (557k) and Copilot (360k).
- Repositories making their first agentic PR rose from ~11k (May 2025) to ~188k (March 2026) per month.
- The top 1% of users produce 54.5% of all PRs, and 95.3% of repositories use a single agent.
- Merge rates range from 57% (Cursor) to 88% (Claude Code).
- Median time to merge is under 30 minutes for every agent.

| Agent | PRs | Merge rate | Median minutes to merge |
| --- | ---: | ---: | ---: |
| OpenAI Codex | 3,844,602 | 86.2% | 0.6 |
| Copilot | 1,581,924 | 69.9% | 27.5 |
| Claude Code | 1,567,100 | 88.0% | 8.2 |
| Cursor | 317,453 | 57.4% | 6.9 |
| Google Jules | 296,411 | 63.4% | 9.9 |
| Devin | 77,791 | 59.6% | 17.9 |

The full research design (causal graph, identification strategy) is in `results/Phase-1-ResearchDesignPresentation.pptx`.
