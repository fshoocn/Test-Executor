"""页面公共 UI 件：按钮、提示/确认对话框、必填校验提示、共用下拉选项。

视觉控件统一基于 ``flet_shadcn_ui``：按钮使用 :class:`shadcn Button`；
对话框基于 :class:`ft.AlertDialog` 的 :class:`AdaptiveDialog` 子类扩展
（内容区自适应窗口、可选的拖拽调整宽高；shadcn Dialog 卡片宽度受限）。
"""

import unicodedata

import flet as ft
import flet_shadcn_ui as shad

from models import ParamKind, ParamSource
from services.common import ui_store

SOURCE_OPTIONS = [
    shad.SelectOption(value=ParamSource.ENV.value, text="环境变量"),
    shad.SelectOption(value=ParamSource.OPTION.value, text="pytest 选项"),
]

PARAM_KIND_OPTIONS = [
    shad.SelectOption(value=ParamKind.VALUE.value, text="键值"),
    shad.SelectOption(value=ParamKind.FLAG.value, text="开关"),
]

# 必填项未填写时的统一错误提示
REQUIRED = "必填项不能为空"

# 对话框内容区最小尺寸（拖拽调整宽高时的下限）
_MIN_DIALOG_WIDTH = 360
_MIN_DIALOG_HEIGHT = 180

# 同一行控件（输入框、下拉框、按钮等）的统一高度（含 1px 边框）
CONTROL_HEIGHT = 40

# Windows 自带的微软雅黑同时覆盖中英文字形，避免系统字体回退到不同字体造成同行文字粗细/大小不一
APP_FONT_FAMILY = "Microsoft YaHei"


def font_text(text, **kwargs) -> ft.Text:
    """使用统一应用字体的文本控件。"""
    kwargs.setdefault("font_family", APP_FONT_FAMILY)
    return ft.Text(str(text), **kwargs)


def page_title(text: str, expand: bool = False) -> ft.Text:
    """统一的页面大标题；``expand=True`` 用于标题行内占位（右侧放操作按钮）。"""
    return font_text(
        text,
        size=28,
        weight=ft.FontWeight.BOLD,
        expand=expand,
    )


def section_title(text: str) -> ft.Text:
    """统一的表单分节标题。"""
    return font_text(text, size=16, weight=ft.FontWeight.BOLD)


def empty_hint(text: str) -> ft.Text:
    """统一的空状态提示文案。"""
    return font_text(text, color=ft.Colors.GREY)


def required_error(value: str, show_errors: bool, message: str = REQUIRED) -> str | None:
    """必填校验：需要提示且值为空时返回错误文案（挂到控件 error / error_text）。

    ``show_errors`` 由页面在保存校验失败后置位，避免表单一打开就满屏红字；
    用户继续输入后错误随值非空自动消失。
    """
    return message if show_errors and not (value or "").strip() else None


def field_label(text, color=None) -> ft.Text:
    """统一表单字段标签字体（14px 常规字重），避免同行标签粗细/字号不一致。"""
    return font_text(
        text,
        size=14,
        weight=ft.FontWeight.W_400,
        color=color or ft.Colors.ON_SURFACE,
    )


def field_slot(
    content=None,
    *,
    width=None,
    expand=None,
    alignment=ft.Alignment.CENTER_LEFT,
) -> ft.Container:
    """把无标签控件（复选框、图标按钮、占位等）放进与输入框等高的容器。

    与带标签字段（标签在上、字段在下）同行时，行用 ``CrossAxisAlignment.END``
    底部对齐，容器内控件垂直居中，即可与字段区域居中对齐。
    """
    return ft.Container(
        content=content,
        width=width,
        height=CONTROL_HEIGHT,
        alignment=alignment,
        expand=expand,
    )


def _dropdown_option(option) -> ft.DropdownOption:
    """把 SelectOption 转为 Flet DropdownOption。"""
    if isinstance(option, dict):
        raw_value = option.get("value", option.get("key"))
        text = option.get("text")
    else:
        raw_value = getattr(option, "value", getattr(option, "key", None))
        text = getattr(option, "text", None)
    if raw_value is None:
        raw_value = text or ""
    if text is None:
        text = raw_value
    return ft.DropdownOption(key=str(raw_value), text=str(text))


class Select(ft.Column):
    """下拉选择框（与输入框一致的 1px 灰色细边框）。

    基于 Flet Dropdown 实现，避免 Shadcn Select 聚焦时的黑色外圈；
    保持与页面使用的下拉框接口一致（label/value/options/placeholder 等）。
    """

    def __init__(
        self,
        *,
        label=None,
        value=None,
        options=None,
        placeholder=None,
        error_text=None,
        on_change=None,
        data=None,
        expand=None,
        width=None,
        disabled=False,
        **kwargs,
    ):
        self._label = (
            field_label(label, ft.Colors.RED if error_text else None)
            if isinstance(label, str)
            else label
        )
        self._options = list(options or [])
        self._placeholder = placeholder
        self._error_text = error_text
        self._on_change = on_change
        self._disabled = disabled
        normal_border = ft.Colors.RED if error_text else ft.Colors.GREY_300
        focused_border = ft.Colors.RED if error_text else ft.Colors.GREY_500
        self._field = ft.Dropdown(
            value=value,
            options=[_dropdown_option(option) for option in self._options],
            width=width,
            expand=expand if expand else None,
            hint_text=str(placeholder) if placeholder is not None else None,
            hint_style=ft.TextStyle(
                font_family=APP_FONT_FAMILY,
                size=14,
                color=ft.Colors.GREY_400,
            ),
            text_style=ft.TextStyle(
                font_family=APP_FONT_FAMILY,
                size=14,
                color=ft.Colors.ON_SURFACE,
            ),
            text_size=14,
            on_select=on_change,
            data=data,
            disabled=disabled,
            border={
                ft.ControlState.DEFAULT: ft.OutlineInputBorder(
                    side=ft.BorderSide(1, normal_border),
                    border_radius=6,
                ),
                ft.ControlState.FOCUSED: ft.OutlineInputBorder(
                    side=ft.BorderSide(1, focused_border),
                    border_radius=6,
                ),
                ft.ControlState.DISABLED: ft.OutlineInputBorder(
                    side=ft.BorderSide(1, ft.Colors.GREY_200),
                    border_radius=6,
                ),
            },
            filled=True,
            fill_color=ft.Colors.WHITE,
            bgcolor=ft.Colors.WHITE,
            hover_color=ft.Colors.WHITE,
            # dense=True 会把内部装饰器压到约 30px（height 只撑外壳），与输入框不齐
            dense=False,
            height=CONTROL_HEIGHT,
            content_padding=ft.Padding.symmetric(horizontal=12, vertical=8),
            **kwargs,
        )
        controls: list[ft.Control] = []
        if self._label is not None:
            controls.append(self._label)
        controls.append(self._field)
        if error_text:
            controls.append(font_text(error_text, size=12, color=ft.Colors.RED))
        column_kwargs = {
            "spacing": 4,
            "tight": True,
            "horizontal_alignment": ft.CrossAxisAlignment.STRETCH,
            "data": data,
            "disabled": disabled,
        }
        if expand is not None:
            column_kwargs["expand"] = expand
        if width is not None:
            column_kwargs["width"] = width
        super().__init__(controls=controls, **column_kwargs)

    @property
    def label(self):
        return self._label

    @property
    def value(self):
        return self._field.value

    @value.setter
    def value(self, value) -> None:
        self._field.value = value

    @property
    def options(self):
        return self._options

    @property
    def placeholder(self):
        return self._placeholder

    @property
    def error_text(self):
        return self._error_text

    @property
    def disabled(self):
        return self._disabled

    @disabled.setter
    def disabled(self, value) -> None:
        self._disabled = bool(value)
        if hasattr(self, "_field"):
            self._field.disabled = bool(value)

    @property
    def on_change(self):
        return self._on_change

    @on_change.setter
    def on_change(self, callback) -> None:
        self._on_change = callback
        if hasattr(self, "_field"):
            self._field.on_select = callback


def Button(content=None, *args, **kwargs):
    """Shadcn Button 包装：文字内容统一应用字体与字重，常规尺寸统一高度。"""
    if isinstance(content, str):
        content = font_text(content, weight=ft.FontWeight.W_400)
    if kwargs.get("size", shad.ButtonSize.REGULAR) == shad.ButtonSize.REGULAR:
        kwargs.setdefault("height", CONTROL_HEIGHT)
    return shad.Button(content, *args, **kwargs)


def AccordionItem(*args, title=None, **kwargs):
    """Shadcn AccordionItem 包装：标题文字统一应用字体与字重。"""
    if isinstance(title, str):
        title = font_text(title, weight=ft.FontWeight.W_400)
    return shad.AccordionItem(*args, title=title, **kwargs)


def Checkbox(*args, label=None, **kwargs):
    """Shadcn Checkbox 包装：标签文字统一应用字体与字重。"""
    if isinstance(label, str):
        label = field_label(label)
    return shad.Checkbox(*args, label=label, **kwargs)


def Switch(*args, label=None, **kwargs):
    """Shadcn Switch 包装：标签文字统一应用字体与字重。"""
    if isinstance(label, str):
        label = field_label(label)
    return shad.Switch(*args, label=label, **kwargs)


class Input(ft.Column):
    """Shadcn 风格输入框（Flet TextField 实现，聚焦边框为 1px 灰色细线且不超出控件边界）。"""

    def __init__(
        self,
        label=None,
        value: str = "",
        *,
        placeholder=None,
        error_text: str | None = None,
        on_change=None,
        on_submit=None,
        on_blur=None,
        data=None,
        expand=None,
        width=None,
        disabled=False,
        read_only=False,
        password=False,
        multiline=False,
        min_lines=None,
        max_lines=None,
        key=None,
        tooltip=None,
        prefix_icon=None,
    ):
        self._label = label
        has_error = bool(error_text)
        controls: list[ft.Control] = []
        if label is not None:
            controls.append(
                field_label(
                    label,
                    ft.Colors.RED if has_error else None,
                )
            )
        normal_border = ft.Colors.RED if has_error else ft.Colors.GREY_300
        focused_border = ft.Colors.RED if has_error else ft.Colors.GREY_500
        self._field = ft.TextField(
            value=value,
            prefix_icon=prefix_icon,
            hint_text=str(placeholder) if placeholder is not None else None,
            hint_style=ft.TextStyle(
                font_family=APP_FONT_FAMILY,
                size=14,
                color=ft.Colors.GREY_400,
            ),
            text_style=ft.TextStyle(
                font_family=APP_FONT_FAMILY,
                size=14,
                color=ft.Colors.ON_SURFACE,
            ),
            on_change=on_change,
            on_submit=on_submit,
            on_blur=on_blur,
            data=data,
            key=key,
            tooltip=tooltip,
            disabled=disabled,
            read_only=read_only,
            password=password,
            multiline=multiline,
            min_lines=min_lines,
            max_lines=max_lines,
            text_vertical_align=ft.VerticalAlignment.CENTER,
            cursor_color=ft.Colors.ON_SURFACE,
            border={
                ft.ControlState.DEFAULT: ft.OutlineInputBorder(
                    side=ft.BorderSide(1, normal_border),
                    border_radius=6,
                ),
                ft.ControlState.FOCUSED: ft.OutlineInputBorder(
                    side=ft.BorderSide(1, focused_border),
                    border_radius=6,
                ),
                ft.ControlState.DISABLED: ft.OutlineInputBorder(
                    side=ft.BorderSide(1, ft.Colors.GREY_200),
                    border_radius=6,
                ),
            },
            filled=True,
            fill_color=ft.Colors.WHITE,
            bgcolor=ft.Colors.WHITE,
            focused_bgcolor=ft.Colors.WHITE,
            focus_color=ft.Colors.WHITE,
            height=None if multiline else CONTROL_HEIGHT,
            content_padding=ft.Padding.symmetric(horizontal=12, vertical=8),
        )
        controls.append(self._field)
        if error_text:
            controls.append(
                font_text(error_text, size=12, color=ft.Colors.RED)
            )
        column_kwargs = {
            "spacing": 4,
            "tight": True,
            "horizontal_alignment": ft.CrossAxisAlignment.STRETCH,
        }
        if expand is not None:
            column_kwargs["expand"] = expand
        if width is not None:
            column_kwargs["width"] = width
        super().__init__(controls=controls, **column_kwargs)

    @property
    def label(self):
        return self._label

    @property
    def value(self) -> str:
        return self._field.value

    @value.setter
    def value(self, value: str) -> None:
        self._field.value = value


def Textarea(
    value: str = "",
    *,
    min_height: float = 80,
    max_height: float = 500,
    resizable: bool = True,
    on_change=None,
    placeholder=None,
    disabled=False,
    read_only=False,
    data=None,
    key=None,
    tooltip=None,
    expand=None,
):
    """Shadcn 风格多行输入框（Focus 边框同样为 1px 灰色细线）。"""
    return ft.TextField(
        value=value,
        expand=expand,
        hint_text=str(placeholder) if placeholder is not None else None,
        hint_style=ft.TextStyle(
            font_family=APP_FONT_FAMILY,
            size=14,
            color=ft.Colors.GREY_400,
        ),
        text_style=ft.TextStyle(
            font_family=APP_FONT_FAMILY,
            size=14,
            color=ft.Colors.ON_SURFACE,
        ),
        on_change=on_change,
        data=data,
        key=key,
        tooltip=tooltip,
        disabled=disabled,
        read_only=read_only,
        multiline=True,
        min_height=min_height,
        max_height=max_height,
        cursor_color=ft.Colors.ON_SURFACE,
        border={
            ft.ControlState.DEFAULT: ft.OutlineInputBorder(
                side=ft.BorderSide(1, ft.Colors.GREY_300),
                border_radius=6,
            ),
            ft.ControlState.FOCUSED: ft.OutlineInputBorder(
                side=ft.BorderSide(1, ft.Colors.GREY_500),
                border_radius=6,
            ),
            ft.ControlState.DISABLED: ft.OutlineInputBorder(
                side=ft.BorderSide(1, ft.Colors.GREY_200),
                border_radius=6,
            ),
        },
        filled=True,
        fill_color=ft.Colors.WHITE,
        bgcolor=ft.Colors.WHITE,
        focused_bgcolor=ft.Colors.WHITE,
        focus_color=ft.Colors.WHITE,
        content_padding=ft.Padding.symmetric(horizontal=12, vertical=10),
    )


def btn(label, on_click, primary=False, disabled=False, color=None):
    """统一风格的操作按钮：映射为 Shadcn Button 的 primary/destructive/outline 变体。"""
    extra = {}
    if primary:
        variant = shad.ButtonVariant.PRIMARY
    elif color == ft.Colors.RED:
        variant = shad.ButtonVariant.DESTRUCTIVE
    elif color is not None:
        variant = shad.ButtonVariant.OUTLINE
        extra["color"] = color
    else:
        variant = shad.ButtonVariant.OUTLINE
    return Button(
        font_text(label, weight=ft.FontWeight.W_400),
        variant=variant,
        disabled=disabled,
        on_click=on_click,
        **extra,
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


# 对话框拖拽热区尺寸：边条宽度 / 角块边长（落在内容留白内，不遮挡标题与按钮）
_RESIZE_EDGE = 8
_RESIZE_CORNER = 22

# 八个拖拽热区：(模式, 鼠标光标, Stack 定位)；模式字母 e/w/s/n 对应缩放方向
_RESIZE_ZONES = (
    ("n", ft.MouseCursor.RESIZE_UP_DOWN, {"left": 0, "right": 0, "top": 0, "height": _RESIZE_EDGE}),
    ("s", ft.MouseCursor.RESIZE_UP_DOWN, {"left": 0, "right": 0, "bottom": 0, "height": _RESIZE_EDGE}),
    ("w", ft.MouseCursor.RESIZE_LEFT_RIGHT, {"left": 0, "top": 0, "bottom": 0, "width": _RESIZE_EDGE}),
    ("e", ft.MouseCursor.RESIZE_LEFT_RIGHT, {"right": 0, "top": 0, "bottom": 0, "width": _RESIZE_EDGE}),
    ("nw", ft.MouseCursor.RESIZE_UP_LEFT, {"left": 0, "top": 0, "width": _RESIZE_CORNER, "height": _RESIZE_CORNER}),
    ("ne", ft.MouseCursor.RESIZE_UP_RIGHT, {"right": 0, "top": 0, "width": _RESIZE_CORNER, "height": _RESIZE_CORNER}),
    ("sw", ft.MouseCursor.RESIZE_DOWN_LEFT, {"left": 0, "bottom": 0, "width": _RESIZE_CORNER, "height": _RESIZE_CORNER}),
    ("se", ft.MouseCursor.RESIZE_DOWN_RIGHT, {"right": 0, "bottom": 0, "width": _RESIZE_CORNER, "height": _RESIZE_CORNER}),
)


class AdaptiveDialog(ft.AlertDialog):
    """对话框基类：内容区按窗口可用空间自适应、跟随窗口缩放。

    基于 ``ft.AlertDialog`` 渲染（内容宽度自由伸展；shadcn Dialog 的卡片有
    ~512px 宽度上限，无法手动调宽）。标题栏与按钮行并入自绘内容，因此对话框
    **四边与四角**都可拖拽调整大小（窗口式）：``resizable=True``（默认）可调、
    ``resizable=False`` 为固定尺寸（如消息/确认对话框）。手动调整后的宽高按
    ``size_key`` 记住（``data/ui.json``），下次打开同名对话框沿用。
    """

    def __init__(self, **kwargs):
        # 兼容旧调用点的 shadcn Dialog 选项（AlertDialog 无变体/描述概念）
        kwargs.pop("variant", None)
        kwargs.pop("description", None)
        # 标题/按钮并入自绘内容：内容边即卡片边，四边四角可挂拖拽手势。
        # 从 kwargs 弹出后外壳拿空值不再渲染，构造完成后存回供 .title/.actions 读取。
        title = kwargs.pop("title", None)
        actions = list(kwargs.pop("actions", None) or [])
        body = kwargs.pop("content", None)
        self._body = body
        kwargs.setdefault("bgcolor", ft.Colors.WHITE)
        kwargs.setdefault("shape", ft.RoundedRectangleBorder(radius=12))
        # 显式传零边距对象（传 0 会被忽略回退默认 24，热区就够不到卡片边框）
        zero = ft.Padding(left=0, top=0, right=0, bottom=0)
        kwargs["content_padding"] = zero
        kwargs["title_padding"] = zero
        kwargs["actions_padding"] = zero
        kwargs["content"] = self._build_content(title, actions, body)
        super().__init__(**kwargs)
        # 标题/按钮只存在自绘内容里；字段层面保持空值（title=None/actions=[]），
        # 防止序列化时外壳再渲染一份。经 dialog_title / dialog_actions 读取。
        self.dialog_title = title
        self.dialog_actions = actions

    @staticmethod
    def _build_content(title, actions, body):
        rows: list[ft.Control] = []
        if title is not None:
            rows.append(
                ft.Container(
                    content=title,
                    padding=ft.Padding(left=24, top=20, right=24, bottom=4),
                )
            )
        if body is not None:
            rows.append(
                ft.Container(content=body, padding=ft.Padding.symmetric(horizontal=24))
            )
        if actions:
            rows.append(
                ft.Container(
                    content=ft.Row(actions, spacing=8, alignment=ft.MainAxisAlignment.END),
                    padding=ft.Padding(left=24, top=4, right=24, bottom=20),
                )
            )
        return ft.Column(rows, tight=True, spacing=0)

    def fit_content(
        self,
        page,
        measure,
        *,
        resizable: bool = True,
        size_key: str | None = None,
    ) -> None:
        body = self._body
        if body is None:
            return

        remembered = ui_store.get_dialog_size(size_key) if (resizable and size_key) else None
        manual: dict = {"size": remembered, "start": None, "origin": None}

        def clamp(width, height, window_width, window_height):
            return fit_dialog_size(
                desired_width=width,
                desired_height=height,
                window_width=window_width,
                window_height=window_height,
                min_width=_MIN_DIALOG_WIDTH,
                min_height=_MIN_DIALOG_HEIGHT,
            )

        def apply_size(event=None) -> None:
            window_width = getattr(event, "width", None) or getattr(page, "width", None)
            window_height = getattr(event, "height", None) or getattr(page, "height", None)
            if manual["size"] is not None:
                width, height = clamp(*manual["size"], window_width, window_height)
            else:
                width, height = measure(window_width, window_height)
            body.width = width
            body.height = height

        def on_resize(event=None) -> None:
            apply_size(event)
            page.update()

        self._resize_handles: dict = {}
        if resizable:

            def on_pan_start(e):
                manual["start"] = (body.width or 0, body.height or 0)
                manual["origin"] = (e.global_position.x, e.global_position.y)

            def make_update(mode: str):
                def on_pan_update(e):
                    start = manual["start"]
                    origin = manual["origin"]
                    pos = e.global_position
                    if start is None or origin is None or pos is None:
                        return
                    dx = pos.x - origin[0]
                    dy = pos.y - origin[1]
                    width, height = start
                    if "e" in mode:
                        width += dx
                    if "w" in mode:
                        width -= dx
                    if "s" in mode:
                        height += dy
                    if "n" in mode:
                        height -= dy
                    width, height = clamp(
                        width,
                        height,
                        getattr(page, "width", None),
                        getattr(page, "height", None),
                    )
                    manual["size"] = (width, height)
                    body.width = width
                    body.height = height
                    page.update()

                return on_pan_update

            def on_pan_end(e):
                size = manual.get("size")
                if size_key and size:
                    ui_store.set_dialog_size(size_key, int(size[0]), int(size[1]))

            for mode, cursor, pos in _RESIZE_ZONES:
                # 透明热区：拖拽提示交给光标（窗口式），不画可见箭头
                handle = ft.GestureDetector(
                    content=ft.Container(bgcolor=ft.Colors.with_opacity(0, ft.Colors.WHITE)),
                    tooltip="拖拽调整宽高",
                    mouse_cursor=cursor,
                    on_pan_start=on_pan_start,
                    on_pan_update=make_update(mode),
                    on_pan_end=on_pan_end,
                    **pos,
                )
                self._resize_handles[mode] = handle
            self.content = ft.Stack([self.content, *self._resize_handles.values()])

        self._unbind_resize = bind_page_resize(page, on_resize)
        self._apply_size = apply_size
        apply_size()

    @property
    def body(self):
        """对话框内容本体（可调尺寸时其外层包有拖拽手柄，经此属性仍可直接访问）。"""
        return getattr(self, "_body", self.content)

    def refit(self, event=None) -> None:
        apply_size = getattr(self, "_apply_size", None)
        if callable(apply_size):
            apply_size(event)

    def release(self) -> None:
        unbind = getattr(self, "_unbind_resize", None)
        if callable(unbind):
            unbind()
        self._unbind_resize = None
        self._apply_size = None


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
    dialog: AdaptiveDialog | None = None

    def close_dialog(e=None):
        if dialog is not None:
            dialog.release()
        page.pop_dialog()

    def dismiss(_=None):
        if dialog is not None:
            dialog.release()

    def measure(window_width, window_height):
        return fit_message_dialog_body_size(
            message,
            window_width=window_width,
            window_height=window_height,
        )

    dialog = AdaptiveDialog(
        modal=True,
        title=ft.Text(title),
        content=body,
        actions=build_actions(close_dialog),
        on_dismiss=dismiss,
    )
    # 消息/确认框保持固定尺寸（内容自适应），不提供拖拽手柄
    dialog.fit_content(page, measure, resizable=False)
    page.show_dialog(dialog)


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
