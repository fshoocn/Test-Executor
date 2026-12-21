"""用例筛选纯逻辑：用例树摊平、多维筛选（子串/通配符/分面选项）。"""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from pathlib import Path

from models import CaseSet
from services.scripts import script_importers


@dataclass
class CaseItem:
    """一条用例在筛选视图中的数据。"""

    key: str  # "文件/类/用例名"
    name: str  # 用例名
    sets: str  # 所属测试集合路径，如 "test_login.py/TestLogout"
    description: str  # 测试描述
    tags: list[str]  # 标签
    set_paths: tuple[str, ...] = ()  # 所属各级测试集合路径（含祖先，自根至叶）


def iter_cases(
    cases, prefix: str = "", set_path: str = "", set_chain: tuple[str, ...] = ()
) -> list[CaseItem]:
    """把脚本的用例树摊平为筛选视图数据列表。"""
    items: list[CaseItem] = []
    for case in cases:
        if isinstance(case, CaseSet):
            title = case.title or case.name
            path = f"{set_path}/{title}" if set_path else title
            items.extend(
                iter_cases(
                    case.cases,
                    prefix=f"{prefix}{title}/",
                    set_path=path,
                    set_chain=(*set_chain, path),
                )
            )
        else:
            items.append(
                CaseItem(
                    key=f"{prefix}{case.name}",
                    name=case.name,
                    sets=set_path,
                    description=case.description,
                    tags=list(case.tags),
                    set_paths=tuple(set_chain),
                )
            )
    return items


def term_match(pattern: str, text: str) -> bool:
    """通用匹配：含 ``*``/``?`` 时按通配符（自动包裹 ``*``），否则不区分大小写子串匹配。"""
    pattern = (pattern or "").lower()
    if not pattern:
        return True
    text = (text or "").lower()
    if "*" in pattern or "?" in pattern:
        return fnmatch.fnmatchcase(text, f"*{pattern}*")
    return pattern in text


def match_tags(pattern: str, tags: list[str]) -> bool:
    """标签匹配：含 ``*``/``?`` 时按通配符，否则子串匹配。"""
    pattern = (pattern or "").lower()
    if not pattern:
        return True
    if "*" in pattern or "?" in pattern:
        return any(fnmatch.fnmatchcase(t.lower(), pattern) for t in tags)
    return any(pattern in t.lower() for t in tags)


def match_set(set_filter: str, item_sets: str) -> bool:
    """测试集合下拉筛选：精确命中所选集合，且自动包含其子集合（层级包含）。

    含 ``*``/``?`` 时退化为通配符匹配。
    """
    pattern = (set_filter or "").lower()
    if not pattern:
        return True
    text = (item_sets or "").lower()
    if "*" in pattern or "?" in pattern:
        return fnmatch.fnmatchcase(text, f"*{pattern}*")
    return text == pattern or text.startswith(pattern + "/")


def match_filter(query: str, item: CaseItem) -> bool:
    """用例搜索/筛选：空格分隔多个条件，条件之间是“与”关系，可自由组合。

    - 普通关键字：同时匹配用例全路径、用例名、测试集合、描述与标签；
    - ``name:xxx``：按用例名过滤；
    - ``set:xxx``：按测试集合（文件/类）过滤；
    - ``desc:xxx``：按测试描述过滤；
    - ``tag:xxx`` / ``@xxx``：按标签过滤；
    - 任一条件以 ``-`` 开头表示排除（如 ``-slow``、``-tag:perf``）。

    所有条件都支持 ``*``/``?`` 通配符（如 ``set:test_*.py``、``desc:*登录*``），
    不含通配符时不区分大小写子串匹配。
    """
    terms = (query or "").split()
    if not terms:
        return True
    for raw_term in terms:
        negate = raw_term.startswith("-") and len(raw_term) > 1
        term = raw_term[1:] if negate else raw_term
        lower = term.lower()
        if lower.startswith("tag:"):
            ok = match_tags(lower[4:], item.tags)
        elif lower.startswith("@") and len(lower) > 1:
            ok = match_tags(lower[1:], item.tags)
        elif lower.startswith("name:"):
            ok = term_match(lower[5:], item.name)
        elif lower.startswith("set:"):
            ok = term_match(lower[4:], item.sets)
        elif lower.startswith("desc:"):
            ok = term_match(lower[5:], item.description)
        else:
            ok = (
                term_match(lower, item.key)
                or term_match(lower, item.name)
                or term_match(lower, item.sets)
                or term_match(lower, item.description)
                or match_tags(lower, item.tags)
            )
        if negate:
            ok = not ok
        if not ok:
            return False
    return True


def selected_case_items(
    case_items: list[CaseItem], selected_keys: list[str]
) -> list[CaseItem]:
    """按已选 key 顺序返回用例项；脚本中已不存在的历史 key 也保留占位项。"""
    by_key = {item.key: item for item in case_items}
    result: list[CaseItem] = []
    for key in dict.fromkeys(selected_keys):
        item = by_key.get(key)
        if item is None:
            sets = key.rsplit("/", 1)[0] if "/" in key else ""
            item = CaseItem(
                key=key,
                name=key.rsplit("/", 1)[-1],
                sets=sets,
                description="",
                tags=[],
                set_paths=(sets,) if sets else (),
            )
        result.append(item)
    return result


def filter_cases(
    case_items: list[CaseItem], filters: dict
) -> tuple[list[CaseItem], list[str], list[str]]:
    """应用筛选条件，返回（可见用例, 标签选项, 集合选项）。

    标签/集合选项按分面搜索语义：分别基于除自身外其他条件（用例名/集合/
    描述/标签）的命中结果实时更新，并保留当前已选中的值以免下拉框丢失选择。
    集合选项包含命中用例所属的各级祖先集合。
    """
    case_q = filters.get("case", "")
    set_f = filters.get("set", "")
    desc_q = filters.get("desc", "")
    tag = filters.get("tag", "")

    def base_for(exclude: str) -> list[CaseItem]:
        return [
            it
            for it in case_items
            if (exclude == "case" or match_filter(case_q, it))
            and (exclude == "set" or match_set(set_f, it.sets))
            and (exclude == "desc" or term_match(desc_q, it.description))
            and (exclude == "tag" or not tag or tag in it.tags)
        ]

    visible = base_for("")

    tags = sorted({t for it in base_for("tag") for t in it.tags})
    if tag and tag not in tags:
        tags.append(tag)
        tags.sort()

    set_options: set[str] = set()
    for it in base_for("set"):
        set_options.update(it.set_paths or ((it.sets,) if it.sets else ()))
    if set_f:
        set_options.add(set_f)

    return visible, tags, sorted(set_options)


def is_canoe_script(script_path: str) -> bool:
    """脚本路径是否为 CANoe 工程（由 CANoe 导入器的扩展名判定）。"""
    canoe = script_importers.find("canoe")
    return canoe is not None and Path(script_path).suffix.lower().removeprefix(".") in canoe.extensions
