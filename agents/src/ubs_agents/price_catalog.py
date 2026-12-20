"""The price catalog (data/research_catalog/prices.yaml): a price basis per equipment
category, built once with ``ubs-agents build-price-catalog`` and shown in every briefing.

Prices of seed processing equipment are rarely public, so the team does not research
them round by round (that research is for technical data only). Instead one call per
category looks for real numbers once: contract values in EU tenders (TED), asking prices
on used-machine markets, and investments in seed plants published in annual reports and
press releases. Each category gives one or more priced items with a value, an interval,
a confidence, the basis (how the sources lead to the value) and the sources.

The team prices its decisions as estimates from the catalog. A price UBS has answered
(see data/questions_for_ubs.md) comes first.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ubs_agents.budget import BudgetExceeded
from ubs_agents.calls import AgentCaller
from ubs_agents.config import AgentConfig
from ubs_agents.llm.pricing import worst_case_usd
from ubs_agents.llm.types import LLMRequest, ToolSpec
from ubs_agents.research_catalog import PRICES_FILE
from ubs_agents.schemas import tool_schema
from ubs_agents.ubs_questions import Question, QuestionsFile
from ubs_sim.figure import Confidence

STAGE = "price_catalog"
TOOL_NAME = "submit_price_category"


@dataclass(frozen=True)
class Category:
    id: str
    name: str
    scope: str  # what is priced, and at what size
    units: str  # what to price it in


CATEGORIES: tuple[Category, ...] = (
    Category(
        "cleaning_calibration",
        "Cleaning and calibration",
        "a cleaning and calibration line for sugar beet seed of about 1-2 t/h raw seed: "
        "pre-cleaner, fine cleaner (air-screen), gravity separator, size grading, "
        "elevators, conveyors and aspiration",
        "EUR per line; also per machine where sources give it",
    ),
    Category(
        "grinding",
        "Grinding",
        "machines that grind (polish, decorticate) sugar beet seed before pelleting, about 1-2 t/h",
        "EUR per machine or per line",
    ),
    Category(
        "steeping",
        "Steeping",
        "a steeping (priming, hydration) installation for sugar beet seed: soaking or "
        "hydration drums or vessels and the dryer after them, about 1-2 t/h",
        "EUR per line",
    ),
    Category(
        "pelleting",
        "Pelleting incl. drying",
        "an industrial pelleting line for sugar beet seed: pelleting pans or drums, "
        "dosing of powder and liquid, and the dryer (fluid bed or drum), about 1-1.5 t/h "
        "raw seed",
        "EUR per line",
    ),
    Category(
        "coating",
        "Coating",
        "batch film coaters or seed treaters for pelleted seed, with dosing, about "
        "1.5-3 t/h of pellets",
        "EUR per machine",
    ),
    Category(
        "packing",
        "Packing",
        "packing of pelleted seed in units of about 4 kg: weigher, bagger or pouch "
        "filler, checkweigher and closing",
        "EUR per line",
    ),
    Category(
        "palletizing",
        "Palletizing",
        "a robot or layer palletizer with stretch wrapping for bags or boxes, about "
        "10-30 units per minute",
        "EUR per line",
    ),
    Category(
        "storage",
        "Silos and buffers",
        "storage bins, silos and buffer bins for seed and pellets, from 20 t to about "
        "1,500 t in total, with their conveying",
        "EUR per t of capacity; also per bin",
    ),
    Category(
        "utilities",
        "Utilities",
        "the plant's utilities: MV/LV transformer station (1-3 MVA), hot water or steam "
        "boiler (0.5-3 MW), compressed air (screw compressors with dryer, 50-500 Nm3/h), "
        "dust extraction (filters and fans, 5,000-50,000 m3/h)",
        "one item per utility: EUR per unit, and per kVA, kW, Nm3/h or m3/h",
    ),
    Category(
        "lab",
        "Seed laboratory",
        "a seed quality laboratory with an analysis room. Cover explicitly: X-ray or CT "
        "imaging of seed (internal quality, e.g. empty or damaged seed) and multispectral "
        "seed imaging (Videometer-like); also germination cabinets, seed counters, "
        "moisture meters and sample dividers",
        "EUR per instrument (one item for X-ray/CT, one for multispectral imaging); EUR for "
        "a complete laboratory including both",
    ),
    Category(
        "building",
        "Hall per m2",
        "a new industrial hall in Denmark or northern Europe, 10-12 m clear height, "
        "insulated, for production or warehouse, with foundations and installations",
        "EUR per m2",
    ),
)
CATEGORY_IDS = tuple(c.id for c in CATEGORIES)

# ---------------------------------------------------------------------- the format


class PriceSource(BaseModel):
    model_config = ConfigDict(extra="ignore")

    url: str = Field(description="A URL you retrieved with web_search or web_fetch in this call")
    gives: str = Field(
        description="What it gives: the number, what it buys, the year and the currency, "
        "e.g. 'contract award: seed cleaning line, PLN 6.2 million (EUR 1.4 million), 2022'"
    )


class PriceItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    item: str = Field(description="What is priced, with its size, e.g. 'pelleting line, 1.2 t/h'")
    unit: str = Field(description="e.g. 'EUR per line', 'EUR per m2', 'EUR per t of capacity'")
    value: float = Field(gt=0, description="The most likely price, in EUR of 2026")
    interval: list[float] = Field(description="[low, high] that contains the real price")
    confidence: Confidence
    basis: str = Field(
        description="How the sources lead to the value: currency, year and inflation, new or "
        "used, scaling by capacity, what is included"
    )
    sources: list[PriceSource] = []

    @model_validator(mode="after")
    def _interval(self) -> PriceItem:
        if len(self.interval) != 2:
            raise ValueError(f"{self.item}: interval must be [low, high]")
        low, high = self.interval
        if not 0 < low <= self.value <= high:
            raise ValueError(
                f"{self.item}: interval [{low:g}, {high:g}] must be above 0 and contain "
                f"the value {self.value:g}"
            )
        return self


class PriceCategorySubmission(BaseModel):
    model_config = ConfigDict(extra="ignore")

    items: list[PriceItem] = Field(min_length=1)
    searched: str = Field(
        default="", description="What you searched for and did not find; where the gaps are"
    )


class PriceCategory(PriceCategorySubmission):
    id: str
    name: str
    researched: date
    model: str


class WholePlantBenchmark(BaseModel):
    """What a whole seed plant (or a large part of one) cost, to compare the team's total
    budget with. Kept by hand in prices.yaml; a build of the categories leaves it as it is."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    value: float = Field(gt=0)
    unit: str
    period: str
    covers: str  # what the amount bought
    note: str = ""  # how far it compares with this plant
    sources: list[PriceSource] = Field(min_length=1)


def catalog_file(directory: Path) -> Path:
    """The price catalog in a research catalog directory."""
    return directory / PRICES_FILE


@dataclass
class PriceCatalog:
    path: Path  # the prices.yaml file
    categories: dict[str, PriceCategory] = field(default_factory=dict)
    benchmarks: list[WholePlantBenchmark] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> PriceCatalog:
        catalog = cls(path)
        if path.exists():
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            for raw in data.get("categories", []):
                category = PriceCategory.model_validate(raw)
                catalog.categories[category.id] = category
            catalog.benchmarks = [
                WholePlantBenchmark.model_validate(raw)
                for raw in data.get("whole_plant_benchmarks", [])
            ]
        return catalog

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        order = {cid: i for i, cid in enumerate(CATEGORY_IDS)}
        ordered = sorted(self.categories.values(), key=lambda c: order.get(c.id, len(order)))
        data: dict[str, object] = {}
        if self.benchmarks:
            data["whole_plant_benchmarks"] = [b.model_dump(mode="json") for b in self.benchmarks]
        data["categories"] = [c.model_dump(mode="json") for c in ordered]
        header = (
            "# Price catalog: a price basis per equipment category, built with\n"
            "# `ubs-agents build-price-catalog` (SPEC.md#price-catalog). Shared by all runs.\n"
        )
        body = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)
        self.path.write_text(header + body, encoding="utf-8")


# ---------------------------------------------------------------------- the briefing

# Answered UBS questions about prices or costs replace the catalog.
_PRICE_WORDS = re.compile(r"pris|price|tilbud|quote|kost|cost|eur\b", re.IGNORECASE)


def ubs_price_answers(questions: QuestionsFile | None) -> list[Question]:
    if questions is None:
        return []
    return [q for q in questions.all if q.answered and _PRICE_WORDS.search(q.text)]


BRIEFING_BASIS_CHARS = 200  # the basis is cut to this in the briefing; prices.yaml has it all


def _number(value: float) -> str:
    return f"{value:,.0f}" if value >= 100 else f"{value:,.2f}"


def _short(text: str, limit: int) -> str:
    """The text cut at a word boundary near ``limit`` characters, marked with an ellipsis."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:.")
    return f"{cut} …"


def briefing_text(catalog: PriceCatalog, questions: QuestionsFile | None = None) -> str:
    lines = [
        "## Price catalog (data/research_catalog/prices.yaml, shared across runs)",
        "The price basis per equipment category, researched once from contract values in "
        "EU tenders, used-machine prices and published investments. Do not research "
        "prices. Price a decision as an estimate from its category: scale it to the item, "
        "keep the catalog's interval and confidence (lower the confidence when you scale "
        "far), and name the category in the rationale. A price UBS has answered comes "
        "first. Each basis is cut short here; the full text is in prices.yaml.",
    ]
    answers = ubs_price_answers(questions)
    if answers:
        lines.append("### Prices from UBS (they replace the catalog)")
        lines += [f"- {q.id}: {q.text} -> {q.answer}" for q in answers]
    if catalog.benchmarks:
        lines.append("### Whole-plant benchmarks: compare the team's total budget with them")
        for b in catalog.benchmarks:
            note = f" Note: {b.note}" if b.note else ""
            lines.append(
                f"- {b.name}: {_number(b.value)} {b.unit} ({b.period}). Covers: {b.covers}"
                f"{note} Source: {b.sources[0].url}"
            )
    if not catalog.categories:
        lines.append("- (empty: no price catalog built yet; estimate prices with a basis)")
        return "\n".join(lines)
    by_id = {c.id: c for c in catalog.categories.values()}
    for cid in [*CATEGORY_IDS, *sorted(set(by_id) - set(CATEGORY_IDS))]:
        category = by_id.get(cid)
        if category is None:
            continue
        lines.append(f"### {category.name} ({category.id})")
        for item in category.items:
            low, high = item.interval
            sources = ", ".join(s.url for s in item.sources[:3]) or "none (an estimate)"
            lines.append(
                f"- {item.item}: {_number(item.value)} {item.unit} "
                f"[{_number(low)}-{_number(high)}], {item.confidence} confidence. "
                f"Basis: {_short(item.basis, BRIEFING_BASIS_CHARS)} Sources: {sources}"
            )
    return "\n".join(lines)


# ---------------------------------------------------------------------- building it

SYSTEM = (
    "You research the price basis of equipment for a greenfield sugar beet seed processing "
    "plant in Denmark (2026). You find real public numbers and turn them into a price per "
    "unit with an honest interval. You never invent a number, a source or a URL."
)

TASK = """# Price basis: {name}
What to price: {scope}.
Price it in: {units}.

The plant: sugar beet seed, 6,600 t raw seed per campaign (August to March), at most 2
lines per process step, so about 1-1.65 t/h of raw seed per line; pelleted seed weighs
about 3 times the raw seed. Denmark; prices in EUR of 2026.

Prices of this equipment are rarely public. Look for real numbers in:
- EU public tenders (TED, ted.europa.eu) and national tender sites: contract award
  notices with contract values for seed processing, cleaning, drying or pelleting
  lines, silos, utilities or halls;
- used-machine markets (e.g. Machineseeker, Exapro, Surplex, Agriaffaires, dealers'
  used Petkus, Cimbria or SATEC listings) with asking prices; a new machine costs
  more: say by how much you assume;
- annual reports and press releases on investments in seed plants (e.g. KWS, Strube,
  SESVanderHave, MariboHilleshög, DLF, Lantmännen, Germains): a total for a plant or
  a line, and what it included;
- price lists or published prices from manufacturers and dealers.
Search in other languages too (German, Danish, Dutch, Polish, French), and fetch the
pages that give the numbers. You may use up to {searches} web searches and {fetches} web
fetches.

The category is done only when you have searched EU tenders (TED) and fetched and read at
least one source, or when you have documented that nothing relevant exists. Search
results and snippets are leads, not sources you have read. Work towards that, not
towards a number of searches; while it is not done, keep searching and fetching until
your searches and fetches are used up.

Report 1-{max_items} items in `items`. Each item:
- `item` and `unit`: what it prices, at what size, and in which unit;
- `value`: the most likely price in EUR of 2026, and `interval` [low, high] that
  contains the real price;
- `confidence`: high only with several close sources for the same scope; low when you
  scale from a different scope or from used prices;
- `basis`: how you got from the sources to the value (currency, year and inflation, new
  or used, scaling by capacity, what is included);
- `sources`: each a URL you retrieved in this call, with what it gives.
When no source gives a usable number, still give your best estimate with confidence
low, say why in `basis`, and list no sources. Say in `searched` what you searched for in
TED and elsewhere, which pages you fetched, and what you did not find.
Call {tool} once."""


def task_text(category: Category, config: AgentConfig) -> str:
    pc = config.price_catalog
    return TASK.format(
        name=category.name,
        scope=category.scope,
        units=category.units,
        searches=pc.web_searches,
        fetches=pc.web_fetches,
        max_items=pc.max_items,
        tool=TOOL_NAME,
    )


def _check(sub: PriceCategorySubmission, caller: AgentCaller, max_items: int) -> list[str]:
    problems = []
    if len(sub.items) > max_items:
        problems.append(f"give at most {max_items} items, not {len(sub.items)}")
    for item in sub.items:
        unknown = [s.url for s in item.sources if not caller.registry.known(s.url)]
        if unknown:
            problems.append(
                f"{item.item}: {unknown} were not retrieved with web_search or web_fetch in "
                "this call; cite only URLs you retrieved"
            )
        if not item.sources and item.confidence != "low":
            problems.append(f"{item.item}: an item without sources has confidence low")
    return problems


def _clean(sub: PriceCategorySubmission, caller: AgentCaller, max_items: int) -> list[str]:
    """After the retry: keep what holds. Unknown sources are removed; an item left
    without sources becomes low confidence. Returns notes."""
    notes = []
    sub.items = sub.items[:max_items]
    for item in sub.items:
        unknown = [s.url for s in item.sources if not caller.registry.known(s.url)]
        if unknown:
            item.sources = [s for s in item.sources if caller.registry.known(s.url)]
            notes.append(f"{item.item}: source(s) removed, not retrieved: {', '.join(unknown)}")
        if not item.sources and item.confidence != "low":
            item.confidence = "low"
            notes.append(f"{item.item}: no sources left, so confidence low")
    return notes


@dataclass
class CategoryOutcome:
    id: str
    cost_usd: float
    items: int = 0
    sources: int = 0
    problem: str = ""
    notes: list[str] = field(default_factory=list)


def build_category(
    caller: AgentCaller, category: Category, researched: date
) -> tuple[PriceCategory | None, CategoryOutcome]:
    """Research one category. Raises ``BudgetExceeded`` when the call might not fit."""
    pc = caller.config.price_catalog
    spent = len(caller.records)
    sub, errors = caller.call(
        agent=None,
        stage=STAGE,
        task=task_text(category, caller.config),
        submission=PriceCategorySubmission,
        tool_name=TOOL_NAME,
        tool_description="Submit the price basis of the category.",
        effort=pc.effort,
        web=True,
        system=(SYSTEM,),
        include_briefing=False,
        max_tokens=pc.max_tokens,
        model=pc.model,
        web_searches=pc.web_searches,
        web_fetches=pc.web_fetches,
        validate=lambda s: _check(s, caller, pc.max_items),
        meta={"category": category.id},
    )
    cost = sum(r.cost_usd for r in caller.records[spent:])
    outcome = CategoryOutcome(category.id, cost)
    cut = any("cut off at the output limit" in e for e in errors)
    if sub is None or cut:
        outcome.problem = "; ".join(errors)[:300] or "no answer"
        return None, outcome
    outcome.notes = _clean(sub, caller, pc.max_items)
    entry = PriceCategory(
        **sub.model_dump(),
        id=category.id,
        name=category.name,
        researched=researched,
        model=pc.model,
    )
    outcome.items = len(entry.items)
    outcome.sources = sum(len(i.sources) for i in entry.items)
    return entry, outcome


def build(
    caller: AgentCaller,
    catalog: PriceCatalog,
    categories: list[Category],
    researched: date,
    records_path: Path | None = None,
) -> list[CategoryOutcome]:
    """Research the categories one by one and save the catalog after each, so a stop
    (budget, account) keeps what was done. Stops at the first ``BudgetExceeded``."""
    outcomes = []
    try:
        for category in categories:
            entry, outcome = build_category(caller, category, researched)
            outcomes.append(outcome)
            if entry is not None:
                catalog.categories[category.id] = entry
                catalog.save()
    except BudgetExceeded as exc:
        outcomes.append(CategoryOutcome("(stopped)", 0.0, problem=str(exc)))
    finally:
        if records_path is not None:
            records_path.parent.mkdir(parents=True, exist_ok=True)
            with records_path.open("w", encoding="utf-8") as f:
                for record in caller.records:
                    f.write(record.model_dump_json() + "\n")
    return outcomes


# ---------------------------------------------------------------------- what it costs


def request_for(category: Category, config: AgentConfig) -> LLMRequest:
    """The first request of a category's call, as ``build_category`` sends it."""
    pc = config.price_catalog
    web_ok = pc.model in config.web_tools.models
    return LLMRequest(
        round=0,
        agent_id="summarizer",
        role="summarizer",
        stage=STAGE,
        model=pc.model,
        max_tokens=pc.max_tokens,
        system=(SYSTEM,),
        messages=(
            {"role": "user", "content": [{"type": "text", "text": task_text(category, config)}]},
        ),
        submit_tool=ToolSpec(
            TOOL_NAME,
            "Submit the price basis of the category.",
            tool_schema(PriceCategorySubmission),
        ),
        effort=pc.effort,
        web_searches=pc.web_searches if web_ok else 0,
        web_fetches=pc.web_fetches if web_ok else 0,
    )


@dataclass
class CostEstimate:
    id: str
    worst_case_usd: float  # what the budget guard reserves before the call


def estimate(categories: list[Category], config: AgentConfig) -> list[CostEstimate]:
    return [CostEstimate(c.id, worst_case_usd(request_for(c, config), config)) for c in categories]
