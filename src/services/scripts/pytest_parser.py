"""解析 pytest 测试文件夹：提取测试用例信息。

纯静态分析（ast），不导入被测代码，不会执行任何测试。
"""

from __future__ import annotations

import ast
from pathlib import Path

from models import CaseSet, Script, SingleCase
from models.case import count_cases
from services.common import app_log

logger = app_log.get_logger(__name__)

# pytest 内置标记/装饰器，不当作业务标签
_BUILTIN_MARKS = {
    "fixture", "parametrize", "skip", "skipif", "xfail",
    "usefixtures", "filterwarnings", "raises", "warns", "approx",
    "staticmethod", "classmethod", "property",
}

_TEST_FILE_PREFIX = "test_"
_TEST_FILE_SUFFIX = "_test.py"


def _is_test_file(path: Path) -> bool:
    name = path.name
    return name.startswith(_TEST_FILE_PREFIX) or name.endswith(_TEST_FILE_SUFFIX)


def _qualname(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _qualname(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return ""


def _tags_of(decorators: list[ast.expr]) -> list[str]:
    """提取 @pytest.mark.X / @mark.X / @X 形式的业务标签。"""
    tags: list[str] = []
    for dec in decorators:
        target = dec.func if isinstance(dec, ast.Call) else dec
        qname = _qualname(target)
        if qname.startswith("pytest.mark."):
            tag = qname[len("pytest.mark."):]
        elif qname.startswith("mark."):
            tag = qname[len("mark."):]
        elif "." not in qname:
            tag = qname
        else:
            continue
        if tag and tag not in _BUILTIN_MARKS and tag not in tags:
            tags.append(tag)
    return tags


def _case_from(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> SingleCase:
    doc = ast.get_docstring(fn) or ""
    return SingleCase(
        name=fn.name,
        description=doc.strip(),
        tags=_tags_of(fn.decorator_list),
    )


def _parse_test_file(path: Path, root: Path) -> CaseSet:
    """解析单个测试文件：每个文件一个 CaseSet，``Test*`` 类内用例
    归入以类名为标题的子 CaseSet，形成 文件 → 类 → 用例 的层级。"""
    case_set = CaseSet(title=path.relative_to(root).as_posix())
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (SyntaxError, OSError) as ex:
        logger.warning("解析测试文件失败：%s（%s: %s）", path, type(ex).__name__, ex)
        case_set.description = f"解析失败: {ex}"
        return case_set

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith(_TEST_FILE_PREFIX):
                case_set.cases.append(_case_from(node))
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            class_set = CaseSet(
                title=node.name,
                description=(ast.get_docstring(node) or "").strip(),
            )
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if item.name.startswith(_TEST_FILE_PREFIX):
                        class_set.cases.append(_case_from(item))
            if class_set.cases:
                case_set.cases.append(class_set)
    return case_set


def parse_pytest_folder(folder: Path | str) -> Script:
    """解析文件夹下所有 pytest 测试用例，返回 Script 实体。

    - 递归查找 ``test_*.py`` / ``*_test.py``（pytest 默认发现规则），
      跳过不含任何用例的文件；
    - 每个文件对应一个 :class:`CaseSet`（标题为相对路径）；
    - ``Test*`` 类对应以类名为标题的子 :class:`CaseSet`，形成
      文件 → 类 → 用例 的层级；
    - 每个 ``test_*`` 函数 / 方法对应一条 :class:`SingleCase`
      （名字、docstring 描述、marker 标签）；
    - 测试结果一律初始化为 ``TestResult.NOT_RUN``。
    """
    folder = Path(folder)
    script = Script(name=folder.name, path=folder, description="pytest 测试用例")
    logger.info("开始解析 pytest 脚本文件夹：%s", folder)
    if not folder.is_dir():
        logger.error("脚本文件夹不存在或不是目录：%s", folder)
        return script
    scanned = 0
    for file in sorted(folder.rglob("*.py")):
        if any(part.startswith(".") or part == "__pycache__" for part in file.parts):
            continue
        if not _is_test_file(file):
            continue
        scanned += 1
        case_set = _parse_test_file(file, folder)
        # 屏蔽没有任何用例的文件
        if case_set.cases:
            script.cases.append(case_set)
            logger.info("解析 %s：%d 条用例", case_set.title, count_cases(case_set.cases))
        else:
            logger.info("忽略 %s：未找到 test_ 开头的用例", file)
    total = sum(count_cases(cs.cases) for cs in script.cases)
    if scanned == 0:
        logger.warning("未找到测试文件（test_*.py / *_test.py）：%s", folder)
    logger.info(
        "解析完成：扫描 %d 个测试文件，纳入 %d 个，共 %d 条用例",
        scanned, len(script.cases), total,
    )
    return script
