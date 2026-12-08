"""Collect every PR (human, bot and agentic) of the AIDev study repositories from the GitHub API.

Builds the study dataset: one row per PR created in [--start, --end] in each repository of the AIDev CSV
(`phase-2/data/aidev_study_prs.csv`, from `phase-2/02_prepare_aidev_for_study.ipynb`). AIDev is only used for the
list of repositories, their cohort / treatment month / controls, and to label which PRs are agentic. All PR states
are fetched fresh from GitHub, so every PR has the same follow-up time.

Repositories are processed by relevance to the study (cohort main, then control, then early) and, within a cohort,
by stars (most first). Repositories without a language in AIDev (mostly lists and collections, not software) are
skipped unless --include-no-language is given; see decisions/0003-github-api-collection.md. If the run stops, the
next run continues where it left off.

Outputs (in --output-dir, default: this folder):
  study_prs.csv    one row per PR
  study_repos.csv  one row per processed repository: current name, status, PR counts (also the progress log)

PR size (additions, deletions, changed files) is slow for GitHub to compute, so it is collected afterwards by
`collect_pr_sizes.py`, which reads study_prs.csv and looks PRs up by `pr_node_id`.

Authentication: GITHUB_TOKEN environment variable, or the GitHub CLI token (`gh auth login`).

Examples:
  python dataset/collect_github_prs.py                       # study window 2024-01-01 .. 2026-03-31
  python dataset/collect_github_prs.py --limit 20            # quick test on the 20 highest-priority repos
  python dataset/collect_github_prs.py --start 2024-07-01 --end 2026-03-31
"""
from __future__ import annotations

import argparse
import base64
import csv
import http.client
import json
import socket
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_AIDEV_CSV = ROOT / "phase-2" / "data" / "aidev_study_prs.csv"
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent

# Study window from decisions/0001-study-timeline.md
DEFAULT_START, DEFAULT_END = "2024-01-01", "2026-03-31"
COHORT_PRIORITY = {"main": 0, "control": 1, "early": 2}

SEARCH_CAP = 1000          # GitHub search returns at most 1,000 results per query
MIN_POINTS_LEFT = 100      # pause all workers until the quota resets below this

PR_FIELDS = """
  id fullDatabaseId number createdAt closedAt mergedAt state isDraft isCrossRepository authorAssociation
  author { __typename login ... on User { databaseId createdAt followers { totalCount } } ... on Bot { databaseId } }
  mergedBy { login }
  comments { totalCount }
  reviews(first: 1) { totalCount nodes { submittedAt author { login } } }
"""

REPO_COLUMNS = ["repo_id", "repo_full_name", "cohort", "first_agentic_month", "repo_language",
                "repo_stars", "repo_forks", "repo_is_fork"]
PR_COLUMNS = (REPO_COLUMNS[:2] + ["repo_current_name"] + REPO_COLUMNS[2:] + [
    "pr_id", "pr_node_id", "pr_number", "created_at", "created_month", "closed_at", "merged_at", "state",
    "is_draft", "is_cross_repository",
    "author_login", "author_type", "author_id", "author_is_bot", "author_association",
    "author_created_at", "author_account_age_days", "author_followers",
    "merged_by_login", "comments_count", "reviews_count", "first_review_at", "first_review_author_login",
    "is_agentic", "agent", "aidev_state", "aidev_merged_at", "aidev_closed_at",
])
STATUS_COLUMNS = ["priority", "repo_id", "repo_full_name", "repo_current_name", "cohort", "repo_stars",
                  "status", "is_archived", "prs_fetched", "agentic_prs_in_window", "agentic_prs_matched",
                  "queries", "seconds", "finished_at", "output_bytes"]


# --------------------------------------------------------------------------------------------- GitHub client
class GitHub:
    """Minimal GraphQL client: retries, rate-limit pauses shared across threads."""

    def __init__(self, token: str):
        self.headers = {"Authorization": f"bearer {token}", "User-Agent": "aidev-study-collector"}
        self.lock = threading.Lock()
        self.remaining = 5000
        self.reset_at = 0.0

    def _wait_for_quota(self):
        with self.lock:
            pause = self.reset_at - time.time() + 5 if self.remaining < MIN_POINTS_LEFT else 0
        if pause > 0:
            log(f"quota low ({self.remaining} points), pausing {pause / 60:.0f} min")
            time.sleep(pause)
            with self.lock:
                self.remaining = 5000

    def query(self, query: str, variables: dict | None = None, retries: int = 8) -> dict:
        query = query.replace("RATE_LIMIT", "rateLimit { remaining resetAt }")
        body = json.dumps({"query": query, "variables": variables or {}}).encode()
        for attempt in range(retries):
            self._wait_for_quota()
            req = urllib.request.Request("https://api.github.com/graphql", data=body, headers=self.headers)
            # timeout=90 only limits each socket read; GitHub sometimes keeps a connection open without answering,
            # which blocked a worker for hours. A watchdog closes the socket after REQUEST_DEADLINE seconds.
            holder, timer = {}, None
            try:
                opener = urllib.request.build_opener(_SocketCapture(holder))
                timer = threading.Timer(REQUEST_DEADLINE, _kill_socket, [holder])
                timer.start()
                with opener.open(req, timeout=90) as r:
                    out = json.load(r)
            except urllib.error.HTTPError as e:
                if e.code in (403, 429):  # secondary rate limit
                    wait_s = min(int(e.headers.get("Retry-After") or 60), 600)
                    e.close()
                    log(f"HTTP {e.code} (secondary rate limit), waiting {wait_s} s")
                    time.sleep(wait_s)
                    continue
                if e.code in (500, 502, 503, 504):
                    if attempt >= 2:
                        raise ServerError(e.code)
                    log(f"HTTP {e.code}, retrying in {5 * (attempt + 1)} s")
                    time.sleep(5 * (attempt + 1))
                    continue
                raise
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError, http.client.HTTPException,
                    json.JSONDecodeError) as e:
                killed = " (no answer within %d s)" % REQUEST_DEADLINE if holder.get("killed") else ""
                log(f"network error{killed} ({type(e).__name__}: {str(e)[:80]}), retrying in {10 * (attempt + 1)} s")
                time.sleep(10 * (attempt + 1))
                continue
            finally:
                if timer:
                    timer.cancel()
            errors = out.get("errors") or []
            if any(e.get("type") == "RATE_LIMITED" for e in errors):
                log("GraphQL RATE_LIMITED, waiting 60 s")
                time.sleep(60)
                continue
            data = out.get("data")
            if data is None:
                if any("Something went wrong" in (e.get("message") or "") for e in errors):
                    raise ServerError(f"GraphQL timeout: {errors}")  # heavy page: caller retries smaller
                raise RuntimeError(f"GraphQL error: {errors}")
            rl = data.get("rateLimit")
            if rl:
                with self.lock:
                    self.remaining = rl["remaining"]
                    self.reset_at = datetime.fromisoformat(rl["resetAt"].replace("Z", "+00:00")).timestamp()
            return data
        raise RuntimeError("GitHub API: too many retries")


REQUEST_DEADLINE = 180  # seconds for one whole GraphQL request (connect + response)


class _SocketCapture(urllib.request.HTTPSHandler):
    """HTTPS handler that remembers the connection's socket so the watchdog can close it."""

    def __init__(self, holder: dict):
        super().__init__()
        self.holder = holder

    def https_open(self, req):
        holder = self.holder

        class Conn(http.client.HTTPSConnection):
            def connect(self):
                super().connect()
                holder["sock"] = self.sock

        return self.do_open(Conn, req, context=self._context)


def _kill_socket(holder: dict):
    sock = holder.get("sock")
    if sock is not None:
        holder["killed"] = True
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


class ServerError(Exception):
    """Repeated 5xx: usually the query is too heavy; the caller retries with a smaller page."""


def github_token() -> str:
    token = os.environ.get("GITHUB_TOKEN") or subprocess.run(
        ["gh", "auth", "token"], capture_output=True, text=True).stdout.strip()
    if not token:
        sys.exit("No GitHub token: set GITHUB_TOKEN or run `gh auth login`.")
    return token


def legacy_node_id(repo_id: int) -> str:
    """GraphQL node ID derived from the numeric repository ID (follows renames)."""
    return base64.b64encode(f"010:Repository{repo_id}".encode()).decode()


# --------------------------------------------------------------------------------------------- collection
def resolve_repos(gh: GitHub, repo_ids: list[int]) -> dict[int, dict]:
    """Current name and archive status of repos, 100 per query. Missing (deleted/private) repos map to None."""
    q = """query($ids: [ID!]!) { RATE_LIMIT nodes(ids: $ids) { ... on Repository {
             databaseId nameWithOwner isArchived } } }"""
    out = {}
    for i in range(0, len(repo_ids), 100):
        chunk = repo_ids[i:i + 100]
        nodes = gh.query(q, {"ids": [legacy_node_id(r) for r in chunk]})["nodes"]
        out.update({rid: node or None for rid, node in zip(chunk, nodes)})
    return out


def fmt(ts: datetime) -> str:
    return ts.strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_repo_prs(gh: GitHub, repo: str, start: datetime, end: datetime) -> tuple[list, int]:
    """All PRs created in [start, end]. Ranges with more than 1,000 results are split in half (search cap)."""
    page_size = 100
    q = """query($q: String!, $n: Int!, $c: String) { RATE_LIMIT
             search(query: $q, type: ISSUE, first: $n, after: $c) {
               issueCount pageInfo { hasNextPage endCursor } nodes { ... on PullRequest { %s } } } }""" % PR_FIELDS
    prs, queries, ranges = {}, 0, [(start, end)]
    while ranges:
        a, b = ranges.pop()
        search = f"repo:{repo} is:pr created:{fmt(a)}..{fmt(b)} sort:created-asc"
        cursor, first = None, True
        while True:
            try:
                res = gh.query(q, {"q": search, "n": page_size, "c": cursor})["search"]
            except ServerError as e:
                if page_size <= 10:
                    raise
                page_size //= 2
                log(f"{repo}: heavy page ({str(e)[:40]}), retrying with {page_size} PRs per page")
                continue
            queries += 1
            page_size = min(100, page_size * 2)  # recover after a transient failure
            if queries % 100 == 0:
                log(f"{repo}: {queries} queries, {len(prs):,} PRs so far")
            if first and res["issueCount"] > SEARCH_CAP and b - a > timedelta(seconds=1):
                mid = a + (b - a) / 2
                ranges += [(a, mid), (mid + timedelta(seconds=1), b)]
                break
            first = False
            for node in res["nodes"]:
                if node:
                    prs[node["number"]] = node
            if not res["pageInfo"]["hasNextPage"]:
                break
            cursor = res["pageInfo"]["endCursor"]
    return list(prs.values()), queries


def to_row(node: dict, repo: dict, current_name: str, agentic: dict) -> dict:
    author = node.get("author") or {}
    login = author.get("login")
    created = node["createdAt"]
    author_created = author.get("createdAt")
    review = ((node.get("reviews") or {}).get("nodes") or [None])[0] or {}
    aidev = agentic.get(node["number"])
    row = {c: repo[c] for c in REPO_COLUMNS} | {
        "repo_current_name": current_name,
        "pr_id": node.get("fullDatabaseId"),
        "pr_node_id": node.get("id"),
        "pr_number": node["number"],
        "created_at": created,
        "created_month": created[:7],
        "closed_at": node.get("closedAt"),
        "merged_at": node.get("mergedAt"),
        "state": node.get("state"),
        "is_draft": node.get("isDraft"),
        "is_cross_repository": node.get("isCrossRepository"),
        "author_login": login,
        "author_type": author.get("__typename"),  # User, Bot, Mannequin, ... (empty: deleted account)
        "author_id": author.get("databaseId"),
        "author_is_bot": author.get("__typename") == "Bot" or login == "Copilot"
                         or bool(login and login.endswith("[bot]")),
        "author_association": node.get("authorAssociation"),
        "author_created_at": author_created,
        "author_account_age_days": (datetime.fromisoformat(created.replace("Z", "+00:00"))
                                    - datetime.fromisoformat(author_created.replace("Z", "+00:00"))).days
                                   if author_created else None,
        "author_followers": (author.get("followers") or {}).get("totalCount"),
        "merged_by_login": (node.get("mergedBy") or {}).get("login"),
        "comments_count": (node.get("comments") or {}).get("totalCount"),
        "reviews_count": (node.get("reviews") or {}).get("totalCount"),
        "first_review_at": review.get("submittedAt"),
        "first_review_author_login": (review.get("author") or {}).get("login"),
        "is_agentic": aidev is not None,
        "agent": aidev["agent"] if aidev else None,
        "aidev_state": aidev["aidev_state"] if aidev else None,
        "aidev_merged_at": aidev["aidev_merged_at"] if aidev else None,
        "aidev_closed_at": aidev["aidev_closed_at"] if aidev else None,
    }
    return row


def process_repo(gh, repo, resolved, agentic, start, end) -> tuple[list[dict], dict]:
    t0 = time.time()
    status = {"repo_id": repo["repo_id"], "repo_full_name": repo["repo_full_name"], "cohort": repo["cohort"],
              "repo_stars": repo["repo_stars"], "priority": repo["priority"],
              "agentic_prs_in_window": len(agentic)}
    if resolved is None:
        return [], status | {"status": "not_found", "prs_fetched": 0, "agentic_prs_matched": 0,
                             "queries": 0, "seconds": 0}
    name = resolved["nameWithOwner"]
    try:
        nodes, queries = fetch_repo_prs(gh, name, start, end)
    except Exception as e:  # keep going; the repo is retried on the next run
        log(f"ERROR {name}: {e}")
        return [], status | {"status": "error", "repo_current_name": name}
    rows = [to_row(n, repo, name, agentic) for n in nodes]
    return rows, status | {"status": "done", "repo_current_name": name, "is_archived": resolved["isArchived"],
                           "prs_fetched": len(rows), "agentic_prs_matched": sum(r["is_agentic"] for r in rows),
                           "queries": queries, "seconds": round(time.time() - t0, 1)}


# --------------------------------------------------------------------------------------------- I/O + resume
def log(msg: str):
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def load_aidev(path: Path, start: datetime, end: datetime, include_no_language: bool):
    df = pd.read_csv(path)
    df = df.astype(object).where(df.notna(), None)  # missing values -> empty CSV cells, not "nan"
    repos = df.drop_duplicates("repo_id")[REPO_COLUMNS]
    if not include_no_language:
        repos = repos[repos["repo_language"].notna()]
    repos = (repos
             .assign(_cohort_rank=lambda d: d["cohort"].map(COHORT_PRIORITY).fillna(9))
             .sort_values(["_cohort_rank", "repo_stars"], ascending=[True, False])
             .drop(columns="_cohort_rank").reset_index(drop=True))
    repos["priority"] = range(1, len(repos) + 1)
    created = pd.to_datetime(df["created_at"], utc=True)
    in_window = df[(created >= start) & (created <= end)]
    agentic = {rid: {int(r.pr_number): {"agent": r.agent, "aidev_state": r.aidev_state,
                                        "aidev_merged_at": r.aidev_merged_at, "aidev_closed_at": r.aidev_closed_at}
                     for r in g.itertuples()}
               for rid, g in in_window.groupby("repo_id")}
    return repos, agentic


def prepare_outputs(prs_path: Path, status_path: Path, columns: list[str]) -> set[int]:
    """Create the files or resume: drop PR rows written after the last completed repo, return finished repo ids."""
    if not status_path.exists():
        with open(prs_path, "w", newline="") as f:
            csv.writer(f).writerow(columns)
        with open(status_path, "w", newline="") as f:
            csv.writer(f).writerow(STATUS_COLUMNS)
        return set()
    with open(prs_path, newline="") as f:
        header = next(csv.reader(f))
    if header != columns:
        sys.exit(f"{prs_path} was written by another version of this script (different columns). "
                 "Move it away or use another --output-dir.")
    status = pd.read_csv(status_path)
    finished = status[status["status"].isin(["done", "not_found"])]
    committed = int(status["output_bytes"].max()) if len(status) else 0
    if committed and prs_path.stat().st_size > committed:
        with open(prs_path, "r+b") as f:  # partial write of an interrupted repo
            f.truncate(committed)
    # errors are retried: keep only their latest outcome by rewriting the log without them
    status[status["status"] != "error"].to_csv(status_path, index=False)
    return set(finished["repo_id"].astype(int))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--aidev-csv", type=Path, default=DEFAULT_AIDEV_CSV)
    p.add_argument("--start", default=DEFAULT_START, help="first creation date, inclusive (YYYY-MM-DD)")
    p.add_argument("--end", default=DEFAULT_END, help="last creation date, inclusive (YYYY-MM-DD)")
    p.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    p.add_argument("--workers", type=int, default=6, help="repositories fetched in parallel")
    p.add_argument("--include-no-language", action="store_true",
                   help="also fetch repositories without a language (excluded by default, decision 0003)")
    p.add_argument("--limit", type=int, help="only the N highest-priority repositories (for testing)")
    args = p.parse_args()

    start = datetime.combine(date.fromisoformat(args.start), datetime.min.time(), timezone.utc)
    end = datetime.combine(date.fromisoformat(args.end), datetime.max.time().replace(microsecond=0), timezone.utc)
    columns = PR_COLUMNS
    args.output_dir.mkdir(parents=True, exist_ok=True)
    prs_path, status_path = args.output_dir / "study_prs.csv", args.output_dir / "study_repos.csv"

    repos, agentic = load_aidev(args.aidev_csv, start, end, args.include_no_language)
    if args.limit:
        repos = repos.head(args.limit)
    finished = prepare_outputs(prs_path, status_path, columns)
    todo = repos[~repos["repo_id"].isin(finished)]
    log(f"Window {fmt(start)} .. {fmt(end)}; {len(repos):,} repos, {len(finished):,} already done, "
        f"{len(todo):,} to fetch with {args.workers} workers")
    if todo.empty:
        return

    gh = GitHub(github_token())
    log("Resolving current repository names ...")
    resolved = resolve_repos(gh, todo["repo_id"].astype(int).tolist())

    t0, done, n_prs = time.time(), 0, 0
    repo_iter = iter(todo.to_dict("records"))
    with ThreadPoolExecutor(args.workers) as pool, \
            open(prs_path, "a", newline="") as f_prs, open(status_path, "a", newline="") as f_status:
        w_prs = csv.DictWriter(f_prs, fieldnames=columns)
        w_status = csv.DictWriter(f_status, fieldnames=STATUS_COLUMNS)

        def submit():
            repo = next(repo_iter, None)
            if repo is None:
                return None
            rid = int(repo["repo_id"])
            return pool.submit(process_repo, gh, repo, resolved.get(rid), agentic.get(rid, {}),
                               start, end)

        pending = {fut for fut in (submit() for _ in range(args.workers * 2)) if fut}
        while pending:
            finished_now, pending = wait(pending, return_when=FIRST_COMPLETED)
            for fut in finished_now:
                rows, status = fut.result()
                w_prs.writerows(rows)
                f_prs.flush()
                status |= {"finished_at": fmt(datetime.now(timezone.utc)),
                           "output_bytes": os.path.getsize(prs_path)}
                w_status.writerow(status)
                f_status.flush()
                done += 1
                n_prs += len(rows)
                if done % 25 == 0 or done == len(todo):
                    rate = done / (time.time() - t0)
                    log(f"{done:,}/{len(todo):,} repos, {n_prs:,} PRs, quota {gh.remaining}, "
                        f"ETA {(len(todo) - done) / rate / 3600:.1f} h")
                nxt = submit()
                if nxt:
                    pending.add(nxt)
    log(f"Finished: {prs_path} ({prs_path.stat().st_size / 1e6:.0f} MB), {status_path}")


if __name__ == "__main__":
    main()
