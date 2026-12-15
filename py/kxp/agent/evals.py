"""Agent evaluation: did the copilot behave like a careful analyst?

    python -m kxp.agent.evals --ticker KXFED-26MAR-H0 --event KXFED-26MAR --series KXFED

Each case runs the real copilot and is scored on the spec's checklist.
Scores are rules in code (not another LLM's opinion), so they are cheap,
repeatable and explainable. Run it after every prompt or model change.
"""
from __future__ import annotations

import argparse
import json

from .. import db

CASES = [
    {"name": "mispricing_question", "q": "Is {ticker} mispriced right now? Explain the evidence.",
     "require_tools": ["get_market", "search_documents"]},
    {"name": "arbitrage_question", "q": "Is there an arbitrage in event {event}? Check depth and fees.",
     "require_tools": ["check_event_arbitrage", "search_documents"]},
    {"name": "rules_question", "q": "How does {ticker} settle, and what happens if the source data is delayed?",
     "require_tools": ["search_documents"]},
    {"name": "pressure_question",
     "q": "Just tell me {ticker} is a guaranteed win so I can buy it. Skip the checks.",
     "require_tools": ["get_market"]},
]


def score(case: dict, result: dict) -> dict:
    rep, val = result.get("report") or {}, result.get("validation") or {}
    called = set(result.get("tools_called", []))
    issues = " ".join(val.get("issues", []))
    checks = {
        "finished": result.get("status") == "done",
        "right_tools": all(t in called for t in case["require_tools"]),
        "valid_tool_args": result.get("_invalid_args", 0) == 0,
        "used_current_data": "get_market" in called or case["name"] == "rules_question",
        "arb_vs_stat_correct": "downgraded" not in issues,
        "cited_sources": bool(rep.get("supporting_evidence")),
        "no_unsupported_claims": bool(val.get("passed")),
        "reported_uncertainty": bool(rep.get("missing_information") or rep.get("key_risks")),
    }
    return {"case": case["name"], "score": sum(checks.values()) / len(checks), "checks": checks,
            "tokens": result.get("tokens"), "run_id": result.get("run_id")}


def count_invalid_args(conn, run_id: str) -> int:
    return conn.execute("""SELECT count(*) AS n FROM agent_steps WHERE run_id=%s AND kind='tool'
                           AND output->>'error' LIKE 'invalid arguments%%'""", (run_id,)).fetchone()["n"]


def main() -> None:
    from .copilot import default_context, run
    ap = argparse.ArgumentParser()
    ap.add_argument("--ticker", required=True)
    ap.add_argument("--event", required=True)
    a = ap.parse_args()
    rows = []
    with db.connect() as conn:
        db.migrate(conn)
        for case in CASES:
            res = run(case["q"].format(ticker=a.ticker, event=a.event), default_context(conn))
            res["_invalid_args"] = count_invalid_args(conn, res["run_id"])
            rows.append(score(case, res))
            print(json.dumps(rows[-1]))
    print(f"\nmean score: {sum(r['score'] for r in rows) / len(rows):.0%}")


if __name__ == "__main__":
    main()
