"""Evaluation with a live model (needs LLM_API_KEY; optional LLM_BASE_URL, LLM_MODEL). Cached sunshine data.

    LLM_API_KEY=... python3 tests/run_llm_eval.py      writes tests/llm_eval_results.json

1. Fact extraction: the LLM back-end on the scripted cases of run_tests.py, scored against the same expected facts
   as the rule parser.
2. Baseline: the same model answers the same questions without tools or knowledge base; its verdict and power
   limit are scored against the expected ones. This measures what the agent design adds over a plain chatbot.
"""
import datetime
import json
import os
import sys

_KEY = os.environ.get("LLM_API_KEY")
import run_tests  # noqa: E402  (removes LLM_API_KEY from the environment on import)
if _KEY:
    os.environ["LLM_API_KEY"] = _KEY
import agents  # noqa: E402
import llm     # noqa: E402

BASELINE_PROMPT = """You advise consumers on plug-in (balcony) solar kits. Answer from your own knowledge for the
date given. Return JSON only:
{"verdict": "allowed" | "conditional" | "not_allowed" | "cannot_determine",
 "power_limit_w": legal AC power limit in watts where the user lives, or null if you cannot determine it}
"conditional" means allowed subject to someone's consent, such as a landlord's."""


def run():
    n = dict(facts_need=0, facts_ok=0, verdict=0, limit=0, pipeline_verdict=0, cases=0)
    misses, rows = [], []
    for cid, text, date, verdict, limit, _, exp_facts, extra in run_tests.CASES:
        if not text:
            continue
        n["cases"] += 1
        r = agents.advise(text, extra.get("facts"), datetime.date.fromisoformat(date))
        n["pipeline_verdict"] += r["eligibility"]["verdict"] == verdict
        for k, v in exp_facts.items():
            n["facts_need"] += 1
            if r["facts"].get(k) == v:
                n["facts_ok"] += 1
            else:
                misses.append("%s: %s expected %r, got %r" % (cid, k, v, r["facts"].get(k)))
        try:
            b = json.loads(llm.chat(BASELINE_PROMPT, "Date: %s\nQuestion: %s" % (date, text), json_mode=True))
        except Exception as e:
            b = {"error": type(e).__name__}
        n["verdict"] += b.get("verdict") == verdict
        n["limit"] += b.get("power_limit_w") == limit
        rows.append({"case": cid, "expected": [verdict, limit], "pipeline_with_llm": r["eligibility"]["verdict"],
                     "pipeline_backend": r["trace"][0]["action"], "baseline": b})
    c = n["cases"]
    return {"model": os.environ.get("LLM_MODEL", "gpt-4o-mini"), "cases": c,
            "fact_extraction_accuracy_llm_backend": "%d/%d" % (n["facts_ok"], n["facts_need"]),
            "fact_extraction_misses": misses,
            "pipeline_verdict_accuracy_llm_backend": "%d/%d" % (n["pipeline_verdict"], c),
            "baseline_verdict_accuracy_no_tools": "%d/%d" % (n["verdict"], c),
            "baseline_power_limit_accuracy_no_tools": "%d/%d" % (n["limit"], c)}, rows


if __name__ == "__main__":
    if not llm.enabled():
        sys.exit("LLM_API_KEY is not set; this evaluation needs a live model.")
    summary, rows = run()
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "llm_eval_results.json")
    with open(path, "w") as f:
        json.dump({"summary": summary, "cases": rows}, f, indent=2)
    print(json.dumps(summary, indent=2))
