"""任务页执行参数选项添加行的测试：自定义与内置选项分开提供。"""

import flet_shadcn_ui as shad

from models import ParamKind, ParamSource, PytestOption, Task, TaskParam
from views.task_view import _option_add_row


def _row(draft, discovered, discovering=False):
    return _option_add_row(
        draft,
        discovered,
        discovering,
        cb={"option_add": lambda e: None},
    )


def test_option_add_row_separates_custom_and_builtin():
    draft = Task(name="t", params=[])
    discovered = [PytestOption(name="--nofarm", kind=ParamKind.FLAG, help="使用非Farm环境")]
    row = _row(draft, discovered)

    labels = [getattr(c.label, "value", c.label) for c in row.controls]
    assert labels == ["脚本自定义选项", "pytest 内置选项"]

    custom_dd, builtin_dd = row.controls
    assert [o.value for o in custom_dd.options] == ["--nofarm"]
    assert "--nofarm" not in [o.value for o in builtin_dd.options]
    assert "--html" in [o.value for o in builtin_dd.options]


def test_option_add_row_hides_already_added_options():
    draft = Task(
        name="t",
        params=[
            TaskParam(name="--nofarm", source=ParamSource.OPTION, kind=ParamKind.FLAG),
            TaskParam(name="--html", source=ParamSource.OPTION, kind=ParamKind.VALUE),
        ],
    )
    discovered = [PytestOption(name="--nofarm", kind=ParamKind.FLAG)]
    custom_dd, builtin_dd = _row(draft, discovered).controls

    assert custom_dd.options == []
    assert "--html" not in [o.value for o in builtin_dd.options]


def test_option_add_row_disables_custom_dropdown_without_options():
    draft = Task(name="t", params=[])
    custom_dd, _ = _row(draft, []).controls
    assert custom_dd.disabled is True

    custom_dd, _ = _row(draft, [], discovering=True).controls
    assert custom_dd.disabled is True
    assert "正在解析" in custom_dd.placeholder

    custom_dd, _ = _row(draft, [PytestOption(name="--x")]).controls
    assert custom_dd.disabled is False


def test_option_add_row_shows_discover_error():
    """解析失败时不静默置灰：展示失败原因，内置选项栏不受影响。"""
    draft = Task(name="t", params=[])
    col = _option_add_row(
        draft,
        [],
        discovering=False,
        cb={"option_add": lambda e: None},
        error="脚本 conftest.py 加载失败：ModuleNotFoundError: No module named 'paramiko'",
    )
    assert type(col).__name__ == "Column"
    row, hint = col.controls
    assert isinstance(hint, shad.Alert)
    assert hint.variant == shad.AlertVariant.DESTRUCTIVE
    assert "paramiko" in hint.description
    assert row.controls[0].disabled is True  # 自定义栏禁用并附带原因
    assert row.controls[1].disabled is not True  # 内置选项仍可选
