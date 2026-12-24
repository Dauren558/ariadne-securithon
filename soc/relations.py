"""Profile imported tables and suggest joins from observed key overlap.

A matching field is a lead for the analyst, never proof that records belong
together. Counts refer to source rows, before any expansion by a LEFT JOIN.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from heapq import nsmallest
from itertools import combinations

from .catalog import Catalog
from .datasets import _BundleCatalog


# Preserve business identifiers such as node and session, even on custom tables.
_METADATA = {"scope_id", "source", "ref", "state", "collected_at"}
_NON_KEYS = {"status", "success", "type", "kind", "flag", "timestamp", "date",
             "time", "at", "bytes", "amount", "price", "quantity", "total", "count"}
_MAX_LINKS = 128


def _value(value):
    if isinstance(value, str) and not value.strip():
        return None
    # Python treats bool as 0/1. Keep JSON flags separate in distinct counts.
    return (bool, value) if isinstance(value, bool) else value


@dataclass
class _Field:
    table: str
    name: str
    values: list
    counts: Counter
    missing: int
    blanks: set

    @classmethod
    def read(cls, table, name, rows):
        raw = [row.get(name) for row in rows]
        values = [_value(v) for v in raw]
        blanks = {v for v, key in zip(raw, values) if v is not None and key is None}
        counts = Counter(values)
        missing = counts.pop(None, 0)
        return cls(table, name, values, counts, missing, blanks)

    @property
    def unique(self):
        return bool(self.counts) and len(self.counts) == len(self.values) - self.missing

    def describe(self):
        return dict(name=self.name, distinct=len(self.counts), missing=self.missing,
                    missing_ratio=self.missing / len(self.values) if self.values else 0,
                    unique=self.unique)

    def candidate(self):
        return (bool(self.counts) and self.name not in _NON_KEYS and not self.name.endswith("_at")
                and not any(isinstance(v, tuple) for v in self.counts))


def _compare(a, b):
    # Unlike NULL, two identical blank strings join in SQL. Do not propose
    # a script that would silently treat missing keys as a confirmed match.
    if not a.blanks.isdisjoint(b.blanks):
        return
    shared = a.counts.keys() & b.counts.keys()
    if not shared:
        return
    # Suppress constant categories, weak coincidences, and joins whose output
    # would be dominated by a Cartesian product of repeated labels.
    smaller = min(len(a.counts), len(b.counts))
    if not a.unique and not b.unique and len(shared) < 2:
        return
    if len(shared) * 4 < smaller and not (a.name == "id" or a.name.endswith("_id")):
        return
    pairs = sum(a.counts[v] * b.counts[v] for v in shared)
    if pairs > 4 * max(len(a.values), len(b.values)):
        return

    def direction(field):
        # Keep the side with more unpaired nonempty records visible first.
        gaps = sum(n for v, n in field.counts.items() if v not in shared)
        return gaps, field.missing, not field.unique, len(field.values)

    left, right = sorted((a, b), key=direction, reverse=True)
    gaps = [i for i, value in enumerate(left.values, 1) if value not in shared]
    if left.unique:
        kind = "1:1" if right.unique else "1:N"
    else:
        kind = "N:1" if right.unique else "N:M"
    return dict(left=left.table, right=right.table, field=left.name, kind=kind,
                matched=len(left.values) - len(gaps), unmatched=len(gaps),
                distinct_matched=len(shared), distinct_unmatched=len(left.counts) - len(shared),
                missing=left.missing, orphan_rows=gaps,
                right_unmatched=len(right.values) - sum(right.counts[v] for v in shared),
                right_distinct_unmatched=len(right.counts) - len(shared))


def _rank(link):
    return (not link["distinct_unmatched"], link["kind"] == "N:M",
            -link["distinct_matched"], -link["matched"],
            link["left"], link["right"], link["field"])


def _queries(link, columns):
    left, right, key = link["left"], link["right"], link["field"]
    fk = link.get("right_field",key)
    join = f"FROM {left} | LEFT JOIN {right} ON {left}.{key} = {right}.{fk}"
    # Both keys stay visible even on wide tables. An unpaired row appears first.
    fields = [f"{left}.{key}", f"{right}.{fk}"]
    for table, skip in ((left,key),(right,fk)):
        other = [f"{table}.{c}" for c in columns[table] if c != skip]
        fields.extend(other[:4])
    select = " | SELECT " + ", ".join(fields)
    link["query"] = join + select + f" | ORDER BY {right}.{fk} ASC | LIMIT 200"
    link["orphan_query"] = join + f" | WHERE {right}.{fk} IS NULL" + select + " | LIMIT 200"


def profile(catalog: Catalog) -> dict:
    """Read each original table once. Never read a live sensor or generated view."""
    if not isinstance(catalog, _BundleCatalog):
        raise ValueError("Для поиска связей выберите табличный снимок.")
    scope = catalog.metadata["id"]
    tables, columns = [], {}
    by_name = defaultdict(list)
    for table in catalog.tables:
        if table.name not in catalog.metadata["tables"]:
            continue
        if table.name == "journal" and getattr(catalog, "reconciled", False):
            continue
        rows = list(table.read(scope))
        fields = [_Field.read(table.name, c, rows) for c in table.columns if c not in _METADATA]
        tables.append(dict(name=table.name, rows=len(rows), fields=[f.describe() for f in fields]))
        columns[table.name] = [f.name for f in fields if f.counts]
        for field in fields:
            if field.candidate():
                by_name[field.name].append(field)

    def candidates():
        for fields in by_name.values():
            for a, b in combinations(fields, 2):
                link = _compare(a, b)
                if link:
                    yield link

    # A wide snapshot can have tens of thousands of possible joins. Keep the
    # strongest suggestions without allocating query text for discarded pairs.
    links = nsmallest(_MAX_LINKS + 1, candidates(), key=_rank)
    truncated = len(links) > _MAX_LINKS
    links = links[:_MAX_LINKS]
    for link in links:
        _queries(link, columns)
    return dict(tables=tables, links=links, truncated=truncated)


def visual_profile(cat):
    """Build executable drilldowns for dissimilar names, preserving the existing audit."""
    from .inference import infer
    result=profile(cat)
    data={t.name:list(t.read(cat.metadata["id"])) for t in cat.tables if t.snapshot}
    columns={t.name:t.columns for t in cat.tables if t.snapshot}
    for edge in infer(data):
        if edge["lf"]==edge["rf"]:
            continue
        if len(result["links"])>=_MAX_LINKS:
            result["truncated"]=True
            break
        reverse=edge["right_unmatched"]>edge["unmatched"]
        left,right,x,y=edge["left"],edge["right"],edge["lf"],edge["rf"]
        if reverse:
            left,right,x,y=right,left,y,x
        link=dict(left=left,right=right,field=x,right_field=y,
                  kind={"1:N":"N:1","N:1":"1:N"}.get(edge["kind"],edge["kind"]) if reverse else edge["kind"],
                  matched=edge["right_matched" if reverse else "matched"],
                  unmatched=edge["right_unmatched" if reverse else "unmatched"],
                  missing=edge["right_missing" if reverse else "left_missing"],
                  right_unmatched=edge["unmatched" if reverse else "right_unmatched"],
                  strength=edge["strength"],reason=edge["reason"])
        _queries(link,columns)
        result["links"].append(link)
    return result
