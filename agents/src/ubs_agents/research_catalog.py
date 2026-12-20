"""The shared research catalog (data/research_catalog/): technical extracts of every
datasheet and product page the team fetched, shared across rounds and runs.

One YAML file per fetched page: the supplier, the products on the page with their
figures (numbers with units, copied from the page), notes, the URL and the date it was
fetched. The summarizer model writes the extract right after the call that fetched the
page, from the full page (a PDF as a document). The briefing shows the entries for
steps that still need equipment. Their URLs are valid sources without a new fetch: an
agent fetches a catalog page again only if something specific is missing in its extract,
and says what.
"""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ubs_agents.budget import BudgetExceeded
from ubs_agents.calls import AgentCaller
from ubs_agents.llm.types import FetchedDocument
from ubs_agents.schemas import CatalogStage
from ubs_agents.sources import normalize
from ubs_sim import FactoryState
from ubs_sim.enums import LINE_STAGES

PROCESS_STEPS = tuple(s.value for s in sorted(LINE_STAGES, key=lambda s: s.order))
OTHER_AREAS = ("utilities", "lab", "sampling", "storage", "building", "automation", "other")

README = "README.md"
PRICES_FILE = "prices.yaml"  # the price catalog (price_catalog.py), not a page entry
MAX_PDF_CHARS = 30_000_000  # base64; larger documents are not sent to the model
MAX_TEXT_CHARS = 200_000

# ---------------------------------------------------------------------- the format


class CatalogFigure(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(description="What the number is, e.g. 'capacity, fine cleaning (wheat)'")
    value: float
    unit: str = Field(description="e.g. t/h, kW, m, m3/h, kg, EUR, months, pellets/batch")
    note: str = Field(default="", description="Conditions, e.g. 'grain basis', 'per batch'")

    @field_validator("value")
    @classmethod
    def _finite(cls, v: float) -> float:
        if not math.isfinite(v):
            raise ValueError("value must be a finite number")
        return v


class CatalogProduct(BaseModel):
    model_config = ConfigDict(extra="ignore")

    model: str = Field(description="Model name as the page gives it, e.g. 'Delta 112'")
    kind: str = Field(description="Machine or unit type, e.g. fine cleaner, pelleting drum")
    stages: list[CatalogStage] = Field(default=[], description="Process steps or areas it serves")
    figures: list[CatalogFigure] = []


class CatalogExtract(BaseModel):
    """What the summarizer model extracts from one fetched page."""

    model_config = ConfigDict(extra="ignore")

    supplier: str = Field(description="The manufacturer or seller")
    products: list[CatalogProduct] = []
    notes: str = Field(
        default="",
        description="Other facts that matter (lab/pilot/industrial scale, ATEX, what the "
        "page does not give, regional availability); for a page without technical data, "
        "what it is",
    )


class CatalogEntry(CatalogExtract):
    id: str
    url: str
    title: str | None = None
    fetched: date
    run_id: str
    round: int
    agent_id: str
    pdf: bool = False

    @property
    def figure_count(self) -> int:
        return sum(len(p.figures) for p in self.products)


def _slug(text: str, limit: int = 28) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:limit].rstrip("-") or "page"


def entry_id(url: str, supplier: str, first_model: str | None) -> str:
    digest = hashlib.sha1(normalize(url).encode()).hexdigest()[:8]
    return f"{_slug(supplier, 20)}-{_slug(first_model or 'page')}-{digest}"


# ---------------------------------------------------------------------- the files


@dataclass
class ResearchCatalog:
    path: Path
    entries: dict[str, CatalogEntry] = field(default_factory=dict)  # by normalized URL

    @classmethod
    def load(cls, path: Path) -> ResearchCatalog:
        catalog = cls(path)
        if path.exists():
            for file in sorted(path.glob("*.yaml")):
                if file.name == PRICES_FILE:
                    continue
                data = yaml.safe_load(file.read_text(encoding="utf-8"))
                entry = CatalogEntry.model_validate(data)
                catalog.entries[normalize(entry.url)] = entry
        return catalog

    def get(self, url: str) -> CatalogEntry | None:
        return self.entries.get(normalize(url))

    def pages_with_figures(self, stage: str) -> int:
        """Catalog pages with figures for a step or area."""
        return sum(
            1
            for e in self.entries.values()
            if e.figure_count and any(stage in p.stages for p in e.products)
        )

    def __contains__(self, url: str) -> bool:
        return normalize(url) in self.entries

    def save(self, entry: CatalogEntry) -> None:
        self.path.mkdir(parents=True, exist_ok=True)
        old = self.entries.get(normalize(entry.url))
        if old is not None and old.id != entry.id:
            (self.path / f"{old.id}.yaml").unlink(missing_ok=True)
        data = entry.model_dump(mode="json")
        text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)
        (self.path / f"{entry.id}.yaml").write_text(text, encoding="utf-8")
        self.entries[normalize(entry.url)] = entry

    # ------------------------------------------------------------------ relevance

    def relevant(self, state: FactoryState) -> tuple[list[CatalogEntry], list[CatalogEntry]]:
        """Entries with figures for steps that still need equipment (a step is settled
        once a line of it has machines), and pages read that had no technical data."""
        settled = settled_steps(state)
        with_data, without = [], []
        for entry in self.entries.values():
            if not entry.figure_count:
                without.append(entry)
                continue
            stages = {s for p in entry.products for s in p.stages}
            if not stages or stages - settled:
                with_data.append(entry)

        def order(entry: CatalogEntry) -> tuple[int, str]:
            stages = [s for p in entry.products for s in p.stages]
            known = [PROCESS_STEPS.index(s) for s in stages if s in PROCESS_STEPS]
            rank = min(known) if known else len(PROCESS_STEPS)
            return rank, entry.supplier.lower()

        with_data.sort(key=order)
        without.sort(key=lambda e: e.fetched, reverse=True)
        return with_data, without


def settled_steps(state: FactoryState) -> set[str]:
    on_lines = {m.line_id for m in state.machines if m.line_id is not None}
    return {
        step.stage.value
        for step in state.process_steps
        if any(line.id in on_lines for line in step.lines)
    }


def _figure(f: CatalogFigure) -> str:
    value = f"{f.value:g}"
    note = f" ({f.note})" if f.note else ""
    return f"{f.name} {value} {f.unit}{note}"


def briefing_text(
    catalog: ResearchCatalog, state: FactoryState, max_entries: int, max_figures: int
) -> str:
    with_data, without = catalog.relevant(state)
    lines = [
        "## Research catalog (data/research_catalog, shared across rounds and runs)",
        "Technical extracts of pages the team fetched earlier. Their URLs are valid sources: "
        "cite them without fetching again. Fetch a catalog page again only if something "
        "specific is missing in its extract, and list it in `refetched` with what was "
        "missing.",
    ]
    if not with_data and not without:
        lines.append("- (empty)")
        return "\n".join(lines)
    for entry in with_data[:max_entries]:
        products = []
        for p in entry.products:
            if not p.figures:
                continue
            figures = "; ".join(_figure(f) for f in p.figures[:max_figures])
            more = f"; +{len(p.figures) - max_figures} more" if len(p.figures) > max_figures else ""
            stages = ", ".join(p.stages) or "-"
            products.append(f"{p.model} ({p.kind}; {stages}): {figures}{more}")
        short = entry.notes if len(entry.notes) <= 160 else entry.notes[:157].rstrip() + "..."
        notes = f" Notes: {short}" if entry.notes else ""
        lines.append(
            f"- {entry.supplier} | {' | '.join(products)}.{notes} {entry.url} "
            f"(fetched {entry.fetched:%Y-%m-%d})"
        )
    if len(with_data) > max_entries:
        lines.append(f"- ... {len(with_data) - max_entries} more entries in the catalog")
    if without:
        lines.append("### Pages read without technical data (no need to fetch them again)")
        lines += [f"- {e.url}" for e in without[:max_entries]]
    return "\n".join(lines)


# ---------------------------------------------------------------------- extraction

EXTRACT_SYSTEM = (
    "You extract technical data from supplier datasheets and product pages for a seed "
    "processing plant project. You copy numbers exactly; you never compute or guess."
)

EXTRACT_TASK = """# Extract the technical data of a fetched page
The page above was fetched from {url} ({title}). List what a plant engineer needs from it:
- `supplier`: the manufacturer (or seller, if it is not the manufacturer).
- `products`: each machine or unit the page gives data for: its model, its kind (e.g.
  fine cleaner, gravity separator, pelleting drum, fluid-bed dryer, bagger, palletizer,
  transformer, compressor), the steps or areas it serves (from: {stages}), and its
  figures: every number with its name, unit and conditions (capacity t/h and for which
  crop, power kW, dimensions m, weight kg, air or aspiration m3/h, heat, batch size,
  cycle time, price, lead time). A range gives two figures (min and max).
- At most {max_products} products. If the page lists more, keep the ones closest to this
  plant (seed lines of about 0.5-5 t/h; utilities for a plant of a few MW) and name the
  others in `notes`.
- Copy numbers exactly as the page gives them, converting only units (mm to m).
- `notes`: other facts that matter: the scale (laboratory, pilot, industrial), ATEX,
  what the page does not give (e.g. no kW, no price), regional availability.
If the page has no technical data (a home page, a list of products, a contact form),
give no products and say what the page is in `notes`.{focus}
Call submit_catalog_entry."""


def _attachment(document: FetchedDocument) -> dict[str, object] | None:
    if document.is_pdf:
        if len(document.data) > MAX_PDF_CHARS:
            return None
        return {
            "type": "document",
            "source": {"type": "base64", "media_type": "application/pdf", "data": document.data},
        }
    return {"type": "text", "text": f"# The page\n\n{document.data[:MAX_TEXT_CHARS]}"}


def extract(
    caller: AgentCaller,
    document: FetchedDocument,
    agent_id: str,
    fetched: date,
    focus: str | None = None,
    reserve: float = 0.0,
) -> tuple[CatalogEntry | None, str | None]:
    """The catalog entry for a fetched page, or None and why not."""
    attachment = _attachment(document)
    if attachment is None:
        return None, f"{document.url}: too large to extract"
    hint = f"\nThe agent fetched it again because this was missing: {focus}" if focus else ""
    limits = caller.config.limits
    try:
        sub, errors = caller.call(
            agent=None,
            stage="catalog",
            task=EXTRACT_TASK.format(
                url=document.url,
                title=document.title or "no title",
                stages=", ".join((*PROCESS_STEPS, *OTHER_AREAS)),
                max_products=limits.catalog_max_products,
                focus=hint,
            ),
            submission=CatalogExtract,
            tool_name="submit_catalog_entry",
            tool_description="Submit the technical extract of the page.",
            effort=caller.config.effort.summarizer,
            system=(EXTRACT_SYSTEM,),
            include_briefing=False,
            max_tokens=limits.catalog_max_tokens,
            attachments=[attachment],
            reserve=reserve,
            meta={"url": document.url},
        )
    except BudgetExceeded as exc:
        if exc.scope == "run":
            raise
        return None, f"{document.url}: round budget too low to extract"
    # Not saved when it failed or is still incomplete after the retry (e.g. cut off at
    # the output limit): a partial extract would tell the team not to fetch the page.
    if sub is None or errors:
        return None, f"{document.url}: extraction failed ({'; '.join(errors)[:200]})"
    first = sub.products[0].model if sub.products else document.title
    entry = CatalogEntry(
        **sub.model_dump(),
        id=entry_id(document.url, sub.supplier, first),
        url=document.url,
        title=document.title,
        fetched=fetched,
        run_id=caller.run_id,
        round=caller.round,
        agent_id=agent_id,
        pdf=document.is_pdf,
    )
    return entry, None
