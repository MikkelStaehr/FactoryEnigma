"""A deterministic mock LLM: the whole loop runs without API calls or cost.

It plays a small scripted plan (rounds 1-3) that is valid against the simulator,
cites a URL it "retrieved", and reports token usage so budgets can be tested.
Tests override single answers with ``overrides``.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from typing import Any

from ubs_agents.llm.types import LLMRequest, LLMResult, ToolCall, Usage, WebResult

MOCK_URL = "https://example.com/mock-cleaner-datasheet"


def _est(value: float, why: str = "Mock estimate") -> dict[str, Any]:
    return {"value": value, "estimate": why}


def _src(value: float) -> dict[str, Any]:
    return {"value": value, "source": MOCK_URL}


CLEANER_SPEC = {
    "id": "SPEC-CLN-MOCK",
    "model": "Mock Cleaner 4",
    "manufacturer": "Mockworks",
    "category": "process",
    "stage": "cleaning_calibration",
    "capacity_t_per_h": _src(4.0),
    "power_kw": _src(45),
    "compressed_air_nm3_per_h": _est(30),
    "extraction_m3_per_h": _est(2000),
    "atex_rating": "zone_22",
    "width_m": _est(3.0),
    "depth_m": _est(6.0),
    "height_m": _est(4.5),
    "price_eur": _est(850_000, "Mock: comparable cleaner lines"),
    "lead_time_months": _est(4),
    "maintenance_eur_per_year": _est(25_000),
    "useful_life_years": _est(15),
    "oee": {"availability": _est(0.9), "performance": _est(0.95), "quality": _est(0.98)},
    "critical": True,
    "industry45": ["machine_data", "energy_per_ton"],
}

# round -> staff id -> proposals
MOCK_PLAN: dict[int, dict[str, list[dict[str, Any]]]] = {
    1: {
        "S-PM": [
            {
                "id": "P1",
                "title": "Hire a data/ML developer for traceability",
                "decisions": [
                    {"action": "hire", "staff_id": "S-DATA-1", "role": "data_ml_developer"}
                ],
                "rationale": "Industry 4.5 needs data work from the start.",
                "figures": [
                    {
                        "name": "white collar rate (DKK/h)",
                        "value": 350,
                        "source_url": "SPEC.md#staff-and-wages",
                    }
                ],
                "est_cost_eur": 280_000,  # wages committed to round 38
            }
        ],
        "S-PE": [
            {
                "id": "P1",
                "title": "Remove legacy cleaning after campaign 1 intake",
                "decisions": [
                    {
                        "action": "schedule_removal",
                        "stage": "cleaning_calibration",
                        "removal_round": 15,
                    }
                ],
                "rationale": "Cleaning is idle after the intake cutoff; free the zone early.",
                "figures": [
                    {"name": "campaign 1 last round", "value": 14, "source_url": "SPEC.md#time"}
                ],
                "est_cost_eur": 0,
            }
        ],
        "S-OT": [
            {
                "id": "P1",
                "title": "Catalog a cleaner with machine data",
                "decisions": [{"action": "add_machine_spec", "spec": CLEANER_SPEC}],
                "rationale": "Datasheet-backed capacity and power; delivers machine data.",
                "figures": [
                    {
                        "name": "cleaner capacity",
                        "value": 4.0,
                        "unit": "t/h",
                        "source_url": MOCK_URL,
                    },
                    {
                        "name": "cleaner price",
                        "value": 850_000,
                        "unit": "EUR",
                        "estimate_rationale": "Mock: comparable lines",
                    },
                ],
                "est_cost_eur": 0,
            }
        ],
    },
    2: {
        "S-PE": [
            {
                "id": "P1",
                "title": "New cleaning line in the production hall",
                "decisions": [
                    {
                        "action": "add_line",
                        "stage": "cleaning_calibration",
                        "line": {"id": "L-CLEAN-1"},
                    },
                    {
                        "action": "order_machine",
                        "machine_id": "M-CLEAN-1",
                        "spec_id": "SPEC-CLN-MOCK",
                        "zone_id": "Z-PROD",
                        "line_id": "L-CLEAN-1",
                        "install_start_round": 16,
                    },
                ],
                "rationale": "Install after legacy cleaning is removed (round 15).",
                "figures": [],
                "est_cost_eur": 850_000,
            }
        ],
        "S-OT": [
            {
                "id": "P1",
                "title": "Transformer for the cleaning line",
                "decisions": [
                    {
                        "action": "order_utility_unit",
                        "unit": {
                            "id": "U-PWR-1",
                            "kind": "power",
                            "description": "Transformer 300 kW",
                            "capacity": _est(300),
                            "price_eur": _est(150_000),
                            "lead_time_months": _est(3),
                            "useful_life_years": _est(25),
                        },
                    }
                ],
                "rationale": "Power ready long before the cleaner.",
                "figures": [],
                "est_cost_eur": 150_000,
            }
        ],
    },
    3: {
        "S-PM": [
            {
                "id": "P1",
                "title": "Earlier intake cutoff for campaign 1",
                "decisions": [
                    {"action": "set_intake_cutoff", "campaign": 1, "days_before_end": 40}
                ],
                "rationale": "Lots must reach pelleting before the window closes.",
                "figures": [],
                "est_cost_eur": 0,
            }
        ]
    },
}

Override = dict[str, Any] | list[dict[str, Any]] | Callable[[LLMRequest], dict[str, Any]]


class MockLLM:
    cache_namespace = "mock"

    def __init__(
        self,
        overrides: dict[tuple[int | None, str | None, str], Override] | None = None,
        output_tokens: int = 400,
        chars_per_token: float = 4.0,
    ) -> None:
        self.overrides = overrides or {}
        self.output_tokens = output_tokens
        self.chars_per_token = chars_per_token
        self.requests: list[LLMRequest] = []
        self._ids = itertools.count(1)

    # ------------------------------------------------------------------ protocol

    def complete(self, request: LLMRequest) -> LLMResult:
        self.requests.append(request)
        payload = self._payload(request)
        call = ToolCall(
            id=f"toolu_mock_{next(self._ids)}", name=request.submit_tool.name, input=payload
        )
        web = (
            [WebResult(MOCK_URL, "Mock cleaner datasheet", "search")]
            if request.web_searches
            else []
        )
        chars = sum(len(s) for s in request.system) + len(repr(request.messages))
        usage = Usage(
            input_tokens=int(chars / self.chars_per_token),
            output_tokens=self.output_tokens,
            web_search_requests=1 if web else 0,
        )
        assistant = [{"type": "tool_use", "id": call.id, "name": call.name, "input": payload}]
        return LLMResult(
            text="",
            tool_calls=[call],
            web_results=web,
            usage=usage,
            stop_reason="tool_use",
            model=request.model,
            conversation=[*request.messages, {"role": "assistant", "content": assistant}],
        )

    # ------------------------------------------------------------------ answers

    def _payload(self, request: LLMRequest) -> dict[str, Any]:
        for key in (
            (request.round, request.agent_id, request.stage),
            (None, request.agent_id, request.stage),
            (request.round, None, request.stage),
            (None, None, request.stage),
        ):
            if key in self.overrides:
                override = self.overrides[key]
                if callable(override):
                    return override(request)
                if isinstance(override, list):
                    return override[min(request.attempt, len(override)) - 1]
                return override
        return getattr(self, f"_default_{request.stage}")(request)

    def _default_spec(self, request: LLMRequest) -> dict[str, Any]:
        return {"text": "COMPRESSED SPEC (mock): see SPEC.md for the full rules."}

    def _default_triage(self, request: LLMRequest) -> dict[str, Any]:
        if request.round <= 2:
            return {"mode": "full", "reason": "Mock: build phase decisions pending."}
        return {"mode": "light", "reason": "Mock: no campaign, nothing pending."}

    def _default_proposals(self, request: LLMRequest) -> dict[str, Any]:
        proposals = MOCK_PLAN.get(request.round, {}).get(request.agent_id, [])
        questions = ["Mock: what do farmers' drills accept as pellet size?"] if proposals else []
        return {"proposals": proposals, "questions": questions, "concerns": []}

    def _default_discussion(self, request: LLMRequest) -> dict[str, Any]:
        refs: list[str] = request.meta.get("proposal_refs", [])
        if request.meta.get("exchange", 1) > 1 or not refs:
            return {"challenges": [], "done": True}
        agent, _ = refs[0].split("/", 1)
        return {
            "challenges": [
                {
                    "to_agent": agent,
                    "proposal_ref": refs[0],
                    "question": "Mock: is the lead time realistic?",
                }
            ],
            "done": False,
        }

    def _default_replies(self, request: LLMRequest) -> dict[str, Any]:
        refs: list[str] = request.meta.get("challenged_refs", [])
        return {
            "replies": [
                {
                    "proposal_ref": ref,
                    "stance": "support",
                    "argument": "Mock: the vendor confirmed 4 months.",
                }
                for ref in refs
            ]
        }

    def _default_risk(self, request: LLMRequest) -> dict[str, Any]:
        refs: list[str] = request.meta.get("challenged_refs", [])
        return {
            "replies": [
                {
                    "proposal_ref": ref,
                    "stance": "object",
                    "argument": "Mock: a slipped delivery would hit campaign 2.",
                }
                for ref in refs
            ]
        }

    def _default_decision(self, request: LLMRequest) -> dict[str, Any]:
        proposals: dict[str, dict[str, Any]] = request.meta.get("proposals", {})
        if request.meta.get("light"):
            proposals = {
                f"{request.agent_id}/{p['id']}": p
                for p in MOCK_PLAN.get(request.round, {}).get(request.agent_id, [])
            }
        decisions = [
            {"decision": d, "proposed_by": [ref], "rationale": p["rationale"]}
            for ref, p in proposals.items()
            for d in p["decisions"]
        ]
        disagreements = []
        if request.meta.get("discussion"):
            disagreements.append(
                {
                    "topic": "Mock: delivery risk",
                    "positions": [{"agent": "S-PE", "position": "4 months is realistic"}],
                    "outcome": "Ordered with installation after the legacy removal.",
                    "winner": "S-PE",
                    "why": "Mock: slack until campaign 2.",
                }
            )
        return {
            "decisions": decisions,
            "rejected": [],
            "disagreements": disagreements,
            "open_questions": ["Mock: confirm the pellet size spectrum."],
            "notebook_notes": [f"Mock: round {request.round} plan point."],
        }

    def _default_review(self, request: LLMRequest) -> dict[str, Any]:
        return {
            "items": [
                {"index": i, "approve": True, "reason": "Mock: within budget."}
                for i in request.meta.get("spending", [])
            ]
        }

    def _default_log(self, request: LLMRequest) -> dict[str, Any]:
        questions = request.meta.get("questions", [])
        disagreements = request.meta.get("disagreements", [])
        return {
            "questions": [f"(mock) {q}" for q in questions],
            "disagreements": [
                {"topic": d["topic"], "text": f"(mock) {d['outcome']}"} for d in disagreements
            ],
            "summary": f"(mock) Runde {request.round} er afsluttet.",
        }

    def _default_notebook(self, request: LLMRequest) -> dict[str, Any]:
        notebook = dict(request.meta.get("notebook", {}))
        decisions = list(notebook.get("decisions", [])) + request.meta.get("new_decisions", [])
        return {
            "plan": request.meta.get("notes", []) or notebook.get("plan", []),
            "open_questions": request.meta.get("questions", []),
            "assumptions": notebook.get("assumptions", []),
            "decisions": decisions,
        }
