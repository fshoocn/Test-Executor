"""通知页面：通知渠道的新增、编辑、删除、测试发送与消息模板配置。

右下角悬浮按钮新增通知渠道（当前支持飞书 Webhook 机器人）；
消息模板在渠道编辑表单中定义，支持 Vue 风格 ``{{ }}`` 插值，
以及 ``{% if %}`` / ``{% for %}`` 判断与循环，可注入测试结果、
测试时间、失败用例数量等执行结果变量（详见表单内“模板变量说明”）。
"""

import asyncio
from dataclasses import replace

import flet as ft
import flet_shadcn_ui as shad

from models import NotificationChannel
from services import notify_service, notify_store
from services import notifiers
from services.template_engine import TemplateError
from views.ui_kit import btn, show_message

CHANNEL_OPTIONS = [
    ft.dropdown.Option(key="feishu_webhook", text="飞书 Webhook 机器人"),
]

# 模板变量说明（表单内展示，帮助用户编写模板）
_VARIABLE_HELP = """\
插值：{{ 变量 }}，如 {{ plan_name }}
判断：{% if failed > 0 %} … {% else %} … {% endif %}
循环：{% for t in tasks %} {{ t.name }} {% endfor %}

可用变量：
  status / status_text  执行结果（passed/failed/… 与中文）
  plan_name             测试计划名
  started_at            测试开始时间
  finished_at           测试结束时间
  duration              总耗时（秒）
  total                 用例总数
  passed                通过用例数
  failed                失败用例数
  passed_tasks          通过任务数
  failed_tasks          失败任务数
  task_count            任务总数
  tasks                 任务列表（循环变量 t 含 name/status_text/
                        passed/failed/total/duration/message）"""


def _channel_form(title, draft, cb):
    """新建/编辑通知渠道的表单（含消息模板编辑器与变量说明）。"""
    return ft.Column(
        [
            ft.Text(title, size=20, weight=ft.FontWeight.BOLD),
            ft.Row(
                [
                    ft.TextField(
                        label="渠道名称",
                        value=draft.name,
                        expand=True,
                        on_change=lambda e: cb["field"]("name", e),
                    ),
                    ft.Dropdown(
                        label="渠道类型",
                        value=draft.channel_type,
                        options=CHANNEL_OPTIONS,
                        width=220,
                        on_select=lambda e: cb["field"]("channel_type", e),
                    ),
                ],
                spacing=12,
            ),
            ft.TextField(
                label="Webhook 地址",
                value=draft.webhook_url,
                hint_text="https://open.feishu.cn/open-apis/bot/v2/hook/...",
                on_change=lambda e: cb["field"]("webhook_url", e),
            ),
            ft.Checkbox(
                label="启用该渠道（计划执行完成后自动发送通知）",
                value=draft.enabled,
                on_change=cb["enabled"],
            ),
            ft.Text("消息模板", size=16, weight=ft.FontWeight.BOLD),
            ft.TextField(
                value=draft.template,
                multiline=True,
                min_lines=10,
                max_lines=18,
                on_change=lambda e: cb["field"]("template", e),
            ),
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text("模板变量说明", size=14, weight=ft.FontWeight.BOLD),
                        ft.Text(_VARIABLE_HELP, size=12, color=ft.Colors.GREY),
                    ],
                    spacing=6,
                ),
                padding=10,
                border=ft.Border.all(1, ft.Colors.GREY_300),
                border_radius=8,
            ),
            ft.Row(
                [
                    btn("保存", cb["save"], primary=True, disabled=not draft.name.strip()),
                    btn("预览效果", cb["preview"]),
                    btn("测试发送", cb["test_send"]),
                    btn("取消", cb["cancel"]),
                ],
                spacing=10,
            ),
        ],
        spacing=12,
        horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
    )


def _channel_item(index, channel, cb):
    """已保存渠道卡片：概要信息 + 操作按钮。"""
    status_chip = (
        ft.Text("已启用", size=12, color=ft.Colors.GREEN)
        if channel.enabled
        else ft.Text("已停用", size=12, color=ft.Colors.GREY)
    )
    return shad.AccordionItem(
        value=f"channel-{index}",
        title=f"{channel.name or '未命名渠道'}（飞书 Webhook 机器人）",
        content=ft.Column(
            [
                ft.Row(
                    [
                        status_chip,
                        ft.Text(channel.webhook_url, size=12, color=ft.Colors.GREY, expand=True),
                    ],
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                ft.Container(
                    content=ft.Text(channel.template, size=12, selectable=True),
                    padding=10,
                    border=ft.Border.all(1, ft.Colors.GREY_300),
                    border_radius=8,
                ),
                ft.Row(
                    [
                        btn("编辑", lambda e, i=index: cb["edit"](i)),
                        btn("测试发送", lambda e, i=index: cb["test_send_saved"](i)),
                        btn("删除", lambda e, i=index: cb["delete_request"](i), color=ft.Colors.RED),
                    ],
                    spacing=10,
                ),
            ],
            spacing=10,
        ),
    )


@ft.component
def NotifyView():
    channels, set_channels = ft.use_state(notify_store.get_channels())
    draft, set_draft = ft.use_state(None)
    draft_index, set_draft_index = ft.use_state(None)
    expanded, set_expanded = ft.use_state([])

    def refresh():
        set_channels(notify_store.get_channels())

    def start_create(e):
        set_draft_index(None)
        set_draft(NotificationChannel(name=f"通知渠道 {len(channels) + 1}"))

    def start_edit(index):
        set_draft_index(index)
        set_draft(replace(channels[index]))

    def on_cancel(e):
        set_draft(None)
        set_draft_index(None)

    def on_field(field, e):
        set_draft(replace(draft, **{field: e.control.value or ""}))

    def on_enabled(e):
        set_draft(replace(draft, enabled=bool(e.control.value)))

    def on_save(e):
        channel = replace(draft, name=draft.name.strip())
        try:
            notify_service.render_template(channel.template, notify_service.sample_context())
        except TemplateError as ex:
            show_message(f"消息模板有误，请修正后再保存：\n{ex}", title="模板错误")
            return
        if draft_index is None:
            notify_store.add_channel(channel)
        else:
            notify_store.update_channel(draft_index, channel)
        refresh()
        set_draft(None)
        set_draft_index(None)

    def on_preview(e):
        try:
            text = notify_service.render_template(draft.template, notify_service.sample_context())
        except TemplateError as ex:
            show_message(f"模板渲染失败：\n{ex}", title="模板错误")
            return
        ft.context.page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("通知效果预览（示例数据）"),
                content=ft.Column(
                    [ft.Text(text, selectable=True)],
                    width=420,
                    scroll=ft.ScrollMode.AUTO,
                ),
                actions=[
                    ft.Container(
                        content=ft.Text("关闭"),
                        padding=10,
                        border_radius=8,
                        ink=True,
                        on_click=lambda e: ft.context.page.pop_dialog(),
                    ),
                ],
            )
        )

    async def send_channel(channel):
        """渲染模板并发送到指定渠道，返回 (是否成功, 说明)。"""
        try:
            text = notify_service.render_template(
                channel.template, notify_service.sample_context()
            )
            await asyncio.to_thread(
                notifiers.create_notifier(channel).send, channel, text
            )
            return True, "测试通知已发送，请到飞书群查看消息。"
        except (TemplateError, notifiers.NotifyError) as ex:
            return False, str(ex)
        except Exception as ex:
            return False, f"{type(ex).__name__}: {ex}"

    async def on_test_send(e):
        ok, msg = await send_channel(draft)
        show_message(msg, title="发送成功" if ok else "发送失败")

    async def on_test_send_saved(index):
        ok, msg = await send_channel(channels[index])
        show_message(msg, title="发送成功" if ok else "发送失败")

    def on_delete_request(index):
        def close_dialog(e):
            ft.context.page.pop_dialog()

        def confirm(e):
            ft.context.page.pop_dialog()
            notify_store.delete_channel(index)
            refresh()

        ft.context.page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("删除通知渠道"),
                content=ft.Text(
                    f"确定删除“{channels[index].name or '未命名渠道'}”吗？此操作不可恢复。"
                ),
                actions=[
                    ft.Container(
                        content=ft.Text("取消"),
                        padding=10,
                        border_radius=8,
                        ink=True,
                        on_click=close_dialog,
                    ),
                    ft.Container(
                        content=ft.Text("删除", color=ft.Colors.RED),
                        padding=10,
                        border_radius=8,
                        ink=True,
                        on_click=confirm,
                    ),
                ],
            )
        )

    cb = {
        "field": on_field,
        "enabled": on_enabled,
        "save": on_save,
        "preview": on_preview,
        "test_send": on_test_send,
        "cancel": on_cancel,
        "edit": start_edit,
        "test_send_saved": on_test_send_saved,
        "delete_request": on_delete_request,
    }

    content: list[ft.Control] = [
        ft.Text("通知", size=28, weight=ft.FontWeight.BOLD),
        ft.Text(
            "配置通知渠道与消息模板；测试计划执行完成后，"
            "执行结果将按模板渲染并推送到已启用的渠道。",
            color=ft.Colors.GREY,
        ),
    ]
    if draft is not None:
        content.append(
            _channel_form(
                "新建通知渠道" if draft_index is None else "编辑通知渠道",
                draft,
                cb,
            )
        )
    elif not channels:
        content.append(
            ft.Text("暂无通知渠道，点击右下角 + 号添加。", color=ft.Colors.GREY)
        )
    else:
        content.append(
            shad.Accordion(
                multiple=True,
                value=expanded,
                on_change=lambda e: set_expanded(list(e.control.value or [])),
                items=[
                    _channel_item(i, channel, cb)
                    for i, channel in enumerate(channels)
                ],
            )
        )

    return ft.Stack(
        controls=[
            ft.Column(
                content,
                spacing=12,
                expand=True,
                scroll=ft.ScrollMode.AUTO,
            ),
            # 右下角悬浮按钮：添加通知渠道
            ft.Container(
                content=ft.FloatingActionButton(
                    icon=ft.Icons.ADD,
                    tooltip="添加通知渠道",
                    on_click=start_create,
                ),
                right=20,
                bottom=20,
            ),
        ],
    )
