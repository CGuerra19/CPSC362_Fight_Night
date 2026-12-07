"""Eval harness (FNA-30, results writer FNA-38).

Runs every test case through every pipeline version, scores each result,
and saves one line per (case, version) to eval/results/results.jsonl.

    python -m eval.run_eval                          # full sweep
    python -m eval.run_eval --cases tc01 --versions v1 v4
    python -m eval.run_eval --no-judge               # skip the Gemini judge
    python -m eval.run_eval --judge-missing          # judge saved results that have no judge score yet
    python -m eval.run_eval --summary                # score table from the saved results

Pairs already in the results file are skipped, so after a rate-limit stop
the same command picks up where it left off.
"""

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

from app.data import load_fighters
from app.pipeline import llm
from app.pipeline.dispatcher import run_matchup
from app.pipeline.schemas import ContractError
from app.pipeline.versions import VERSIONS

from . import checks, judge

EVAL_DIR = Path(__file__).parent
CASES_PATH = EVAL_DIR / "test_cases.json"
RESULTS_DIR = EVAL_DIR / "results"
RESULTS_PATH = RESULTS_DIR / "results.jsonl"
SUMMARY_PATH = RESULTS_DIR / "summary.md"

CALLS_PER_MATCHUP = 3  # two Stage 1 profiles + one Stage 2 analysis


# ---- Running -----------------------------------------------------------------

def run_one(case, version, fighters, use_judge):
    """Run one case through one version. Returns the line to save."""
    calls = 0

    def counting_complete(system, user, **kwargs):
        nonlocal calls
        calls += 1
        return llm.complete(system, user, **kwargs)

    record = {"case": case["id"], "version": version, "ran_at": _now()}
    start = time.time()
    try:
        result = run_matchup(fighters[case["fighter_a"]], fighters[case["fighter_b"]], version,
                             complete=counting_complete, repairs=1)
    except ContractError as e:
        # Still the wrong shape after one re-ask: that counts as a failed run.
        record.update(status="contract_error", error=str(e)[:300], calls=calls)
        return record

    record.update(
        status="ok",
        seconds=round(time.time() - start, 1),
        calls=calls,
        # More than 3 calls means at least one reply needed a re-ask.
        first_try=calls == CALLS_PER_MATCHUP,
        winner=result["analysis"]["predicted_winner_id"],
        method=result["analysis"]["method"],
        confidence=result["analysis"]["confidence"],
        fact_coverage=checks.fact_coverage(result, case, fighters),
        forbidden=checks.forbidden_claims(result, case, fighters),
        judge=None,
        result=result,
    )
    if use_judge:
        record["judge"] = _try_judge(result, fighters)
    return record


def _try_judge(result, fighters):
    """A judge failure shouldn't throw away the Groq run it was scoring.
    Save None instead and fill it in later with --judge-missing."""
    try:
        return judge.judge(result, fighters)
    except judge.JudgeError as e:
        print(f"    judge skipped: {e}")
        return None


def sweep(cases, versions, fighters, use_judge):
    done = {(r["case"], r["version"]) for r in read_results()}
    todo = [(c, v) for c in cases for v in versions if (c["id"], v) not in done]
    print(f"{len(done)} already saved, {len(todo)} to run")

    for i, (case, version) in enumerate(todo, 1):
        print(f"[{i}/{len(todo)}] {case['id']} {version}: {case['fighter_a']} vs {case['fighter_b']}")
        for attempt in range(1, 4):
            try:
                record = run_one(case, version, fighters, use_judge)
                break
            except llm.LLMError as e:
                # The per-minute limit clears in under a minute: wait and
                # retry this pair. The daily limit, a bad key, or Groq being
                # down won't: stop cleanly. Everything finished is saved.
                if e.kind == "rate_limit" and "per minute" in str(e) and attempt < 3:
                    print("    per-minute limit, waiting 60s")
                    time.sleep(60)
                    continue
                print(f"\nStopped: {e}")
                print("Run the same command again later to continue.")
                return False
        append_result(record)
        print("    " + _one_line(record))
    return True


def judge_missing(fighters):
    records = read_results()
    missing = [r for r in records if r["status"] == "ok" and r.get("judge") is None]
    print(f"{len(missing)} saved result(s) need a judge score")
    for r in missing:
        r["judge"] = _try_judge(r["result"], fighters)
        print(f"  {r['case']} {r['version']}: {r['judge'] and r['judge']['overall']}")
    write_results(records)


# ---- Saving (FNA-38) ------------------------------------------------------------

def read_results():
    if not RESULTS_PATH.exists():
        return []
    with open(RESULTS_PATH, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def append_result(record):
    """One line per run, written as soon as the run finishes, so stopping
    halfway loses at most the run in progress."""
    RESULTS_DIR.mkdir(exist_ok=True)
    with open(RESULTS_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


def write_results(records):
    tmp = RESULTS_PATH.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")
    tmp.replace(RESULTS_PATH)


# ---- Summary -----------------------------------------------------------------------

def summarize(records, versions):
    """One row per version: the averages the report (FNA-32) compares."""
    rows = []
    for v in versions:
        runs = [r for r in records if r["version"] == v]
        ok = [r for r in runs if r["status"] == "ok"]
        judged = [r["judge"]["overall"] for r in ok if r.get("judge")]
        rows.append({
            "version": v,
            "runs": len(runs),
            "valid": f"{len(ok)}/{len(runs)}",
            "first_try": _pct(sum(r["first_try"] for r in ok), len(ok)),
            "accuracy": _avg([r["fact_coverage"]["accuracy"] for r in ok]),
            "coverage": _avg([r["fact_coverage"]["coverage"] for r in ok]),
            "forbidden": _avg([len(r["forbidden"]) for r in ok], digits=2),
            "clean": _pct(sum(not r["forbidden"] for r in ok), len(ok)),
            "judge": _avg(judged, digits=2) if judged else "-",
        })
    return rows


def summary_markdown(rows, records):
    lines = [
        "| Version | Valid | First try | Stat accuracy | Expected stats cited | Forbidden claims / run | Clean runs | Judge (1-5) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(f"| {r['version']} | {r['valid']} | {r['first_try']} | {r['accuracy']} | {r['coverage']} "
                     f"| {r['forbidden']} | {r['clean']} | {r['judge']} |")

    lines += ["", "Predicted winner per case:", "",
              "| Case | " + " | ".join(r["version"] for r in rows) + " |",
              "|---" * (len(rows) + 1) + "|"]
    by_pair = {(r["case"], r["version"]): r for r in records}
    for case in sorted({r["case"] for r in records}):
        cells = []
        for row in rows:
            r = by_pair.get((case, row["version"]))
            cells.append(r.get("winner", r["status"]) if r else "-")
        lines.append(f"| {case} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


# ---- Helpers -----------------------------------------------------------------------

def _avg(values, digits=3):
    return round(sum(values) / len(values), digits) if values else "-"


def _pct(n, total):
    return f"{round(100 * n / total)}%" if total else "-"


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _one_line(r):
    if r["status"] != "ok":
        return f"FAILED ({r['status']})"
    fc = r["fact_coverage"]
    j = r["judge"]["overall"] if r.get("judge") else "-"
    return (f"winner {r['winner']}, accuracy {fc['accuracy']}, coverage {fc['coverage']}, "
            f"forbidden {len(r['forbidden'])}, judge {j}")


def main():
    parser = argparse.ArgumentParser(description="Run the V1-V4 eval.")
    parser.add_argument("--cases", nargs="+", help="case ids (default: all)")
    parser.add_argument("--versions", nargs="+", default=list(VERSIONS), help="versions (default: all)")
    parser.add_argument("--no-judge", action="store_true", help="skip the Gemini judge")
    parser.add_argument("--judge-missing", action="store_true", help="judge saved results that have no score")
    parser.add_argument("--summary", action="store_true", help="print the score table and stop")
    parser.add_argument("--allow-unverified", action="store_true",
                        help="run even though fighters.json is not verified (for testing only)")
    args = parser.parse_args()

    load_dotenv()
    with open(CASES_PATH, encoding="utf-8") as f:
        all_cases = json.load(f)["cases"]
    fighters = {f["id"]: f for f in load_fighters.all_fighters()}

    if not args.summary and not load_fighters.data_status()["verified"] and not args.allow_unverified:
        sys.exit("fighters.json is not verified yet, so the scores would be meaningless. "
                 "Finish FNA-40 first, or pass --allow-unverified for a test run.")

    if args.judge_missing:
        judge_missing(fighters)
    elif not args.summary:
        cases = [c for c in all_cases if not args.cases or c["id"] in args.cases]
        sweep(cases, args.versions, fighters, use_judge=not args.no_judge)

    records = read_results()
    rows = summarize(records, args.versions)
    table = summary_markdown(rows, records)
    SUMMARY_PATH.parent.mkdir(exist_ok=True)
    SUMMARY_PATH.write_text(table, encoding="utf-8")
    print("\n" + table)


if __name__ == "__main__":
    main()
