"""页面公共 UI 件：按钮、提示对话框、共用下拉选项。"""

import flet as ft

from models import ParamKind

KIND_OPTIONS = [
    ft.dropdown.Option(key=ParamKind.CONSTANT.value, text="常量"),
    ft.dropdown.Option(key=ParamKind.VARIABLE.value, text="变量"),
]


def btn(label, on_click, primary=False, disabled=False, color=None):
    """统一风格的操作按钮。"""
    return ft.Container(
        content=ft.Text(
            label,
            color=color or (ft.Colors.WHITE if primary else ft.Colors.BLUE),
        ),
        bgcolor=ft.Colors.BLUE if primary else ft.Colors.with_opacity(0.08, ft.Colors.BLUE),
        padding=10,
        border_radius=8,
        ink=True,
        disabled=disabled,
        on_click=on_click,
    )


def show_message(message: str, title: str = "提示") -> None:
    """弹出模态提示对话框。"""

    def close_dialog(e):
        ft.context.page.pop_dialog()

    ft.context.page.show_dialog(
        ft.AlertDialog(
            modal=True,
            title=ft.Text(title),
            content=ft.Text(message),
            actions=[
                ft.Container(
                    content=ft.Text("知道了"),
                    padding=10,
                    border_radius=8,
                    ink=True,
                    on_click=close_dialog,
                ),
            ],
        )
    )
