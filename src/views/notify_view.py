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
from services import app_log, notifiers, notify_service, notify_store
from services.template_engine import TemplateError
from views.ui_kit import (
    btn,
    confirm_dialog,
    empty_hint,
    page_title,
    required_error,
    section_title,
    show_message,
)

logger = app_log.get_logger(__name__)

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


def _channel_form(title, draft, show_errors, cb):
    """新建/编辑通知渠道的表单（含消息模板编辑器与变量说明）。"""
    return ft.Column(
        [
            ft.Text(title, size=20, weight=ft.FontWeight.BOLD),
            ft.Row(
                [
                    ft.TextField(
                        label="渠道名称（必填）",
                        value=draft.name,
                        expand=True,
                        error=required_error(draft.name, show_errors),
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
                label="Webhook 地址（必填）",
                value=draft.webhook_url,
                hint_text="https://open.feishu.cn/open-apis/bot/v2/hook/...",
                error=required_error(draft.webhook_url, show_errors),
                on_change=lambda e: cb["field"]("webhook_url", e),
            ),
            section_title("消息模板（必填）"),
            ft.TextField(
                value=draft.template,
                multiline=True,
                min_lines=10,
                max_lines=18,
                error=required_error(draft.template, show_errors),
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
                    btn("保存", cb["save"], primary=True),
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
    """已保存渠道卡片：概要信息 + 启用开关与操作按钮。"""
    return shad.AccordionItem(
        value=f"channel-{index}",
        title=f"{channel.name or '未命名渠道'}（飞书 Webhook 机器人）",
        content=ft.Column(
            [
                ft.Row(
                    [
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
                        ft.Checkbox(
                            label="启用",
                            value=channel.enabled,
                            data=index,
                            on_change=lambda e, i=index: cb["toggle_enabled"](i, e),
                        ),
                        btn("编辑", lambda e, i=index: cb["edit"](i)),
                        btn("测试发送", lambda e, i=index: cb["test_send_saved"](i)),
                        btn("删除", lambda e, i=index: cb["delete_request"](i), color=ft.Colors.RED),
                    ],
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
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
    show_errors, set_show_errors = ft.use_state(False)
    expanded, set_expanded = ft.use_state([])

    def refresh():
        set_channels(notify_store.get_channels())

    def start_create(e):
        set_draft_index(None)
        set_show_errors(False)
        set_draft(NotificationChannel(name=f"通知渠道 {len(channels) + 1}"))

    def start_edit(index):
        set_draft_index(index)
        set_show_errors(False)
        set_draft(replace(channels[index]))

    def on_cancel(e):
        set_draft(None)
        set_draft_index(None)

    def on_field(field, e):
        set_draft(replace(draft, **{field: e.control.value or ""}))

    def on_toggle_enabled(index, e):
        channel = replace(notify_store.get_channels()[index], enabled=bool(e.control.value))
        notify_store.update_channel(index, channel)
        refresh()

    def on_save(e):
        # 必填校验：渠道名称、Webhook 地址、消息模板
        if (
            not draft.name.strip()
            or not draft.webhook_url.strip()
            or not draft.template.strip()
        ):
            set_show_errors(True)  # 必填项未填写：显示错误提示
            return
        channel = replace(draft, name=draft.name.strip())
        try:
            notify_service.render_template(channel.template, notify_service.sample_context())
        except TemplateError as ex:
            show_message(f"消息模板有误，请修正后再保存：\n{ex}", title="模板错误")
            return
        try:
            if draft_index is None:
                notify_store.add_channel(channel)
            else:
                notify_store.update_channel(draft_index, channel)
        except ValueError as ex:  # 渠道名查重失败
            show_message(str(ex), title="保存失败")
            return
        refresh()
        set_draft(None)
        set_draft_index(None)
        set_show_errors(False)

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
            logger.exception("测试发送通知异常")
            return False, f"{type(ex).__name__}: {ex}"

    async def on_test_send(e):
        ok, msg = await send_channel(draft)
        show_message(msg, title="发送成功" if ok else "发送失败")

    async def on_test_send_saved(index):
        ok, msg = await send_channel(channels[index])
        show_message(msg, title="发送成功" if ok else "发送失败")

    def on_delete_request(index):
        refs = notify_store.find_channel_references(index)

        def confirm():
            affected = notify_store.delete_channel_with_refs(index)
            refresh()
            if affected:
                show_message(
                    "已删除渠道，并从以下计划的通知渠道中移除（计划保留）：\n" + "、".join(affected),
                    title="删除完成",
                )

        warn = ""
        if refs:
            warn = (
                f"\n该渠道被 {len(refs)} 个计划引用：{'、'.join(refs)}。"
                "删除后将从这些计划的通知渠道中移除（计划保留）。"
            )
        confirm_dialog(
            f"确定删除“{channels[index].name or '未命名渠道'}”吗？此操作不可恢复。{warn}",
            confirm,
            title="删除通知渠道",
        )

    cb = {
        "field": on_field,
        "toggle_enabled": on_toggle_enabled,
        "save": on_save,
        "preview": on_preview,
        "test_send": on_test_send,
        "cancel": on_cancel,
        "edit": start_edit,
        "test_send_saved": on_test_send_saved,
        "delete_request": on_delete_request,
    }

    content: list[ft.Control] = [
        page_title("通知"),
        empty_hint(
            "配置通知渠道与消息模板；测试计划执行完成后，"
            "执行结果将按模板渲染并推送到已启用的渠道。"
        ),
    ]
    if draft is not None:
        content.append(
            _channel_form(
                "新建通知渠道" if draft_index is None else "编辑通知渠道",
                draft,
                show_errors,
                cb,
            )
        )
    elif not channels:
        content.append(empty_hint("暂无通知渠道，点击右下角 + 号添加。"))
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
