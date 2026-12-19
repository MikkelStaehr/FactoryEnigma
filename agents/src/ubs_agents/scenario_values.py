"""Numbers in a scenario YAML that an answer from UBS can change.

A path names one Figure: keys joined by dots, list items by their ``id``, ``stage``,
``after_stage`` or ``name`` (else their index), e.g. ``sim_params.mass_yield.pelleting``
or ``process_steps[pelleting].legacy.operators_per_shift``.

Edits are made in the YAML text, so comments, anchors and layout stay as they are. A
Figure shared through a YAML anchor changes everywhere it is used.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import yaml
from yaml.constructor import SafeConstructor
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

from ubs_sim import FactoryState

ITEM_KEYS = ("id", "stage", "after_stage", "name")
ANSWERS_ANCHOR = "SPEC.md#answers-from-ubs"


@dataclass
class ScenarioValue:
    path: str
    value: float
    source: str | None
    estimate: str | None
    shared_with: list[str] = field(default_factory=list)  # other paths, same YAML node

    @property
    def basis(self) -> str:
        return "estimat" if self.estimate is not None else "kilde"


def _scalar(node: Node | None) -> Any:
    """A scalar node's value, typed the way yaml.safe_load would type it."""
    if not isinstance(node, ScalarNode):
        return None
    return SafeConstructor().construct_object(node, deep=True)


def _get(node: MappingNode, key: str) -> tuple[ScalarNode, Node] | None:
    for k, v in node.value:
        if isinstance(k, ScalarNode) and k.value == key:
            return k, v
    return None


def _is_figure(node: Node) -> bool:
    if not isinstance(node, MappingNode) or _get(node, "value") is None:
        return False
    value = _scalar(_get(node, "value")[1])  # type: ignore[index]
    has_basis = _get(node, "source") is not None or _get(node, "estimate") is not None
    return isinstance(value, int | float) and not isinstance(value, bool) and has_basis


def _item_key(node: Node, index: int) -> str:
    if isinstance(node, MappingNode):
        for key in ITEM_KEYS:
            found = _get(node, key)
            if found is not None and isinstance(found[1], ScalarNode):
                return found[1].value
    return str(index)


def _walk(node: Node, path: str, out: list[tuple[str, MappingNode]]) -> None:
    if _is_figure(node):
        out.append((path, node))  # type: ignore[arg-type]
    elif isinstance(node, MappingNode):
        for k, v in node.value:
            if isinstance(k, ScalarNode):
                _walk(v, f"{path}.{k.value}" if path else k.value, out)
    elif isinstance(node, SequenceNode):
        for i, item in enumerate(node.value):
            _walk(item, f"{path}[{_item_key(item, i)}]", out)


def _figure_nodes(text: str) -> list[tuple[str, MappingNode]]:
    root = yaml.compose(text)
    out: list[tuple[str, MappingNode]] = []
    if root is not None:
        _walk(root, "", out)
    return out


def catalog(text: str) -> dict[str, ScenarioValue]:
    """Every Figure in the scenario, by path."""
    nodes = _figure_nodes(text)
    by_node: dict[int, list[str]] = {}
    for path, node in nodes:
        by_node.setdefault(id(node), []).append(path)
    values = {}
    for path, node in nodes:
        source = _get(node, "source")
        estimate = _get(node, "estimate")
        values[path] = ScenarioValue(
            path=path,
            value=_scalar(_get(node, "value")[1]),  # type: ignore[index]
            source=_scalar(source[1]) if source else None,
            estimate=_scalar(estimate[1]) if estimate else None,
            shared_with=[p for p in by_node[id(node)] if p != path],
        )
    return values


def format_number(value: float) -> str:
    if float(value).is_integer() and abs(value) < 1e15:
        return str(int(value))
    return repr(float(value))


def _quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _span_keeping_tail(text: str, start: int, end: int, replacement: str) -> tuple[int, int, str]:
    """Replace text[start:end] but keep the whitespace and newlines it ends with."""
    original = text[start:end]
    tail = original[len(original.rstrip()) :]
    return start, end, replacement + tail


@dataclass
class Change:
    path: str
    value: float
    note: str  # the reference written into the Figure's basis


def _must_stay_estimate(path: str) -> bool:
    # Legacy equipment numbers must be estimates (SPEC.md#legacy-equipment).
    return ".legacy." in path


def apply_changes(text: str, changes: list[Change]) -> str:
    """The scenario text with each Figure set to its new value.

    The Figure's basis becomes ``source: SPEC.md#answers-from-ubs``, or, where the model
    requires an estimate (legacy equipment), an estimate that cites the answer. Raises
    ``ValueError`` if a path is unknown, if two changes set one shared node to different
    values, or if the result is not a valid scenario.
    """
    nodes = dict(_figure_nodes(text))
    edits: dict[int, tuple[Change, MappingNode]] = {}
    for change in changes:
        node = nodes.get(change.path)
        if node is None:
            raise ValueError(f"unknown model value {change.path!r}")
        if not math.isfinite(change.value):
            raise ValueError(f"{change.path}: the new value must be a finite number")
        earlier = edits.get(id(node))
        if earlier is not None and earlier[0].value != change.value:
            raise ValueError(
                f"{change.path} and {earlier[0].path} share one YAML anchor but get different "
                "values; split the anchor by hand first"
            )
        edits[id(node)] = (change, node)

    spans: list[tuple[int, int, str]] = []
    for change, node in edits.values():
        value_node = _get(node, "value")[1]  # type: ignore[index]
        spans.append(
            _span_keeping_tail(
                text,
                value_node.start_mark.index,
                value_node.end_mark.index,
                format_number(change.value),
            )
        )
        source = _get(node, "source")
        estimate = _get(node, "estimate")
        basis = source or estimate
        assert basis is not None
        if _must_stay_estimate(change.path):
            key, value = "estimate", _quote(change.note)
        else:
            if _get(node, "confidence") or _get(node, "interval"):
                raise ValueError(f"{change.path}: remove confidence/interval by hand first")
            key, value = "source", _quote(ANSWERS_ANCHOR)
        spans.append(
            _span_keeping_tail(
                text, basis[0].start_mark.index, basis[1].end_mark.index, f"{key}: {value}"
            )
        )
    for start, end, replacement in sorted(spans, reverse=True):
        text = text[:start] + replacement + text[end:]

    data = yaml.safe_load(text)
    FactoryState.model_validate(data)  # raises if the scenario is no longer valid
    after = catalog(text)
    for change, _ in edits.values():
        if after[change.path].value != change.value:
            raise ValueError(f"{change.path}: the edit did not take")
    return text
