"""页面公共 UI 件：按钮、提示/确认对话框、必填校验提示、共用下拉选项。"""

import unicodedata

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


def _text_display_width(text: str) -> int:
    """估算文本显示宽度：全角/中文按 2 个字符宽计。"""
    return sum(
        2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        for ch in str(text)
    )


def estimate_dialog_width(
    texts,
    *,
    min_width: int = 380,
    max_width: int = 720,
    char_width: float = 8.0,
    extra_width: float = 140,
) -> int:
    """根据内容文本最长显示宽度估算对话框内容区宽度。"""
    longest = max((_text_display_width(text) for text in texts), default=0)
    return int(max(min_width, min(max_width, longest * char_width + extra_width)))


def fit_dialog_size(
    *,
    desired_width: float,
    desired_height: float,
    window_width: float | None,
    window_height: float | None,
    min_width: int = 300,
    min_height: int = 140,
    horizontal_margin: int = 48,
    vertical_margin: int = 24,
    chrome_height: int = 170,
) -> tuple[int, int]:
    """按内容期望尺寸与窗口可用空间计算对话框内容区尺寸。

    - 内容期望尺寸未超过窗口上限时按内容尺寸显示；
    - 超过时按窗口尺寸钳制（预留对话框标题/操作按钮的 ``chrome_height``）；
    - 窗口宽高缺失时回退 1024×768。
    """
    width = float(window_width) if window_width and window_width > 0 else 1024.0
    height = float(window_height) if window_height and window_height > 0 else 768.0
    max_width = max(min_width, width - 2 * horizontal_margin)
    max_height = max(min_height, height - 2 * vertical_margin - chrome_height)
    return int(min(desired_width, max_width)), int(min(desired_height, max_height))


def bind_page_resize(page, callback):
    """临时监听窗口尺寸变化，返回解绑函数；保留并继续调用原有 on_resize。"""
    previous = getattr(page, "on_resize", None)

    def handler(event=None):
        callback(event)
        if callable(previous):
            try:
                previous(event)
            except TypeError:
                previous()

    page.on_resize = handler

    def unbind():
        if getattr(page, "on_resize", None) is handler:
            page.on_resize = previous

    return unbind


def estimate_text_block_height(
    text: str,
    width: float,
    *,
    line_height: int = 20,
    unit_px: float = 7.5,
    vertical_padding: int = 8,
) -> int:
    """按文本显示宽度与可用行宽估算换行后的文本高度。"""
    usable_units = max(12, int(max(0.0, width - 12) / unit_px))
    lines = 0
    for raw_line in str(text).splitlines() or [""]:
        units = max(1, _text_display_width(raw_line))
        lines += max(1, (units + usable_units - 1) // usable_units)
    return max(line_height, lines * line_height + vertical_padding)


def fit_message_dialog_body_size(
    message: str,
    *,
    window_width: float | None,
    window_height: float | None,
) -> tuple[int, int]:
    """计算消息/确认对话框正文尺寸：按文本内容估算，并受窗口最大尺寸限制。"""
    desired_width = estimate_dialog_width(
        [message],
        min_width=320,
        max_width=520,
        extra_width=100,
    )
    width = fit_dialog_size(
        desired_width=desired_width,
        desired_height=40,
        window_width=window_width,
        window_height=window_height,
        min_width=260,
        min_height=40,
    )[0]
    desired_height = estimate_text_block_height(message, max(80, width - 12))
    _, height = fit_dialog_size(
        desired_width=width,
        desired_height=desired_height,
        window_width=window_width,
        window_height=window_height,
        min_width=260,
        min_height=40,
    )
    return width, height


def _show_adaptive_message_dialog(title: str, message: str, build_actions) -> None:
    """消息/确认对话框共用实现：内容驱动尺寸，并随窗口缩放更新。"""
    page = ft.context.page
    body = ft.Container(
        content=ft.Column(
            [ft.Text(message, selectable=True)],
            scroll=ft.ScrollMode.AUTO,
            tight=True,
        ),
    )

    def apply_size(event=None):
        window_width = getattr(event, "width", None) or getattr(page, "width", None)
        window_height = getattr(event, "height", None) or getattr(page, "height", None)
        width, height = fit_message_dialog_body_size(
            message,
            window_width=window_width,
            window_height=window_height,
        )
        body.width = width
        body.height = height

    unbind_resize = None

    def close_dialog(e=None):
        if unbind_resize is not None:
            unbind_resize()
        page.pop_dialog()

    def on_resize(event=None):
        apply_size(event)
        page.update()

    unbind_resize = bind_page_resize(page, on_resize)

    def dismiss(_=None):
        if unbind_resize is not None:
            unbind_resize()

    apply_size()
    page.show_dialog(
        ft.AlertDialog(
            modal=True,
            title=ft.Text(title),
            content=body,
            inset_padding=16,
            content_padding=20,
            title_padding=20,
            actions_padding=16,
            actions=build_actions(close_dialog),
            on_dismiss=dismiss,
        )
    )


def show_message(message: str, title: str = "提示") -> None:
    """弹出模态提示对话框。"""
    _show_adaptive_message_dialog(
        title,
        message,
        lambda close: [btn("知道了", close)],
    )


def confirm_dialog(
    message: str, on_confirm, title: str = "确认操作", confirm_label: str = "删除"
) -> None:
    """统一的确认对话框：取消 / 确认（红色），确认后执行 ``on_confirm()``。"""

    def build_actions(close):
        def do_confirm(e):
            close(e)
            on_confirm()

        return [
            btn("取消", close),
            btn(confirm_label, do_confirm, color=ft.Colors.RED),
        ]

    _show_adaptive_message_dialog(title, message, build_actions)
