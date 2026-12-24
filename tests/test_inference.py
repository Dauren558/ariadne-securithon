from copy import deepcopy

import pytest

from soc.inference import infer


def rows(field, *values):
    return [{field:v} for v in values]


def test_renamed_keys_use_exact_values_and_count_source_rows_not_join_pairs():
    data = {"staff": rows("badge","E-42","E-05","E-47","E-82"),
            "entries": rows("seen","E-42","E-42","E-47","E-05","E-82","E-93")}
    before = deepcopy(data)
    link, = infer(data)
    assert data == before
    assert link == infer({k:list(reversed(v)) for k,v in reversed(list(data.items()))})[0]
    assert (link["left"],link["lf"],link["right"],link["rf"]) == ("entries","seen","staff","badge")
    assert link["strength"]=="strong" and not link["ambiguous"] and link["kind"]=="N:1"
    assert (link["matched"],link["unmatched"],link["right_matched"],link["right_unmatched"])==(5,1,4,0)
    assert link["distinct"]==4 and link["left_duplicates"]==1


@pytest.mark.parametrize("values", [
    [True,False,None], [0,1,1,1], ["true","false"], ["ok","failed","unknown"],
    [1,2,3,4], ["0001","0002","0003"], [1001,1002,1003],
    ["2026-12-01","2026-12-02","2026-12-03"], ["A","B","C"], [None,""," ","-"],
])
def test_flags_dates_and_short_sequences_are_not_keys(values):
    assert not infer({"a":rows("x",*values), "b":rows("y",*values)})


def test_shared_name_is_not_enough_or_equivalent_to_type_conversion():
    assert not infer({"a":rows("id","XA-10","XA-11","XA-12"), "b":rows("id","XA-12","XA-13","XA-14")})
    assert not infer({"a":rows("id","01037","02812","03824"), "b":rows("id",1037,2812,3824)})
    assert not infer({"a":rows("id","TX-1","TX-2","TX-3"), "b":rows("id","tx-1","tx-2","tx-3")})


def test_competing_fields_are_not_decided_by_alphabetical_order():
    ids = ["U-811","U-554","U-007","U-751"]
    data = {"people":rows("pass_id",*ids),
            "moves":[{"sender":a,"reviewer":b} for a,b in zip(ids,ids[::-1])]}
    edges = infer(data)
    assert len(edges)==2
    for edge in edges:
        assert edge["ambiguous"] and edge["strength"]=="tentative"
        alt, = edge["alternatives"]
        assert {edge["lf"],alt["lf"]}=={"sender","reviewer"}
        assert "другой ключ" in edge["reason"]


def test_non_unique_and_missing_keys_are_separate_from_matches():
    data = {"a":rows("x","K-7","K-7","K-8","K-9",None),
            "b":rows("y","K-7","K-7","K-8","K-9","K-10")}
    link, = infer(data)
    assert link["strength"]=="tentative" and link["kind"]=="N:M"
    assert link["matched"]==4 and link["right_matched"]==4 and link["pairs"]==6
    assert link["left_missing"]==1 and link["right_missing"]==0
    assert link["unmatched"]==link["right_unmatched"]==1
    data["a"][-1]["x"]=""
    data["b"][-1]["y"]=""
    assert infer(data)==[]


def test_sparse_inputs_or_two_distinct_keys_cannot_be_strong():
    keys=["A-37","A-19","A-08"]
    for partial in ([*keys,None,""],keys[:2]):
        link, = infer({"a":rows("x",*keys), "b":rows("y",*partial)})
        assert link["strength"]=="tentative"
    assert not infer({"a":rows("x",*keys), "b":rows("y",*keys,*[None]*30)})


def test_last_row_is_considered_in_a_large_table():
    keys=[f"LK-{i:05d}" for i in range(10_000)]
    link, = infer({"a":rows("one",*keys), "b":rows("two",*keys[:-1])})
    assert link["strength"]=="strong" and link["matched"]==9_999 and link["unmatched"]==1
    with pytest.raises(ValueError, match="10 000"):
        infer({"a":rows("one",*keys,"overflow")})


def test_large_number_of_reused_values_cannot_generate_unbounded_joins():
    tables = {f"t{i}":[{f"k{j}":f"code-{n}" for j in range(5)} for n in range(12)] for i in range(32)}
    assert not infer(tables)
