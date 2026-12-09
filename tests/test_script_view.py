from models import CaseSet, SingleCase
from views.data_table import flatten_rows, group_keys
from views.script_view import _case_rows, _group_keys


def test_group_keys_expand_all_case_sets_for_tree_rows():
    cases = [
        CaseSet(
            title="Diagnotics_Test",
            cases=[
                CaseSet(
                    title="x2701",
                    cases=[SingleCase(name="XM_Diagnostic_FUNC_001")],
                )
            ],
        )
    ]

    keys = _group_keys(cases, "0/")
    rows = _case_rows(cases, prefix="0/")

    assert keys == ["0/0", "0/0.0"]
    assert [r.key for r in rows] == ["0/0"]
    assert [r.key for r in rows[0].children] == ["0/0.0"]
    assert [r.key for r in rows[0].children[0].children] == ["0/0.0.0"]
    # 全部展开时摊平可见
    flat = flatten_rows(rows, keys)
    assert [f.row.key for f in flat] == ["0/0", "0/0.0", "0/0.0.0"]
