"""Domain detection: measure-view anchor + weighted co-occurrence clustering."""

from __future__ import annotations

import itertools
import re
from collections import Counter, defaultdict

import networkx as nx

from aggplan.config import AnalyzeConfig
from aggplan.core.classify import ExploreMeta
from aggplan.core.shapes import Shape


def slug(text: str, max_len: int = 40) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")
    return s[:max_len].strip("_") or "x"


def _view_label(view: str, meta: ExploreMeta, overrides: dict[str, str]) -> str:
    return overrides.get(view) or meta.domain_label(view)


def assign_domains(
    shapes: list[Shape],
    meta: ExploreMeta,
    analyze: AnalyzeConfig,
    max_dims: int,
    use_runtime: bool,
) -> dict[str, dict]:
    """Sets shape.domain in place; returns {domain: {views, shapes, weight}}."""
    groups: dict[frozenset[str], list[Shape]] = defaultdict(list)
    for s in shapes:
        groups[s.anchor].append(s)

    # Pass 1: label each anchor from view_labels; anchors that collide on a label
    # (e.g. users + user_order_facts both labeled "Users") use view names instead.
    def label_base(anchor: frozenset[str]) -> str:
        labels = sorted({slug(_view_label(v, meta, analyze.domain_overrides)) for v in anchor})
        return "_".join(labels) or "misc"

    bases = {a: label_base(a) for a in groups}
    counts: dict[str, int] = defaultdict(int)
    for b in bases.values():
        counts[b] += 1
    for a, b in bases.items():
        if counts[b] > 1:
            bases[a] = "_".join(sorted(slug(v) for v in a)) or "misc"

    domains: dict[str, dict] = {}
    for anchor, members in sorted(groups.items(), key=lambda kv: sorted(kv[0])):
        base = bases[anchor]
        all_dims = set().union(*(s.dims | s.filter_fields for s in members))
        if len(all_dims) <= max_dims or len(members) < 2:
            parts = {base: members}
        else:
            parts = _cluster(members, meta, analyze, base, use_runtime)
        for name, ss in parts.items():
            name = _unique(name, domains)
            for s in ss:
                s.domain = name
            domains[name] = {
                "anchor_views": sorted(anchor),
                "shapes": len(ss),
                "weight": sum(s.weight(use_runtime) for s in ss),
            }
    return domains


def _unique(name: str, existing: dict) -> str:
    if name not in existing:
        return name
    i = 2
    while f"{name}_{i}" in existing:
        i += 1
    return f"{name}_{i}"


def _cluster(
    members: list[Shape],
    meta: ExploreMeta,
    analyze: AnalyzeConfig,
    base: str,
    use_runtime: bool,
) -> dict[str, list[Shape]]:
    g = nx.Graph()
    for s in members:
        w = max(s.weight(use_runtime), 1e-9)
        fields = sorted(s.dims | s.filter_fields)
        for f in fields:
            g.add_node(f)
        for a, b in itertools.combinations(fields, 2):
            prev = g.get_edge_data(a, b, {}).get("weight", 0.0)
            g.add_edge(a, b, weight=prev + w)
    if g.number_of_nodes() == 0:
        return {base: members}
    comms = nx.community.louvain_communities(g, weight="weight", seed=analyze.louvain_seed)
    comms = [frozenset(c) for c in comms]
    buckets: dict[int, list[Shape]] = defaultdict(list)
    for s in members:
        fields = s.dims | s.filter_fields
        if not fields:
            buckets[0].append(s)
            continue
        best = max(range(len(comms)), key=lambda i: (len(fields & comms[i]), -i))
        buckets[best].append(s)
    out: dict[str, list[Shape]] = {}
    ordered = sorted(buckets.items(), key=lambda kv: -sum(s.weight(use_runtime) for s in kv[1]))
    for idx, (ci, ss) in enumerate(ordered):
        views = Counter(
            meta.get(f).view for s in ss for f in (s.dims | s.filter_fields) if meta.get(f)
        )
        top = views.most_common(1)[0][0] if views else None
        suffix = slug(_view_label(top, meta, analyze.domain_overrides)) if top else str(idx + 1)
        name = base if idx == 0 else f"{base}_by_{suffix}"
        if name in out:
            name = f"{name}_{idx + 1}"
        out[name] = ss
    return out
