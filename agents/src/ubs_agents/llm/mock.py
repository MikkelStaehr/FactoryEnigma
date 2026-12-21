"""A deterministic mock LLM: the whole loop runs without API calls or cost.

It plays a small scripted plan (rounds 1-3) that is valid against the simulator,
cites a URL it "retrieved", and reports token usage so budgets can be tested.
Tests override single answers with ``overrides``.
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Callable
from typing import Any

from ubs_agents.llm.types import (
    FetchedDocument,
    LLMRequest,
    LLMResult,
    ToolCall,
    Usage,
    WebResult,
)

MOCK_URL = "https://example.com/mock-cleaner-datasheet"
MOCK_PAGE = FetchedDocument(
    MOCK_URL,
    "Mock cleaner datasheet",
    "text/plain",
    "Mock cleaner MC-4: capacity 4 t/h (wheat), 15 kW, 3 x 2 x 2.5 m, aspiration 4,500 m3/h.",
)


def _est(
    value: float, why: str = "Mock estimate", interval: list[float] | None = None
) -> dict[str, Any]:
    figure: dict[str, Any] = {"value": value, "estimate": why, "confidence": "medium"}
    if interval is not None:
        figure["interval"] = interval
    return figure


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
    "price_eur": _est(850_000, "Mock: comparable cleaner lines", [700_000, 1_000_000]),
    "lead_time_months": _est(4, interval=[3, 6]),
    "maintenance_eur_per_year": _est(25_000, interval=[15_000, 35_000]),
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
                        "interval": [700_000, 1_000_000],
                        "confidence": "medium",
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
                            "price_eur": _est(150_000, interval=[120_000, 200_000]),
                            "lead_time_months": _est(3, interval=[2, 5]),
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
        no_search: set[str] | None = None,  # agents that never use web search
    ) -> None:
        self.overrides = overrides or {}
        self.no_search = no_search or set()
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
        searching = bool(request.web_searches) and request.agent_id not in self.no_search
        web = (  # found by a search, then read with web_fetch
            [
                WebResult(MOCK_URL, "Mock cleaner datasheet", "search"),
                WebResult(MOCK_URL, "Mock cleaner datasheet", "fetch"),
            ]
            if searching
            else []
        )
        queries = (
            [f"mock search {t['id']}" for t in request.meta.get("tasks", [])] or ["mock search"]
            if searching
            else []
        )
        chars = sum(len(s) for s in request.system) + len(repr(request.messages))
        usage = Usage(
            input_tokens=int(chars / self.chars_per_token),
            output_tokens=self.output_tokens,
            web_search_requests=len(queries),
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
            queries=queries,
            documents=[MOCK_PAGE] if searching else [],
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

    def _default_research_plan(self, request: LLMRequest) -> dict[str, Any]:
        agents = request.meta.get("agents", [])
        wanted = [
            ("S-PE", "Capacity, price and lead time of seed cleaning/calibration lines"),
            ("S-OT", "Lead time and price of a 300 kW transformer"),
        ]
        return {
            "tasks": [
                {
                    "id": f"R{i}",
                    "agent": agent,
                    "what": what,
                    "why": "Mock: needed before ordering.",
                    "equipment": True,
                }
                for i, (agent, what) in enumerate(wanted, start=1)
                if agent in agents
            ]
        }

    def _default_proposals(self, request: LLMRequest) -> dict[str, Any]:
        proposals = MOCK_PLAN.get(request.round, {}).get(request.agent_id, [])
        questions = ["Mock: what do farmers' drills accept as pellet size?"] if proposals else []
        research = [
            {
                "task_id": task["id"],
                "status": "found",
                "findings": "Mock: 4 t/h, 15 kW, 3 x 2 x 2.5 m, EUR 850,000, 4 months.",
                "queries": [f"mock search {task['id']}"],
                "sources": [MOCK_URL],
                "datasheets": [MOCK_URL],
            }
            for task in request.meta.get("tasks", [])
        ]
        return {
            "research": research,
            "proposals": proposals,
            "questions": questions,
            "concerns": [],
        }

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
            {
                "decision": d,
                "proposed_by": [ref],
                "rationale": p["rationale"],
                "alternatives": [
                    {"option": "Wait a month", "why_not": "Mock: the lead time leaves no slack."}
                ],
                "key_assumption": {
                    "assumption": "Mock: delivery in 4 months",
                    "would_change_if": "Mock: a lead time over 6 months",
                },
            }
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
        review = (
            {
                "expected": "Mock: last round's orders placed on time.",
                "happened": "Mock: the report shows no delay.",
                "assumptions": "Mock: delivery in 4 months still holds.",
                "adjust": "Mock: nothing to adjust.",
            }
            if request.round > 1
            else None
        )
        return {
            "last_round_review": review,
            "decisions": decisions,
            "rejected": [],
            "disagreements": disagreements,
            "open_questions": ["Mock: confirm the pellet size spectrum."],
            "ubs_questions": [
                {
                    "question": "Mock: which pellet size do the farmers' drills accept?",
                    "estimate": "Mock: 3.5-4.5 mm, as for common drills.",
                }
            ],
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
        material = request.meta.get("material", {})
        questions = material.get("questions", [])
        cap = request.meta.get("max_questions", 8)

        def translated(key: str) -> list[dict[str, Any]]:
            return [
                {"index": i["index"], "text": f"(da) {i['text']}"} for i in material.get(key, [])
            ]

        return {
            "questions": [f"(da) {q}" for q in questions][:cap],
            "ubs_questions": [
                {
                    "index": q["index"],
                    "question": f"(da) {q['question']}",
                    "estimate": f"(da) {q['estimate']}",
                    "affects": [],
                }
                for q in material.get("ubs_questions", [])
            ],
            "disagreements": [
                {
                    "index": d["index"],
                    "topic": f"(da) {d['topic']}",
                    "positions": [
                        {"agent": p["agent"], "text": f"(da) {p['position']}"}
                        for p in d["positions"]
                    ],
                    "outcome": f"(da) {d['outcome']}",
                    "winner": d.get("winner"),
                    "why": f"(da) {d['why']}",
                }
                for d in material.get("disagreements", [])
            ],
            "controller_reasons": [
                {"index": d["index"], "text": f"(da) {d['controller']}"}
                for d in material.get("decisions", [])
                if d.get("controller")
            ],
            "decision_choices": [
                {
                    "index": d["index"],
                    "alternatives": [
                        {"option": f"(da) {a['option']}", "why_not": f"(da) {a['why_not']}"}
                        for a in d.get("alternatives", [])
                    ],
                    "key_assumption": (
                        {k: f"(da) {v}" for k, v in d["key_assumption"].items()}
                        if d.get("key_assumption")
                        else None
                    ),
                }
                for d in material.get("decisions", [])
                if d.get("alternatives") or d.get("key_assumption")
            ],
            "last_round_review": (
                {k: f"(da) {v}" for k, v in material["last_round_review"].items()}
                if material.get("last_round_review")
                else None
            ),
            "retro": (
                {k: [f"(da) {x}" for x in v] for k, v in material["retro"].items()}
                if material.get("retro")
                else None
            ),
            "summary": f"(da) Runde {request.round} er afsluttet.",
            "decision_rationales": translated("decisions"),
            "rejection_reasons": translated("rejections"),
            "estimate_rationales": translated("estimates"),
            "steering": [
                {
                    "index": s["index"],
                    "project_manager": f"(da) {s['project_manager']}",
                    "controller": f"(da) {s['controller']}",
                }
                for s in material.get("steering", [])
            ],
            "research": [
                {
                    "task_id": r["task_id"],
                    "what": f"(da) {r['what']}",
                    "why": f"(da) {r['why']}",
                    "result": f"(da) {r['findings'] or r['nothing_found_reason'] or '-'}",
                }
                for r in material.get("research", [])
            ],
        }

    def _default_retro(self, request: LLMRequest) -> dict[str, Any]:
        campaign = request.meta.get("campaign", 1)
        return {
            "went_well": [f"Mock: campaign {campaign} pelleted on time."],
            "do_differently": ["Mock: order utilities a month earlier."],
            "learned": ["Mock: legacy pelleting runs at about 1 raw t/h."],
        }

    def _default_answers(self, request: LLMRequest) -> dict[str, Any]:
        """The first number in an answer sets the first value the question affects."""
        items = []
        for q in request.meta.get("questions", []):
            number = re.search(r"\d+(?:[.,]\d+)?", q["answer"])
            if q["paths"] and number:
                value = float(number.group().replace(",", "."))
                changes = [{"path": q["paths"][0], "value": value, "quote": number.group()}]
                items.append({"question_id": q["id"], "changes": changes})
            else:
                items.append({"question_id": q["id"], "note": "Mock: no number for the model."})
        return {"items": items}

    def _default_catalog(self, request: LLMRequest) -> dict[str, Any]:
        return {
            "supplier": "Mock Machines",
            "products": [
                {
                    "model": "MC-4",
                    "kind": "fine cleaner",
                    "stages": ["cleaning_calibration"],
                    "figures": [
                        {"name": "capacity", "value": 4, "unit": "t/h", "note": "wheat"},
                        {"name": "power", "value": 15, "unit": "kW"},
                        {"name": "length", "value": 3, "unit": "m"},
                    ],
                }
            ],
            "notes": "Mock datasheet; no price.",
        }

    def _default_price_catalog(self, request: LLMRequest) -> dict[str, Any]:
        category = request.meta.get("category", "equipment")
        return {
            "items": [
                {
                    "item": f"Mock {category}, one line",
                    "unit": "EUR per line",
                    "value": 1_000_000,
                    "interval": [700_000, 1_500_000],
                    "confidence": "low",
                    "basis": "Mock: one used line, plus 40 % for new.",
                    "sources": [{"url": MOCK_URL, "gives": "Mock: used line, EUR 700,000"}],
                }
            ],
            "searched": "Mock: no contract award found.",
        }

    def _default_notebook(self, request: LLMRequest) -> dict[str, Any]:
        notebook = dict(request.meta.get("notebook", {}))
        decisions = list(notebook.get("decisions", [])) + request.meta.get("new_decisions", [])
        room = request.meta.get("compress_lessons")
        older = request.meta.get("lessons", [])
        return {
            "plan": request.meta.get("notes", []) or notebook.get("plan", []),
            "open_questions": request.meta.get("questions", []),
            "assumptions": notebook.get("assumptions", []),
            "decisions": decisions,
            # Asked to compress the older lessons: merge them pairwise.
            "lessons": (
                ["; ".join(older[i : i + 2]) for i in range(0, len(older), 2)][:room]
                if room
                else []
            ),
        }
