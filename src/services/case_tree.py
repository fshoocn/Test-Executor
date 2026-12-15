"""用例树纯逻辑：分组键、展开状态键迁移。"""

from __future__ import annotations

from models import Case, CaseSet


def count_cases(cases: list[Case]) -> int:
    total = 0
    for case in cases:
        if isinstance(case, CaseSet):
            total += count_cases(case.cases)
        else:
            total += 1
    return total


def group_keys(cases: list[Case], prefix: str = "") -> list[str]:
    """返回树中所有 CaseSet 的行键，用于默认展开完整层级。"""
    keys: list[str] = []
    for i, case in enumerate(cases):
        if isinstance(case, CaseSet):
            key = f"{prefix}{i}"
            keys.append(key)
            keys.extend(group_keys(case.cases, f"{key}."))
    return keys


def shift_script_keys(keys: list[str], deleted: int) -> list[str]:
    """删除脚本后迁移以脚本索引开头的状态键：去掉已删脚本的键，
    索引大于 ``deleted`` 的整体左移一位。支持 ``script-N``（手风琴展开）
    和 ``N/sub``（用例表格分组展开）两种键格式。"""
    result: list[str] = []
    for key in keys:
        if key.startswith("script-"):
            index, rest = int(key[len("script-"):]), None
        else:
            head, _, rest = key.partition("/")
            index = int(head)
        if index == deleted:
            continue
        if index > deleted:
            index -= 1
        result.append(f"script-{index}" if rest is None else f"{index}/{rest}")
    return result
