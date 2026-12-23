"""执行参数编辑公共组件的测试：脚本自定义选项与 pytest 内置选项分开提供。"""

import flet as ft
import flet_shadcn_ui as shad

from models import ParamKind, ParamSource, PytestOption, TaskParam
from views.param_editor import make_option_param, option_add_row, param_row, params_editor
from views.ui_kit import CONTROL_HEIGHT


def _row(params, script_options, discovering=False):
    return option_add_row(
        params,
        script_options,
        discovering,
        cb={"option_add": lambda param: None},
    )


def test_option_add_row_separates_custom_and_builtin():
    script_options = [PytestOption(name="--nofarm", kind=ParamKind.FLAG, help="使用非Farm环境")]
    row = _row([], script_options)

    labels = [getattr(c.label, "value", c.label) for c in row.controls]
    assert labels == ["脚本自定义选项", "pytest 内置选项"]

    custom_dd, builtin_dd = row.controls
    assert [o.value for o in custom_dd.options] == ["--nofarm"]
    assert "--nofarm" not in [o.value for o in builtin_dd.options]
    assert "--html" in [o.value for o in builtin_dd.options]


def test_option_add_row_hides_already_added_options():
    params = [
        TaskParam(name="--nofarm", source=ParamSource.OPTION, kind=ParamKind.FLAG),
        TaskParam(name="--html", source=ParamSource.OPTION, kind=ParamKind.VALUE),
    ]
    script_options = [PytestOption(name="--nofarm", kind=ParamKind.FLAG)]
    custom_dd, builtin_dd = _row(params, script_options).controls

    assert custom_dd.options == []
    assert "--html" not in [o.value for o in builtin_dd.options]


def test_option_add_row_disables_custom_dropdown_without_options():
    custom_dd, _ = _row([], []).controls
    assert custom_dd.disabled is True

    custom_dd, _ = _row([], [], discovering=True).controls
    assert custom_dd.disabled is True
    assert "正在解析" in custom_dd.placeholder

    custom_dd, _ = _row([], None).controls
    assert custom_dd.disabled is True
    assert "未解析" in custom_dd.placeholder

    custom_dd, _ = _row([], [PytestOption(name="--x")]).controls
    assert custom_dd.disabled is False


def test_option_add_row_shows_discover_error():
    """解析失败时不静默置灰：展示失败原因，内置选项栏不受影响。"""
    col = option_add_row(
        [],
        [],
        discovering=False,
        cb={"option_add": lambda param: None},
        error="脚本 conftest.py 加载失败：ModuleNotFoundError: No module named 'paramiko'",
    )
    assert type(col).__name__ == "Column"
    row, hint = col.controls
    assert isinstance(hint, shad.Alert)
    assert hint.variant == shad.AlertVariant.DESTRUCTIVE
    assert "paramiko" in hint.description
    assert row.controls[0].disabled is True  # 自定义栏禁用并附带原因
    assert row.controls[1].disabled is not True  # 内置选项仍可选


def test_make_option_param_defaults():
    """--html 默认填报告路径模板；开关默认不勾选；choices 与选项定义独立。"""
    html = make_option_param(PytestOption(name="--html", kind=ParamKind.VALUE))
    assert html.source == ParamSource.OPTION
    assert html.value == r"Reports\{key}_{datetime}.html"

    flag = make_option_param(PytestOption(name="-v", kind=ParamKind.FLAG))
    assert flag.kind == ParamKind.FLAG
    assert flag.value == "false"

    option = PytestOption(name="--tb", kind=ParamKind.VALUE, choices=["auto", "long"])
    param = make_option_param(option)
    param.choices.append("x")
    assert option.choices == ["auto", "long"]


def test_param_row_uses_uniform_grid_columns():
    """各行控件按固定列宽网格排列；环境变量行以同宽占位补齐“形式”列。"""
    cb = {
        "param_change": lambda *a: None,
        "param_source": lambda *a: None,
        "param_kind": lambda *a: None,
        "param_flag": lambda *a: None,
        "param_change_dropdown": lambda *a: None,
        "param_remove": lambda *a: None,
    }
    rows = [
        param_row(0, TaskParam(name="ENV_A", source=ParamSource.ENV), cb),
        param_row(0, TaskParam(name="--x", source=ParamSource.OPTION), cb),
        param_row(0, TaskParam(name="-v", source=ParamSource.OPTION, kind=ParamKind.FLAG), cb),
    ]
    for row in rows:
        assert len(row.controls) == 5
        assert row.controls[0].width == 130  # 来源
        assert row.controls[1].width == 220  # 名称
        assert row.controls[2].width == 110  # 形式（选项为下拉、环境变量为同宽占位）
        assert row.controls[4].width == 40  # 删除
    assert isinstance(rows[0].controls[2], ft.Container)  # 环境变量行的“形式”占位
    assert rows[2].controls[3].expand is True  # 开关行的勾选占满值列


def test_param_row_aligns_unlabeled_controls_with_fields():
    """同一行底部对齐：复选框、形式占位、删除按钮都与输入框字段等高居中。"""
    cb = {
        "param_change": lambda *a: None,
        "param_source": lambda *a: None,
        "param_kind": lambda *a: None,
        "param_flag": lambda *a: None,
        "param_change_dropdown": lambda *a: None,
        "param_remove": lambda *a: None,
    }
    flag_row = param_row(
        0,
        TaskParam(name="-v", source=ParamSource.OPTION, kind=ParamKind.FLAG),
        cb,
    )
    env_row = param_row(0, TaskParam(name="ENV_A", source=ParamSource.ENV), cb)

    assert flag_row.vertical_alignment == ft.CrossAxisAlignment.END
    assert flag_row.controls[3].height == CONTROL_HEIGHT
    assert flag_row.controls[3].alignment == ft.Alignment.CENTER_LEFT
    assert flag_row.controls[4].height == CONTROL_HEIGHT
    assert flag_row.controls[4].alignment == ft.Alignment.CENTER
    assert env_row.controls[2].height == CONTROL_HEIGHT


def test_params_editor_layout_for_canoe_and_pytest():
    cb = {"param_add": lambda e: None, "option_add": lambda p: None}
    canoe = params_editor([], cb, script_path="D:/demo/x.cfg")
    assert len(canoe) == 1  # CANoe 仅保留“添加环境变量”按钮行

    controls = params_editor(
        [TaskParam(name="ENV_A", value="1")],
        cb,
        script_path="D:/demo/tests",
        script_options=[PytestOption(name="--x")],
        extra_buttons=[ft.Text("extra")],
    )
    assert len(controls) == 3  # 选项添加行 + 参数行 + 按钮行
    assert len(controls[-1].controls) == 2  # 添加环境变量 + 扩展按钮
