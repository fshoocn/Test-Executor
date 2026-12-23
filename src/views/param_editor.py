"""执行参数编辑组件（任务默认值与脚本预设参数模板共用）。

提供与任务编辑页一致的三类参数入口：脚本自定义选项（conftest 的
``pytest_addoption`` 声明）、pytest 内置选项、环境变量；下方为参数行列表。
"""

from __future__ import annotations

from dataclasses import replace

import flet as ft
import flet_shadcn_ui as shad

from models import ParamKind, ParamSource, PytestOption, TaskParam
from services.scripts import pytest_options
from services.scripts.case_filter import is_canoe_script
from views.ui_kit import (
    PARAM_KIND_OPTIONS,
    SOURCE_OPTIONS,
    Checkbox,
    Input,
    Select,
    btn,
)

SOURCE_LABELS = {ParamSource.ENV: "环境变量", ParamSource.OPTION: "pytest 选项"}


def normalized_param(p: TaskParam) -> TaskParam:
    """按来源/形式规整默认值：开关只保留 true/false，键值不保留开关值。"""
    is_flag = p.source == ParamSource.OPTION and p.kind == ParamKind.FLAG
    if is_flag:
        return replace(p, value="true" if p.value.strip().lower() == "true" else "false")
    if p.value.strip().lower() in ("true", "false"):
        return replace(p, value="")
    return p


def param_summary(p: TaskParam) -> str:
    if p.source == ParamSource.OPTION and p.kind == ParamKind.FLAG:
        return f"{p.name}[{SOURCE_LABELS[p.source]}·开关]"
    return f"{p.name}[{SOURCE_LABELS[p.source]}]"


# 参数行列宽（逻辑像素）：各列固定宽，行行对齐成网格；值列自适应拉宽
_COL_SOURCE_WIDTH = 130
_COL_NAME_WIDTH = 220
_COL_KIND_WIDTH = 110
_COL_DELETE_WIDTH = 40


def param_row(i, p: TaskParam, cb):
    """单个执行参数的编辑行（固定列宽网格，各行控件上下对齐）；``cb`` 提供
    param_change/param_source/param_kind/param_flag/param_change_dropdown/
    param_remove 回调。"""
    is_option = p.source == ParamSource.OPTION
    is_flag = is_option and p.kind == ParamKind.FLAG
    controls: list[ft.Control] = [
        Select(
            label="来源",
            value=p.source.value,
            options=SOURCE_OPTIONS,
            width=_COL_SOURCE_WIDTH,
            on_change=lambda e, i=i: cb["param_source"](i, e),
        ),
        Input(
            label="名称",
            value=p.name,
            width=_COL_NAME_WIDTH,
            placeholder="--option-name" if is_option else "ENV_NAME",
            on_change=lambda e, i=i: cb["param_change"](i, "name", e),
        ),
    ]
    # 形式列：选项为键值/开关下拉；环境变量恒为键值，用同宽占位保持网格对齐
    if is_option:
        controls.append(
            Select(
                label="形式",
                value=p.kind.value,
                options=PARAM_KIND_OPTIONS,
                width=_COL_KIND_WIDTH,
                on_change=lambda e, i=i: cb["param_kind"](i, e),
            )
        )
    else:
        controls.append(ft.Container(width=_COL_KIND_WIDTH))
    if is_flag:
        controls.append(
            ft.Container(
                expand=True,
                alignment=ft.Alignment.CENTER_LEFT,
                content=Checkbox(
                    label="默认勾选",
                    value=p.value.strip().lower() == "true",
                    on_change=lambda e, i=i: cb["param_flag"](i, e),
                ),
            )
        )
    elif p.choices:
        controls.append(
            Select(
                label="默认值",
                value=p.value if p.value in p.choices else None,
                options=[shad.SelectOption(value=c, text=c) for c in p.choices],
                expand=True,
                on_change=lambda e, i=i: cb["param_change_dropdown"](i, e),
            )
        )
    else:
        controls.append(
            Input(
                label="默认值",
                value=p.value,
                expand=True,
                placeholder="计划中可覆盖；支持 {date}/{time}/{datetime}/%Y%m%d_%H%M%S",
                on_change=lambda e, i=i: cb["param_change"](i, "value", e),
            )
        )
    controls.append(
        ft.Container(
            width=_COL_DELETE_WIDTH,
            alignment=ft.Alignment.CENTER,
            content=shad.IconButton(
                icon=shad.LucideIcons.TRASH_2,
                variant=shad.ButtonVariant.GHOST,
                color=ft.Colors.RED,
                tooltip="删除参数",
                on_click=lambda e, i=i: cb["param_remove"](i),
            ),
        )
    )
    return ft.Row(
        controls,
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )


def make_option_param(option: PytestOption) -> TaskParam:
    """由 pytest 选项构建参数：``--html`` 默认填报告路径模板，开关默认不勾选。"""
    is_flag = option.kind == ParamKind.FLAG
    return TaskParam(
        name=option.name,
        source=ParamSource.OPTION,
        kind=option.kind,
        value=(
            "false"
            if is_flag
            else r"Reports\{key}_{datetime}.html"
            if option.name == "--html"
            else ""
        ),
        choices=list(option.choices),
    )


def option_add_row(params, script_options, discovering, cb, error=""):
    """脚本自定义选项与 pytest 内置选项分开提供：选择后加入参数（``cb["option_add"]``
    收到构建好的 :class:`TaskParam`）。

    ``error`` 为脚本自定义选项解析失败原因：展示提示并禁用该栏（不静默
    显示为空选项），pytest 内置选项不受影响。
    """
    added = {p.name for p in params if p.source == ParamSource.OPTION}
    custom, builtin = pytest_options.grouped_options(script_options)

    def _items(options):
        return [
            shad.SelectOption(
                value=o.name,
                text=f"{o.name}  {o.help}".strip()[:80],
            )
            for o in options
            if o.name not in added
        ]

    def on_pick(e):
        name = e.control.value
        option = next((o for o in custom + builtin if o.name == name), None)
        if option is not None:
            cb["option_add"](make_option_param(option))

    if discovering:
        custom_hint = "正在解析脚本自定义选项…"
    elif error:
        custom_hint = "自定义选项解析失败（原因见下方提示）"
    elif script_options is None:
        custom_hint = "自定义选项未解析（重新解析脚本可补全）"
    elif not custom:
        custom_hint = "脚本无自定义选项（conftest 未声明 pytest_addoption）"
    else:
        custom_hint = "来自脚本 conftest 的 pytest_addoption 声明"
    row = ft.Row(
        [
            Select(
                label="脚本自定义选项",
                options=_items(custom),
                placeholder=custom_hint,
                disabled=discovering or bool(error) or not custom,
                expand=True,
                on_change=on_pick,
            ),
            Select(
                label="pytest 内置选项",
                options=_items(builtin),
                placeholder="pytest 原生/常用内置选项",
                expand=True,
                on_change=on_pick,
            ),
        ],
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )
    if not error:
        return row
    return ft.Column(
        [
            row,
            shad.Alert(
                variant=shad.AlertVariant.DESTRUCTIVE,
                title="脚本自定义选项解析失败",
                description=error,
                icon=shad.LucideIcons.CIRCLE_ALERT,
            ),
        ],
        spacing=4,
    )


def params_editor(
    params: list[TaskParam],
    cb: dict,
    *,
    script_path: str | None = None,
    script_options: list[PytestOption] | None = None,
    discovering: bool = False,
    discover_error: str = "",
    extra_buttons: list | None = None,
) -> list[ft.Control]:
    """执行参数编辑区：选项添加行 + 参数行 + 添加按钮。

    CANoe 脚本不显示选项添加行（仅环境变量）；``extra_buttons`` 追加调用方
    自己的按钮（如任务表单的“应用脚本模板”）。
    """
    controls: list[ft.Control] = []
    if not is_canoe_script(script_path):
        controls.append(
            option_add_row(params, script_options, discovering, cb, discover_error)
        )
    controls.extend(param_row(i, p, cb) for i, p in enumerate(params))
    controls.append(
        ft.Row(
            [btn("添加环境变量", cb["param_add"]), *(extra_buttons or [])],
            spacing=10,
        )
    )
    return controls
