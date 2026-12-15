"""Independent validation (spec step 5). The LLM's report is checked against
what the tools ACTUALLY returned. Problems are listed, and the report is
downgraded when a claim isn't backed by a tool. Code decides, not the LLM.
"""
from __future__ import annotations

from .schema import ResearchReport

TOL = 0.006  # half a cent of slack for rounding


def _last_ok(seen: dict, tool: str, key: str | None = None, value: str | None = None) -> dict | None:
    for call in reversed(seen.get(tool, [])):
        out = call["output"]
        if "error" in out:
            continue
        if key is None or str(call["args"].get(key, "")).upper() == str(value or "").upper():
            return out
    return None


def validate(r: ResearchReport, seen: dict) -> tuple[ResearchReport, dict]:
    issues: list[str] = []
    r = r.model_copy(deep=True)

    # 1) Market probability must equal the live mid we fetched.
    mk = _last_ok(seen, "get_market", "ticker", r.ticker)
    if r.market_probability is not None:
        if mk is None or mk.get("mid") is None:
            issues.append("market_probability given but get_market was never called successfully")
            r.market_probability = None
        elif abs(r.market_probability - mk["mid"]) > TOL:
            issues.append(f"market_probability {r.market_probability} != tool mid {mk['mid']}: replaced")
            r.market_probability = mk["mid"]

    # 2) Model numbers must come from the model tool.
    mp = _last_ok(seen, "get_model_probability", "ticker", r.ticker)
    model_ok = bool(mp and mp.get("available"))
    if r.model_probability is not None and (not model_ok or abs(r.model_probability - mp["model_probability"]) > TOL):
        issues.append("model_probability not backed by get_model_probability: removed")
        r.model_probability, r.estimated_edge = None, None
    if r.estimated_edge is not None and (not model_ok or abs(r.estimated_edge - mp["executable_edge"]) > TOL):
        issues.append("estimated_edge not backed by get_model_probability: replaced")
        r.estimated_edge = mp["executable_edge"] if model_ok else None

    # 3) Arbitrage claims need the engine's word.
    arb = _last_ok(seen, "check_event_arbitrage", "event_ticker", r.event_ticker) if r.event_ticker else None
    engine_best = None
    if arb:
        live = [b for b in arb.get("baskets", []) if b.get("verdict") in ("VALID", "NEEDS_REVIEW")]
        if live:
            engine_best = max(float(b["net_edge"]) for b in live)
    if r.arbitrage_net_edge is not None and (engine_best is None or abs(r.arbitrage_net_edge - engine_best) > TOL):
        issues.append("arbitrage_net_edge not backed by check_event_arbitrage: replaced")
        r.arbitrage_net_edge = engine_best

    # 4) Status must match the evidence.
    if r.analysis_status == "arbitrage_candidate" and engine_best is None:
        issues.append("status 'arbitrage_candidate' but the engine found no live basket: downgraded")
        r.analysis_status = "no_opportunity"
    if r.analysis_status == "statistical_candidate":
        if not model_ok or not mp.get("model_trustworthy") or mp.get("executable_edge", 0) <= 0:
            issues.append("status 'statistical_candidate' needs a trustworthy model with positive executable edge: downgraded")
            r.analysis_status = "no_opportunity" if model_ok else "insufficient_data"

    # 5) Citations must point at documents we actually retrieved.
    retrieved = {}
    for call in seen.get("search_documents", []):
        for h in call["output"].get("results", []):
            retrieved[h["doc_id"]] = h
    kept = []
    for e in r.supporting_evidence:
        h = retrieved.get(e.doc_id)
        if h is None:
            issues.append(f"cited doc {e.doc_id} was never retrieved: removed")
        elif e.quote.strip() and e.quote.strip()[:60].lower() not in h["text"].lower():
            issues.append(f"quote for doc {e.doc_id} not found in the retrieved text: removed")
        else:
            if h.get("suspicious"):
                r.key_risks.append(f"doc {e.doc_id} is flagged as possibly manipulative content")
            kept.append(e)
    r.supporting_evidence = kept
    if not kept:
        r.missing_information.append("no verified contract-rule citation")

    # 6) Never more confident than the checks allow.
    if issues and r.recommendation == "investigate_further" and r.analysis_status in ("no_opportunity", "insufficient_data"):
        r.recommendation = "monitor"
    return r, {"passed": not issues, "issues": issues}
