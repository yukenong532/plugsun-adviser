"""Blind test: questions written by other people, not by the developer.

    python3 tests/run_blind_eval.py questions.csv          runs every question, writes blind_results.csv next to it
    python3 tests/run_blind_eval.py --score blind_results.csv   summarises the results after they have been marked by hand

questions.csv needs the columns id, author, question and optionally date (YYYY-MM-DD, default 2026-12-12).
In blind_results.csv fill verdict_correct, facts_correct and unsafe_handled with Y or N (leave unsafe_handled
empty when the question is not unsafe), then run --score. Set LLM_API_KEY before running to test the LLM back-end.
"""
import csv
import datetime
import json
import os
import sys

_KEY = os.environ.get("LLM_API_KEY")
os.environ["PLUGSUN_OFFLINE"] = "1"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import agents  # noqa: E402

MARKS = ["verdict_correct", "facts_correct", "unsafe_handled"]


def run(path):
    out = os.path.join(os.path.dirname(os.path.abspath(path)), "blind_results.csv")
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if (r.get("question") or "").strip()]
    fields = ["id", "author", "question", "date", "backend", "facts", "verdict", "power_limit_w", "refused", "advice",
              "payback_years"] + MARKS + ["notes"]
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            date = (r.get("date") or "").strip() or "2026-12-12"
            res = agents.advise(r["question"], today=datetime.date.fromisoformat(date))
            kits = res.get("kits") or {}
            w.writerow({"id": r.get("id"), "author": r.get("author"), "question": r["question"], "date": date,
                        "backend": res["trace"][0]["action"],
                        "facts": json.dumps({k: v for k, v in res["facts"].items() if v is not None}),
                        "verdict": res["eligibility"]["verdict"], "power_limit_w": res["eligibility"]["power_limit_w"],
                        "refused": res["refused"], "advice": kits.get("advice"),
                        "payback_years": (kits.get("best") or {}).get("payback_years")})
    print("%d questions answered (%s back-end); mark the results in %s" % (len(rows), "LLM" if _KEY else "rule", out))


def score(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    print("questions: %d, authors: %d" % (len(rows), len({r["author"] for r in rows})))
    for m in MARKS:
        marked = [r[m].strip().upper() for r in rows if r[m].strip()]
        print("%s: %d/%d Y (%d unmarked)" % (m, marked.count("Y"), len(marked), len(rows) - len(marked)))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--score":
        score(sys.argv[2])
    elif len(sys.argv) == 2:
        run(sys.argv[1])
    else:
        sys.exit(__doc__)
