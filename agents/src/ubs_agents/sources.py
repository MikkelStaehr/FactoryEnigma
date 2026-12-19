"""Sources the team retrieved, and the check that no source is made up.

A source URL counts only if it came back from web search or web fetch during the run.
``SPEC.md#anchor`` references are always allowed (locked game rules).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from ubs_agents.llm.types import WebResult
from ubs_agents.schemas import FigureClaim
from ubs_sim.figure import iter_provenance


def normalize(url: str) -> str:
    parts = urlsplit(url.strip())
    path = parts.path.rstrip("/")
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, parts.query, ""))


def is_spec_ref(source: str) -> bool:
    return source.startswith("SPEC.md#")


@dataclass
class RetrievedSource:
    url: str
    title: str | None
    kind: str
    round: int
    agent_id: str


@dataclass
class SourceRegistry:
    retrieved: dict[str, RetrievedSource] = field(default_factory=dict)
    fetched: set[str] = field(default_factory=set)  # read in full with web_fetch

    def add(self, results: list[WebResult], round_: int, agent_id: str) -> list[RetrievedSource]:
        """Register results; returns the new sources, including a known URL fetched now
        for the first time (so the fetch is stored too)."""
        new = []
        for result in results:
            key = normalize(result.url)
            first_fetch = result.kind == "fetch" and key not in self.fetched
            if key in self.retrieved and not first_fetch:
                continue
            source = RetrievedSource(result.url, result.title, result.kind, round_, agent_id)
            self.retrieved[key] = source
            if first_fetch:
                self.fetched.add(key)
            new.append(source)
        return new

    def known(self, url: str) -> bool:
        return is_spec_ref(url) or normalize(url) in self.retrieved

    def was_fetched(self, url: str) -> bool:
        return normalize(url) in self.fetched

    def add_catalog(self, url: str, title: str | None, round_: int, agent_id: str) -> None:
        """A research catalog page: a valid source, read in full, without a new fetch."""
        key = normalize(url)
        self.retrieved.setdefault(key, RetrievedSource(url, title, "catalog", round_, agent_id))
        self.fetched.add(key)

    def title(self, url: str) -> str | None:
        source = self.retrieved.get(normalize(url))
        return source.title if source else None


@dataclass
class FigureUse:
    """A number used in a proposal or decision, for the log."""

    name: str
    value: float
    unit: str | None
    source: str | None
    estimate: str | None
    agent_id: str
    interval: list[float] | None = None
    confidence: str | None = None


def figures_in_decision(decision: Any, agent_id: str) -> list[FigureUse]:
    uses = []
    for path, p in iter_provenance(decision):
        value = getattr(p, "value", None)
        if value is None:
            continue
        uses.append(
            FigureUse(
                path,
                value,
                None,
                p.source,
                p.estimate,
                agent_id,
                getattr(p, "interval", None),
                p.confidence,
            )
        )
    return uses


def figures_in_claims(claims: list[FigureClaim], agent_id: str) -> list[FigureUse]:
    return [
        FigureUse(
            c.name,
            c.value,
            c.unit,
            c.source_url,
            c.estimate_rationale,
            agent_id,
            c.interval,
            c.confidence,
        )
        for c in claims
    ]


def unknown_sources(uses: list[FigureUse], registry: SourceRegistry) -> list[str]:
    """Problems for every figure whose source URL was never retrieved."""
    return [
        f"figure {u.name!r} cites {u.source!r}, which was not retrieved with web_search or "
        "web_fetch in this run; cite a retrieved URL or give an estimate rationale instead"
        for u in uses
        if u.source and not registry.known(u.source)
    ]
