"""Explore metadata model + field classification (from lookml_model_explore)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from aggplan.core import rules

_REF_RE = re.compile(r"\$\{([A-Za-z0-9_.]+)\}")
_FANNED_RELS = {"many_to_one", "many_to_many", ""}
_FANOUT_RELS = {"one_to_many", "many_to_many"}


@dataclass
class FieldInfo:
    name: str
    view: str
    kind: str  # dimension | measure | filter | parameter
    type: str
    sql: str | None = None
    view_label: str | None = None
    label: str | None = None
    tags: list[str] = field(default_factory=list)
    primary_key: bool = False
    hidden: bool = False
    dimension_group: str | None = None
    timeframe: str | None = None
    liquid: bool = False


@dataclass
class MeasureClass:
    cls: str
    leaves: frozenset[str]
    reasons: tuple[str, ...] = ()
    approx_candidates: frozenset[str] = frozenset()  # exact only because of these


class ExploreMeta:
    def __init__(
        self,
        raw: dict,
        approximate_measures: list[str] | None = None,
        hll_dialects: list[str] | None = None,
    ):
        self.raw = raw
        self.model = raw.get("model_name")
        self.name = raw.get("name")
        self.base_view = raw.get("view_name") or raw.get("name")
        self.dialect = (raw.get("dialect_name") or "") or None
        self.connection = raw.get("connection_name")
        self.approximate = set(approximate_measures or [])
        self.hll = (self.dialect or "") in set(hll_dialects or [])
        self.fields: dict[str, FieldInfo] = {}
        self.groups: dict[str, dict[str, str]] = {}
        fields = raw.get("fields") or {}
        for kind_key, kind in (
            ("dimensions", "dimension"),
            ("measures", "measure"),
            ("filters", "filter"),
            ("parameters", "parameter"),
        ):
            for f in fields.get(kind_key) or []:
                info = self._field(f, kind)
                self.fields[info.name] = info
                if info.dimension_group and info.timeframe:
                    self.groups.setdefault(info.dimension_group, {})[info.timeframe] = info.name
        self.joins = self._joins(raw.get("joins") or [])
        self._param_consumers = self._parameter_consumers(raw)
        self.required_fields = self._required(raw)
        self._mcache: dict[str, MeasureClass] = {}

    # ---- construction helpers ----------------------------------------------------
    @staticmethod
    def _field(f: dict, kind: str) -> FieldInfo:
        name = f["name"]
        ftype = f.get("type") or ""
        group = f.get("dimension_group")
        timeframe = None
        if group and ftype.startswith("date_"):
            timeframe = ftype[len("date_") :]
        if f.get("parameter"):
            kind = "parameter"
        if f.get("is_filter") and kind == "dimension":
            kind = "filter"
        sql = f.get("sql")
        return FieldInfo(
            name=name,
            view=f.get("view") or name.split(".")[0],
            kind=kind,
            type=ftype,
            sql=sql,
            view_label=f.get("view_label"),
            label=f.get("label_short") or f.get("label"),
            tags=list(f.get("tags") or []),
            primary_key=bool(f.get("primary_key")),
            hidden=bool(f.get("hidden")),
            dimension_group=group,
            timeframe=timeframe,
            liquid=rules.has_liquid(sql) or bool(f.get("liquid_expression")),
        )

    def _joins(self, joins: list[dict]) -> dict[str, dict]:
        out: dict[str, dict] = {}
        names = {j["name"] for j in joins}
        for j in joins:
            refs = {r.split(".")[0] for r in _REF_RE.findall(j.get("sql_on") or "")}
            refs |= set(j.get("required_joins") or [])
            refs.discard(j["name"])
            parents = [r for r in refs if r in names or r == self.base_view]
            parent = self.base_view if (not parents or self.base_view in parents) else parents[0]
            out[j["name"]] = {"relationship": j.get("relationship") or "", "parent": parent}
        return out

    def _parameter_consumers(self, raw: dict) -> dict[str, set[str] | None]:
        """For each parameter / templated filter, the fields whose SQL reads it.

        None means it is read at the explore level (e.g. sql_table_name), so every
        query depends on it. Consumers are closed transitively over ${field} refs.
        """
        out: dict[str, set[str] | None] = {}
        explore_sql = " ".join(
            str(raw.get(k) or "")
            for k in ("sql_table_name", "sql_always_where", "sql_always_having")
        )
        # Only SQL matters: html/labels that read a parameter don't change the query.
        texts = {f.name: f.sql or "" for f in self.fields.values()}
        for p in (f for f in self.fields.values() if f.kind in ("parameter", "filter")):
            short = re.escape(p.name.split(".")[-1])
            pat = re.compile(
                rf"\{{%\s*(?:parameter|condition)\s+(?:\w+\.)?{short}\s*%\}}"
                rf"|\b(?:\w+\.)?{short}\._(?:parameter_value|is_filtered|in_query)"
            )
            if pat.search(explore_sql):
                out[p.name] = None
                continue
            consumers = {n for n, t in texts.items() if n != p.name and pat.search(t)}
            changed = True
            while changed:
                changed = False
                for n in texts:
                    if n in consumers:
                        continue
                    view = self.fields[n].view
                    refs = {
                        self._resolve_ref(view, r)
                        for r in _REF_RE.findall(self.fields[n].sql or "")
                    }
                    if refs & consumers:
                        consumers.add(n)
                        changed = True
            out[p.name] = consumers
        return out

    def parameter_is_inert(self, param: str, used_fields: set[str]) -> bool:
        """A parameter/templated-filter value that no field in the query reads."""
        consumers = self._param_consumers.get(param)
        if consumers is None:
            return False
        return not (consumers & used_fields)

    def _required(self, raw: dict) -> list[str]:
        req: list[str] = []
        self.default_filter_fields: list[str] = []
        for key in ("always_filter", "conditionally_filter"):
            for item in raw.get(key) or []:
                # The API returns {"name": field, "value": default}; older shapes use "field".
                name = (item.get("name") or item.get("field")) if isinstance(item, dict) else item
                if name:
                    req.append(name)
                    self.default_filter_fields.append(name)
        access: list[str] = []
        for item in raw.get("access_filters") or []:
            name = item.get("field") if isinstance(item, dict) else None
            if name:
                access.append(name)
        access.extend(raw.get("access_filter_fields") or [])
        # Per-user values: an exact-match table can't bake them in as filters.
        self.access_filter_fields: list[str] = sorted(set(access))
        return sorted(set(req) | set(access))

    # ---- queries ------------------------------------------------------------------
    def get(self, name: str) -> FieldInfo | None:
        return self.fields.get(name)

    def is_measure(self, name: str) -> bool:
        f = self.fields.get(name)
        return bool(f and f.kind == "measure")

    def time_info(self, name: str) -> tuple[str, str] | None:
        f = self.fields.get(name)
        if f and f.dimension_group and f.timeframe:
            return f.dimension_group, f.timeframe
        return None

    def join_path(self, view: str) -> list[str]:
        rels: list[str] = []
        seen = set()
        cur = view
        while cur != self.base_view and cur in self.joins and cur not in seen:
            seen.add(cur)
            rels.append(self.joins[cur]["relationship"])
            cur = self.joins[cur]["parent"]
        return rels

    def view_is_fanned(self, view: str) -> bool:
        """Rows of `view` are duplicated by the join path (symmetric aggregates)."""
        if view == self.base_view:
            return False
        return any(r in _FANNED_RELS for r in self.join_path(view))

    def view_fans_out(self, view: str) -> bool:
        """Including `view` duplicates rows of the base/ancestor views."""
        if view == self.base_view:
            return False
        return any(r in _FANOUT_RELS for r in self.join_path(view))

    def _resolve_ref(self, owner_view: str, ref: str) -> str:
        return ref if "." in ref else f"{owner_view}.{ref}"

    def measure_class(self, name: str, _stack: frozenset[str] = frozenset()) -> MeasureClass:
        if name in self._mcache:
            return self._mcache[name]
        f = self.fields.get(name)
        if f is None or f.kind != "measure":
            mc = MeasureClass(rules.CLASS_INELIGIBLE, frozenset(), ("unknown_measure",))
        elif f.liquid:
            mc = MeasureClass(rules.CLASS_INELIGIBLE, frozenset([name]), ("liquid",))
        elif f.type in rules.DERIVED_MEASURE_TYPES:
            mc = self._derived(f, _stack | {name})
        elif f.type in rules.ROLLUP_MEASURE_TYPES:
            if self.view_is_fanned(f.view):
                mc = MeasureClass(rules.CLASS_EXACT, frozenset([name]), ("fanout",))
            else:
                mc = MeasureClass(rules.CLASS_ROLLUP, frozenset([name]))
        elif f.type in rules.APPROX_ELIGIBLE_TYPES and self.hll and name in self.approximate:
            mc = MeasureClass(rules.CLASS_ROLLUP, frozenset([name]), ("approx",))
        else:
            approx = (
                frozenset([name])
                if f.type in rules.APPROX_ELIGIBLE_TYPES and self.hll
                else frozenset()
            )
            mc = MeasureClass(rules.CLASS_EXACT, frozenset([name]), (f"type:{f.type}",), approx)
        self._mcache[name] = mc
        return mc

    def _derived(self, f: FieldInfo, stack: frozenset[str]) -> MeasureClass:
        refs = [self._resolve_ref(f.view, r) for r in _REF_RE.findall(f.sql or "")]
        measure_refs = [r for r in refs if self.is_measure(r)]
        other_refs = [r for r in refs if not self.is_measure(r)]
        if not measure_refs or other_refs:
            return MeasureClass(rules.CLASS_EXACT, frozenset([f.name]), ("number_raw_sql",))
        leaves: set[str] = set()
        classes: list[str] = []
        reasons: list[str] = []
        approx: set[str] = set()
        for r in measure_refs:
            if r in stack:
                return MeasureClass(rules.CLASS_INELIGIBLE, frozenset([f.name]), ("cycle",))
            sub = self.measure_class(r, stack)
            leaves |= sub.leaves
            classes.append(sub.cls)
            reasons.extend(sub.reasons)
            approx |= sub.approx_candidates
        cls = rules.strictest(classes)
        # Approx helps only if every exact leaf is approx-eligible.
        exact_leaves = {
            leaf for leaf in leaves if self.measure_class(leaf).cls == rules.CLASS_EXACT
        }
        approx_cands = frozenset(approx) if exact_leaves and exact_leaves <= approx else frozenset()
        return MeasureClass(cls, frozenset(leaves), tuple(dict.fromkeys(reasons)), approx_cands)

    def field_ineligible_reason(self, name: str) -> str | None:
        f = self.fields.get(name)
        if f is None:
            return "custom_field_or_unknown"
        if f.kind in ("parameter", "filter"):
            return "parameter_or_templated_filter"
        if f.liquid:
            return "liquid"
        return None

    def domain_label(self, view: str) -> str:
        labels = [f.view_label for f in self.fields.values() if f.view == view and f.view_label]
        if labels:
            return max(set(labels), key=labels.count)
        return view
