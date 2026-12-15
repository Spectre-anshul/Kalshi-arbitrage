"""The ONLY shape the copilot is allowed to answer in.

The LLM fills this in by calling the `submit_report` tool. Pydantic validates
it, then validate.py checks every number against what the tools actually
returned. Free text is allowed only in explanation fields.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

Status = Literal["arbitrage_candidate", "statistical_candidate", "no_opportunity", "insufficient_data"]


class Evidence(BaseModel):
    doc_id: int = Field(description="doc_id from search_documents. Never invent one.")
    quote: str = Field(description="A short exact quote from that chunk.")
    why_relevant: str


class ResearchReport(BaseModel):
    ticker: str
    event_ticker: Optional[str]
    analysis_status: Status
    market_probability: Optional[float] = Field(description="Market mid from get_market. Copy it, don't compute it.")
    model_probability: Optional[float] = Field(description="From get_model_probability, or null.")
    estimated_edge: Optional[float] = Field(description="Executable edge from get_model_probability, or null.")
    arbitrage_net_edge: Optional[float] = Field(description="Best net_edge (dollars) from check_event_arbitrage, or null.")
    contract_summary: str = Field(description="How this market settles, from the cited rules.")
    supporting_evidence: list[Evidence]
    key_risks: list[str]
    assumptions: list[str]
    missing_information: list[str]
    recommendation: Literal["monitor", "investigate_further", "reject"]
    explanation: str


def submit_report_tool() -> dict:
    """Hand-written strict JSON schema (strict mode needs every field required
    and additionalProperties: false, which Pydantic's default schema doesn't give)."""
    num = {"type": ["number", "null"]}
    s = {"type": "string"}
    arr = {"type": "array", "items": s}
    return {
        "type": "function",
        "name": "submit_report",
        "description": "Submit the final research report. Call exactly once, at the end.",
        "strict": True,
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "required": ["ticker", "event_ticker", "analysis_status", "market_probability", "model_probability",
                         "estimated_edge", "arbitrage_net_edge", "contract_summary", "supporting_evidence",
                         "key_risks", "assumptions", "missing_information", "recommendation", "explanation"],
            "properties": {
                "ticker": s,
                "event_ticker": {"type": ["string", "null"]},
                "analysis_status": {"type": "string", "enum": list(Status.__args__)},
                "market_probability": num, "model_probability": num, "estimated_edge": num,
                "arbitrage_net_edge": num,
                "contract_summary": s,
                "supporting_evidence": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False, "required": ["doc_id", "quote", "why_relevant"],
                    "properties": {"doc_id": {"type": "integer"}, "quote": s, "why_relevant": s}}},
                "key_risks": arr, "assumptions": arr, "missing_information": arr,
                "recommendation": {"type": "string", "enum": ["monitor", "investigate_further", "reject"]},
                "explanation": s,
            },
        },
    }
