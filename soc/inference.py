"""Infer candidate equality joins from immutable JSON values, without reading a source.

One result per field pair, left table first alphabetically. Counts refer to rows
before joining. A candidate is a hypothesis, never a declared foreign key.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from heapq import nlargest
import re


MAX_TABLES, MAX_COLUMNS, MAX_ROWS = 32, 64, 10_000
MAX_LINKS = 512
_MAX_FANOUT = 64
_PER_PAIR = 16
_IGNORE = {"scope_id", "state", "source", "ref", "collected_at", "status", "flag",
           "success", "amount", "bytes", "size_bytes", "price", "count", "quantity", "total"}
_FLAGS = set("yes no true false on off ok fail failed unknown none null pending approved denied "
             "active inactive enabled disabled low medium high critical да нет неизвестно".split())
_TEMPORAL = re.compile(r"(?:\d{4}-\d\d-\d\d(?:[T ].*)?|\d\d?[./]\d\d?[./]\d{4}|\d\d?:\d\d(?::\d\d)?)$")
_IDENTIFIER = re.compile(r"(?=.*\d)(?=.*[^\W\d_])|[^@\s]+@[^@\s]+\.[^\s]+",re.UNICODE)


@dataclass
class _Column:
    table: str
    field: str
    rows: int
    freq: Counter
    missing: int
    blanks: set

    @property
    def duplicate(self):
        return self.rows-self.missing-len(self.freq)


def _columns(data):
    if len(data) > MAX_TABLES:
        raise ValueError("Для сверки выберите до 32 таблиц.")
    for name in sorted(data):
        rows = data[name]
        if len(rows)>MAX_ROWS:
            raise ValueError(f"Для сверки таблицы {name} выберите до 10 000 строк.")
        counts, blanks, skip = defaultdict(Counter), defaultdict(set), set()
        fields = set()
        for row in rows:
            for field,value in row.items():
                fields.add(field)
                if len(fields)>MAX_COLUMNS:
                    raise ValueError(f"Сократите число полей в таблице {name} до 64.")
                if value is None or field in skip or field in _IGNORE:
                    continue
                if isinstance(value,str):
                    if not value.strip() or value.strip().casefold() in {"n/a","null","none","?","-"}:
                        blanks[field].add(value)
                        continue
                    if len(value)>256:
                        skip.add(field)
                        continue
                elif type(value) is not int and not (type(value) is float and value.is_integer()):
                    # A boolean is not an integer key, even though True == 1 in Python.
                    skip.add(field)
                    continue
                counts[field][value]+=1
        for field,freq in sorted(counts.items()):
            if field in skip or len(freq)<2 or sum(freq.values()) * 4 < len(rows):
                continue
            if all(type(v) is str and (v.casefold() in _FLAGS or _TEMPORAL.fullmatch(v)) for v in freq):
                continue
            yield _Column(name,field,len(rows),freq,len(rows)-sum(freq.values()),blanks[field])


def _candidates(cols):
    """Bound overlap discovery even if every table repeats the same categories."""
    index = {}
    for i,col in enumerate(cols):
        for value in col.freq:
            owners = index.get(value)
            if owners is None:
                index[value] = i
            elif isinstance(owners,int):
                index[value] = [owners,i]
            elif owners and len(owners)<_MAX_FANOUT:
                owners.append(i)
            else:
                index[value] = []  # No pair can be discovered by this common label alone.
    for i,col in enumerate(cols):
        peers = Counter()
        for value in col.freq:
            owners = index[value]
            if isinstance(owners,list):
                for j in owners:
                    if j>i and cols[j].table!=col.table:
                        peers[j]+=1
        for j,shared in sorted(peers.items()):
            smaller = min(len(col.freq),len(cols[j].freq))
            if shared>=2 and shared*2>=smaller:
                yield i,j,shared,shared/smaller


def _evidence(shared):
    """Return a conservative label for the observed domain, independent of names."""
    n = len(shared)
    if all(type(v) in (int,float) or (v.isascii() and v.isdigit()) for v in shared):
        numbers = sorted(int(v) for v in shared)
        if max(map(abs,numbers))<1000 or n<3:
            return None
        regular = all(b-a==numbers[1]-numbers[0] for a,b in zip(numbers,numbers[1:]))
        if regular and n<6:
            return None
        return "weak" if regular or n<5 else "key"
    codes = sum(type(v) is str and len(v)>=3 and bool(_IDENTIFIER.match(v))
                and not _TEMPORAL.fullmatch(v) for v in shared)
    if codes*4 >= n*3:
        return "key" if codes>=3 else "weak"
    if n<3 or all(type(v) is str and (v.casefold() in _FLAGS or len(v)<=2) for v in shared):
        return None
    return "weak"


def _compare(a,b):
    if not a.blanks.isdisjoint(b.blanks):
        # Two blank strings join in SQL. They cannot substantiate a link.
        return None
    shared = a.freq.keys() & b.freq.keys()
    evidence = _evidence(shared)
    if not evidence:
        return None
    l = sum(a.freq[v] for v in shared)
    r = sum(b.freq[v] for v in shared)
    pairs = sum(a.freq[v]*b.freq[v] for v in shared)
    kind = ("N:M" if b.duplicate else "N:1") if a.duplicate else ("1:N" if b.duplicate else "1:1")
    if evidence=="weak" and kind=="N:M" and len(shared)<5:
        return None
    if pairs > 8*max(a.rows,b.rows):
        return None
    coverage = max(min(len(shared)/len(a.freq),l/a.rows),min(len(shared)/len(b.freq),r/b.rows))
    issues = []
    if evidence=="weak":
        issues.append("Мало отличительных значений, совпадение может быть случайным.")
    if coverage<.8:
        issues.append("Значительная часть ключей не совпала.")
    if a.missing or b.missing:
        issues.append(f"Пустых ключей слева — {a.missing}, справа — {b.missing}.")
    if kind=="N:M":
        issues.append("Ключи повторяются с обеих сторон, пары неоднозначны.")
    if max(max(a.freq.values())/a.rows,max(b.freq.values())/b.rows)>.75:
        issues.append("Большинство записей имеют один и тот же ключ.")
    return dict(left=a.table, right=b.table, lf=a.field, rf=b.field, kind=kind,
                matched=l, unmatched=a.rows-l, right_matched=r, right_unmatched=b.rows-r,
                distinct=len(shared), pairs=pairs, left_missing=a.missing,right_missing=b.missing,
                left_coverage=round(l/a.rows,6),right_coverage=round(r/b.rows,6),
                left_duplicates=a.duplicate, right_duplicates=b.duplicate,
                strength="tentative" if issues else "strong", _issues=issues, _coverage=coverage)


def _rank(edge):
    return (edge["strength"]!="strong",-edge["distinct"],-edge["_coverage"],
            edge["left"],edge["right"],edge["lf"],edge["rf"])


def infer(data: dict[str, list[dict]]) -> list[dict]:
    """Find exact-value joins in a snapshot. No model, I/O or data mutations."""
    cols = list(_columns(data))
    groups = defaultdict(list)
    for i,j,n,containment in _candidates(cols):
        groups[cols[i].table,cols[j].table].append((containment,n,i,j))
    results = []
    for candidates in groups.values():
        crowded = len(candidates)>_PER_PAIR
        links = []
        for _,_,i,j in nlargest(_PER_PAIR,candidates):
            link = _compare(cols[i],cols[j])
            if link:
                links.append(link)
        links.sort(key=_rank)
        for link in links:
            # Competing references into the same key can encode different roles.
            # Don't silently choose one because its name sorted first.
            others = [dict(lf=f["lf"],rf=f["rf"],distinct=f["distinct"]) for f in links
                      if f is not link and (link["lf"]==f["lf"] or link["rf"]==f["rf"])
                      and f["_coverage"]>=link["_coverage"]*.8
                      and f["distinct"]>=.75*link["distinct"]]
            link["alternatives"] = others[:4]
            link["ambiguous"] = bool(others or crowded)
            issues = link.pop("_issues")
            if others:
                issues.append("Есть другой ключ с сопоставимым числом совпадений. Уточните назначение полей.")
            if crowded:
                issues.append("Слишком много вариантов связи. Список проверенных ключей ограничен.")
            if issues:
                link["strength"]="tentative"
            desc = (f"Совпало разных значений — {link['distinct']}. "
                    f"Строк с парой слева — {link['matched']}, справа — {link['right_matched']}.")
            link["reason"] = " ".join([desc,*issues])
            results.append(link)
    results.sort(key=_rank)
    for link in results:
        del link["_coverage"]
    return results[:MAX_LINKS]
