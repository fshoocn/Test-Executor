"""用例筛选（子串/通配符/多维度组合）的测试。"""

from services.scripts.case_filter import (
    CaseItem,
)
from services.scripts.case_filter import (
    filter_cases as _filter_cases,
)
from services.scripts.case_filter import (
    is_canoe_script as _is_canoe_script,
)
from services.scripts.case_filter import (
    match_filter as _match_filter,
)
from services.scripts.case_filter import (
    match_set as _match_set,
)
from services.scripts.case_filter import (
    selected_case_items as _selected_case_items,
)


def test_canoe_cfg_hides_discover_row():
    assert _is_canoe_script("D:/proj/Sec_SecOC_all.cfg")
    assert _is_canoe_script("D:/proj/Sec_SecOC_all.CFG")
    assert not _is_canoe_script("D:/scripts/pytest_folder")
    assert not _is_canoe_script("")

ITEM = CaseItem(
    key="test_login.py/TestLogout/test_logout_ok",
    name="test_logout_ok",
    sets="test_login.py/TestLogout",
    description="退出登录后会话失效",
    tags=["smoke", "P0"],
    set_paths=("test_login.py", "test_login.py/TestLogout"),
)


def test_empty_filter_matches_all():
    assert _match_filter("", ITEM)
    assert _match_filter("   ", ITEM)


def test_plain_term_matches_full_key():
    assert _match_filter("logout", ITEM)
    assert _match_filter("LOGOUT", ITEM)
    assert not _match_filter("signup", ITEM)


def test_wildcards_match_full_path():
    assert _match_filter("test_*.py/*", ITEM)
    assert _match_filter("*/Test?ogout/*", ITEM)
    assert _match_filter("test_logout_??", ITEM)
    assert not _match_filter("test_login_??", ITEM)


def test_name_scope():
    assert _match_filter("name:logout", ITEM)
    assert _match_filter("name:test_logout_??", ITEM)
    assert not _match_filter("name:test_login.py", ITEM)


def test_set_scope():
    assert _match_filter("set:TestLogout", ITEM)
    assert _match_filter("set:test_*.py", ITEM)
    assert not _match_filter("set:TestLogin", ITEM)


def test_desc_scope():
    assert _match_filter("desc:会话", ITEM)
    assert _match_filter("desc:*登录*", ITEM)
    assert not _match_filter("desc:超时", ITEM)


def test_tag_scope_with_wildcard():
    assert _match_filter("tag:smoke", ITEM)
    assert _match_filter("@P0", ITEM)
    assert _match_filter("tag:s*", ITEM)
    assert _match_filter("tag:?0", ITEM)
    assert not _match_filter("tag:perf", ITEM)


def test_dimensions_combine_with_and():
    assert _match_filter("name:logout desc:会话 tag:smoke", ITEM)
    assert _match_filter("set:TestLogout tag:P0", ITEM)
    assert not _match_filter("name:logout desc:超时", ITEM)
    assert not _match_filter("name:login set:TestLogout", ITEM)


def test_plain_term_searches_all_fields_by_default():
    assert _match_filter("会话", ITEM)
    assert _match_filter("smoke", ITEM)
    assert _match_filter("TestLogout", ITEM)
    assert _match_filter("test_login.py", ITEM)
    assert not _match_filter("signup", ITEM)


def test_negation_terms_exclude_matches():
    assert _match_filter("logout -smoke", ITEM) is False
    assert _match_filter("logout -perf", ITEM) is True
    assert _match_filter("-tag:perf logout", ITEM) is True
    assert _match_filter("logout -name:logout", ITEM) is False


def test_selected_case_items_keeps_order_and_unknown_keys():
    items = [ITEM, ITEM2]
    result = _selected_case_items(items, [ITEM2.key, ITEM.key, "old/test_gone"])
    assert [item.key for item in result] == [ITEM2.key, ITEM.key, "old/test_gone"]
    assert result[2].name == "test_gone"
    assert result[2].sets == "old"


def test_set_dropdown_includes_child_sets():
    assert _match_set("", "test_a.py/TestCls")  # 全部集合
    assert _match_set("test_a.py", "test_a.py")  # 本集合
    assert _match_set("test_a.py", "test_a.py/TestCls")  # 子集合自动包含
    assert not _match_set("test_a.py/TestCls", "test_a.py")  # 反向不包含
    assert not _match_set("test_a.py", "test_ab.py")  # 不做子串误匹配


def test_set_dropdown_wildcard():
    assert _match_set("test_*.py", "test_a.py/TestCls")
    assert _match_set("test_?.py", "suite/test_a.py")  # 通配符任意位置命中
    assert not _match_set("test_?.py", "other/a.py")


ITEM2 = CaseItem(
    key="test_pay.py/test_pay_ok",
    name="test_pay_ok",
    sets="test_pay.py",
    description="支付成功",
    tags=["perf"],
    set_paths=("test_pay.py",),
)


def test_tag_options_follow_other_filters():
    items = [ITEM, ITEM2]
    # 无筛选：全部标签可选
    visible, tags, _ = _filter_cases(items, {"case": "", "set": "", "desc": "", "tag": ""})
    assert len(visible) == 2
    assert set(tags) == {"smoke", "P0", "perf"}
    # 按描述筛选后，标签选项随之收缩
    visible, tags, _ = _filter_cases(items, {"case": "", "set": "", "desc": "会话", "tag": ""})
    assert [it.key for it in visible] == [ITEM.key]
    assert set(tags) == {"smoke", "P0"}
    # 按集合筛选后同理
    visible, tags, _ = _filter_cases(items, {"case": "", "set": "test_pay.py", "desc": "", "tag": ""})
    assert [it.key for it in visible] == [ITEM2.key]
    assert set(tags) == {"perf"}


def test_selected_tag_stays_in_options():
    items = [ITEM, ITEM2]
    # 已选标签在其它条件收缩后仍保留在选项里
    visible, tags, _ = _filter_cases(items, {"case": "", "set": "", "desc": "支付", "tag": "smoke"})
    assert visible == []
    assert "smoke" in tags
    # 标签与其它条件组合生效
    visible, tags, _ = _filter_cases(items, {"case": "", "set": "", "desc": "支付", "tag": "perf"})
    assert [it.key for it in visible] == [ITEM2.key]


def test_set_options_follow_other_filters():
    items = [ITEM, ITEM2]
    # 无筛选：所有集合节点可选（含祖先集合）
    _, _, sets = _filter_cases(items, {"case": "", "set": "", "desc": "", "tag": ""})
    assert set(sets) == {"test_login.py", "test_login.py/TestLogout", "test_pay.py"}
    # 按标签筛选后，集合选项收缩到命中用例的集合链
    _, _, sets = _filter_cases(items, {"case": "", "set": "", "desc": "", "tag": "perf"})
    assert set(sets) == {"test_pay.py"}
    # 按用例名筛选后同理
    _, _, sets = _filter_cases(items, {"case": "logout", "set": "", "desc": "", "tag": ""})
    assert set(sets) == {"test_login.py", "test_login.py/TestLogout"}


def test_selected_set_stays_in_options():
    items = [ITEM, ITEM2]
    # 已选集合在其它条件收缩后仍保留在选项里
    _, _, sets = _filter_cases(items, {"case": "", "set": "test_login.py", "desc": "支付", "tag": ""})
    assert "test_login.py" in sets
