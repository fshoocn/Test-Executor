from models import CaseSet, SingleCase
from views.script_view import _group_keys, _table_rows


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
    rows = _table_rows(cases, keys, prefix="0/")

    assert keys == ["0/0", "0/0.0"]
    assert [row.data for row in rows] == ["0/0", "0/0.0", None]
