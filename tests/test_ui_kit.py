"""公共 UI 工具测试：Shadcn 按钮变体、对话框内容自适应尺寸与窗口缩放监听。"""

from types import SimpleNamespace

import flet as ft
import flet_shadcn_ui as shad
from flet.controls import context as flet_context

from services.common import ui_store
from views import ui_kit


class _FakePage:
    def __init__(self, width=1280, height=900):
        self.width = width
        self.height = height
        self.on_resize = None
        self.dialog = None
        self.popped = False
        self.updates = 0

    def show_dialog(self, dialog):
        self.dialog = dialog

    def pop_dialog(self):
        self.popped = True

    def update(self):
        self.updates += 1


def test_btn_maps_to_shadcn_button_variants():
    """统一按钮映射：主操作/危险操作/普通操作/禁用态使用 Shadcn Button。"""
    primary = ui_kit.btn("保存", lambda e: None, primary=True)
    assert isinstance(primary, shad.Button)
    assert primary.variant == shad.ButtonVariant.PRIMARY

    destructive = ui_kit.btn("删除", lambda e: None, color=ft.Colors.RED)
    assert destructive.variant == shad.ButtonVariant.DESTRUCTIVE

    positive = ui_kit.btn("执行", lambda e: None, color=ft.Colors.GREEN)
    assert positive.variant == shad.ButtonVariant.OUTLINE
    assert positive.color == ft.Colors.GREEN

    disabled = ui_kit.btn("取消", lambda e: None, disabled=True)
    assert disabled.disabled is True


def test_select_uses_input_style_grey_borders():
    """下拉框使用与输入框一致的 1px 灰色边框（聚焦为灰色细线，非黑色外圈）。"""
    select = ui_kit.Select(
        label="脚本",
        value="0",
        options=[shad.SelectOption(value="0", text="脚本A")],
        placeholder="请选择脚本",
        data="script",
        expand=True,
        disabled=True,
    )

    assert type(select).__name__ == "Select"
    assert select.label.value == "脚本"
    assert select.value == "0"
    assert [option.value for option in select.options] == ["0"]
    assert select.placeholder == "请选择脚本"
    assert select.data == "script"
    assert select.disabled is True
    assert select.expand is True

    border = select._field.border
    assert border[ft.ControlState.DEFAULT].side.width == 1
    assert border[ft.ControlState.DEFAULT].side.color == ft.Colors.GREY_300
    assert border[ft.ControlState.FOCUSED].side.width == 1
    assert border[ft.ControlState.FOCUSED].side.color == ft.Colors.GREY_500


def test_input_and_select_fields_share_uniform_height():
    """输入框与下拉框字段统一高度：下拉框不能用 dense（否则边框高度小于输入框）。"""
    select = ui_kit.Select(
        label="脚本",
        options=[shad.SelectOption(value="0", text="脚本A")],
        width=200,
    )
    field = ui_kit.Input(label="名称", value="--canoe", width=200)

    assert select._field.height == ui_kit.CONTROL_HEIGHT
    assert select._field.dense is False
    assert field._field.height == ui_kit.CONTROL_HEIGHT


def test_regular_buttons_share_uniform_height():
    """常规按钮（主操作/描边/危险等变体）统一高度；小号按钮不受影响。"""
    primary = ui_kit.btn("保存", lambda e: None, primary=True)
    outline = ui_kit.btn("取消", lambda e: None)
    destructive = ui_kit.btn("删除", lambda e: None, color=ft.Colors.RED)
    assert primary.height == outline.height == destructive.height == ui_kit.CONTROL_HEIGHT

    small = ui_kit.Button("列头", size=shad.ButtonSize.SM)
    assert small.height is None


def test_estimate_dialog_width_uses_longest_content_text():
    """宽度按最长文本估算：短内容取下限，长内容增大并封顶。"""
    assert ui_kit.estimate_dialog_width(["short"], min_width=400) == 400
    assert ui_kit.estimate_dialog_width(["x" * 40], min_width=400) == 460
    assert ui_kit.estimate_dialog_width(["x" * 200], min_width=400) == 720


def test_fit_dialog_size_prefers_content_and_clamps_to_window():
    """内容尺寸在窗口内按内容显示；超出窗口时按窗口可用空间钳制。"""
    assert ui_kit.fit_dialog_size(
        desired_width=600,
        desired_height=400,
        window_width=1280,
        window_height=900,
    ) == (600, 400)

    assert ui_kit.fit_dialog_size(
        desired_width=900,
        desired_height=900,
        window_width=500,
        window_height=500,
    ) == (404, 282)

    # 窗口尺寸缺失时回退 1024×768，不影响较小的内容
    assert ui_kit.fit_dialog_size(
        desired_width=600,
        desired_height=400,
        window_width=None,
        window_height=None,
    ) == (600, 400)


def test_bind_page_resize_wraps_existing_handler_and_unbinds():
    """监听窗口缩放时保留原有 on_resize 回调，解绑后恢复。"""
    events = []

    def previous(event=None):
        events.append(("previous", getattr(event, "width", None)))

    page = _FakePage()
    page.on_resize = previous
    unbind = ui_kit.bind_page_resize(
        page,
        lambda event: events.append(("new", getattr(event, "width", None))),
    )

    page.on_resize(SimpleNamespace(width=500))
    assert events == [("new", 500), ("previous", 500)]

    unbind()
    assert page.on_resize is previous
    page.on_resize(SimpleNamespace(width=600))
    assert events[-1] == ("previous", 600)


def test_message_dialog_body_size_fits_text_and_clamps_to_window():
    """消息对话框正文高度贴合文本内容，长文本或小窗口时受窗口上限限制。"""
    short_w, short_h = ui_kit.fit_message_dialog_body_size(
        "确定删除吗？此操作不可恢复。",
        window_width=1280,
        window_height=900,
    )
    assert short_h <= 60  # 短消息不再撑满窗口比例高度

    long_w, long_h = ui_kit.fit_message_dialog_body_size(
        "很长的提示内容。" * 200,
        window_width=1280,
        window_height=900,
    )
    assert long_w <= 520
    assert long_h > short_h

    narrow_w, narrow_h = ui_kit.fit_message_dialog_body_size(
        "确定删除吗？此操作不可恢复。",
        window_width=420,
        window_height=360,
    )
    assert narrow_w <= 420 - 96
    assert narrow_h <= 360 - 48 - 170


def test_confirm_dialog_uses_content_sized_body():
    """确认对话框正文按内容估算高度，确认后弹窗关闭并执行回调。"""
    page = _FakePage()
    token = flet_context._context_page.set(page)
    confirmed = []
    try:
        ui_kit.confirm_dialog(
            "确定删除“脚本”吗？此操作不可恢复。",
            lambda: confirmed.append(True),
            title="删除脚本",
        )
    finally:
        flet_context._context_page.reset(token)

    dialog = page.dialog
    assert dialog is not None
    assert isinstance(dialog, ft.AlertDialog)
    assert dialog.dialog_title.value == "删除脚本"
    assert dialog.body.height <= 60
    assert dialog.body.width <= 520

    dialog.dialog_actions[1].on_click(None)  # 确认删除
    assert confirmed == [True]
    assert page.popped is True
    assert page.on_resize is None


def test_dialog_resize_is_optional(monkeypatch):
    """对话框手动调整宽高为可选项：关闭时无拖拽热区、保持固定尺寸。"""
    monkeypatch.setattr(ui_store, "get_dialog_size", lambda key: None)
    page = _FakePage()

    fixed_body = ft.Container()
    fixed = ui_kit.AdaptiveDialog(content=fixed_body)
    fixed.fit_content(page, lambda w, h: (400, 300), resizable=False)
    assert fixed.body is fixed_body  # 内容原样
    assert fixed._resize_handles == {}  # 无拖拽热区
    assert (fixed_body.width, fixed_body.height) == (400, 300)

    body = ft.Container()
    dialog = ui_kit.AdaptiveDialog(content=body)
    dialog.fit_content(page, lambda w, h: (400, 300), size_key="t.handle")
    assert dialog.body is body
    # 可调：四边 + 四角共 8 个拖拽热区
    assert set(dialog._resize_handles) == {"n", "s", "e", "w", "nw", "ne", "sw", "se"}


def test_dialog_chrome_is_folded_into_content():
    """标题/按钮只在自绘内容里渲染一份（外壳字段为空，避免重复渲染）。"""
    dialog = ui_kit.AdaptiveDialog(
        title=ft.Text("标题"),
        content=ft.Container(),
        actions=[ft.TextButton("保存"), ft.TextButton("取消")],
    )
    assert dialog.dialog_title.value == "标题"
    assert len(dialog.dialog_actions) == 2
    assert dialog.title is None  # 外壳字段为空：标题/按钮只渲染一份
    assert dialog.actions == []
    # 内容零边距：拖拽热区才能贴住卡片边框（传 0 会被忽略回退默认 24）
    assert dialog.content_padding == ft.Padding(left=0, top=0, right=0, bottom=0)


def test_dialog_drag_resize_remembers_size(monkeypatch):
    """角落/边缘拖拽按方向缩放并在结束时记住尺寸；记住的尺寸优先于默认测量值。"""
    saved = []
    monkeypatch.setattr(ui_store, "get_dialog_size", lambda key: (640, 480))
    monkeypatch.setattr(
        ui_store, "set_dialog_size", lambda k, w, h: saved.append((k, w, h))
    )
    page = _FakePage()
    body = ft.Container()
    dialog = ui_kit.AdaptiveDialog(content=body)
    dialog.fit_content(page, lambda w, h: (400, 300), size_key="t.drag")
    assert (body.width, body.height) == (640, 480)  # 记忆尺寸优先

    # 右下角：同时加宽加高
    se = dialog._resize_handles["se"]
    se.on_pan_start(SimpleNamespace(global_position=SimpleNamespace(x=0, y=0)))
    se.on_pan_update(SimpleNamespace(global_position=SimpleNamespace(x=100, y=60)))
    assert (body.width, body.height) == (740, 540)
    assert page.updates == 1
    se.on_pan_end(None)
    assert saved == [("t.drag", 740, 540)]

    # 左边缘：向右拖 = 缩窄
    west = dialog._resize_handles["w"]
    west.on_pan_start(SimpleNamespace(global_position=SimpleNamespace(x=0, y=0)))
    west.on_pan_update(SimpleNamespace(global_position=SimpleNamespace(x=40, y=0)))
    assert (body.width, body.height) == (700, 540)
    west.on_pan_end(None)
    assert saved[-1] == ("t.drag", 700, 540)
