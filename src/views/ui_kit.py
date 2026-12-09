"""页面公共 UI 件：按钮、提示/确认对话框、必填校验提示、共用下拉选项。"""

import flet as ft

from models import ParamKind, ParamSource

SOURCE_OPTIONS = [
    ft.dropdown.Option(key=ParamSource.ENV.value, text="环境变量"),
    ft.dropdown.Option(key=ParamSource.OPTION.value, text="pytest 选项"),
]

PARAM_KIND_OPTIONS = [
    ft.dropdown.Option(key=ParamKind.VALUE.value, text="键值"),
    ft.dropdown.Option(key=ParamKind.FLAG.value, text="开关"),
]

# 必填项未填写时的统一错误提示
REQUIRED = "必填项不能为空"


def page_title(text: str, expand: bool = False) -> ft.Text:
    """统一的页面大标题；``expand=True`` 用于标题行内占位（右侧放操作按钮）。"""
    return ft.Text(text, size=28, weight=ft.FontWeight.BOLD, expand=expand)


def section_title(text: str) -> ft.Text:
    """统一的表单分节标题。"""
    return ft.Text(text, size=16, weight=ft.FontWeight.BOLD)


def empty_hint(text: str) -> ft.Text:
    """统一的空状态提示文案。"""
    return ft.Text(text, color=ft.Colors.GREY)


def required_error(value: str, show_errors: bool, message: str = REQUIRED) -> str | None:
    """必填校验：需要提示且值为空时返回错误文案（挂到控件 error / error_text）。

    ``show_errors`` 由页面在保存校验失败后置位，避免表单一打开就满屏红字；
    用户继续输入后错误随值非空自动消失。
    """
    return message if show_errors and not (value or "").strip() else None


def btn(label, on_click, primary=False, disabled=False, color=None):
    """统一风格的操作按钮。"""
    if disabled:
        text_color, bg = ft.Colors.GREY, ft.Colors.with_opacity(0.05, ft.Colors.GREY)
    else:
        text_color = color or (ft.Colors.WHITE if primary else ft.Colors.BLUE)
        bg = ft.Colors.BLUE if primary else ft.Colors.with_opacity(0.08, ft.Colors.BLUE)
    return ft.Container(
        content=ft.Text(label, color=text_color),
        bgcolor=bg,
        padding=10,
        border_radius=8,
        ink=True,
        disabled=disabled,
        on_click=on_click,
    )


def _dialog_body(message: str) -> ft.Container:
    """对话框正文：定宽自动换行，长文本可滚动、可复制。"""
    return ft.Container(
        content=ft.Column(
            [ft.Text(message, selectable=True)],
            scroll=ft.ScrollMode.AUTO,
            tight=True,
        ),
        width=420,
    )


def show_message(message: str, title: str = "提示") -> None:
    """弹出模态提示对话框。"""

    def close_dialog(e):
        ft.context.page.pop_dialog()

    ft.context.page.show_dialog(
        ft.AlertDialog(
            modal=True,
            title=ft.Text(title),
            content=_dialog_body(message),
            actions=[btn("知道了", close_dialog)],
        )
    )


def confirm_dialog(
    message: str, on_confirm, title: str = "确认操作", confirm_label: str = "删除"
) -> None:
    """统一的确认对话框：取消 / 确认（红色），确认后执行 ``on_confirm()``。"""

    def close_dialog(e):
        ft.context.page.pop_dialog()

    def do_confirm(e):
        ft.context.page.pop_dialog()
        on_confirm()

    ft.context.page.show_dialog(
        ft.AlertDialog(
            modal=True,
            title=ft.Text(title),
            content=_dialog_body(message),
            actions=[
                btn("取消", close_dialog),
                btn(confirm_label, do_confirm, color=ft.Colors.RED),
            ],
        )
    )
