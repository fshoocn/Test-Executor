"""通知页面：通知渠道的新增、编辑、删除和连接测试。

右下角悬浮按钮新增通知渠道（当前支持飞书 Webhook 机器人）。
消息模板统一在测试计划中配置，此处只维护渠道连接参数。
"""

import asyncio
from dataclasses import replace

import flet as ft
import flet_shadcn_ui as shad

from models import NotificationChannel
from services.common import app_log
from services.notify import notifiers, notify_store
from views.ui_kit import (
    AccordionItem,
    Button,
    Input,
    Select,
    Switch,
    btn,
    confirm_dialog,
    empty_hint,
    font_text,
    page_title,
    required_error,
    show_message,
)

logger = app_log.get_logger(__name__)

CHANNEL_OPTIONS = [
    shad.SelectOption(value="feishu_webhook", text="飞书 Webhook 机器人"),
]

def _channel_form(title, draft, show_errors, cb):
    """新建/编辑通知渠道的连接表单（Shadcn Card + Input/Select）。"""
    return shad.Card(
        title=font_text(
            title,
            size=18,
            weight=ft.FontWeight.BOLD,
            color=ft.Colors.ON_SURFACE,
        ),
        content=ft.Column(
            [
                ft.Row(
                    [
                        Input(
                            label="渠道名称（必填）",
                            value=draft.name,
                            expand=True,
                            error_text=required_error(draft.name, show_errors),
                            on_change=lambda e: cb["field"]("name", e),
                        ),
                        Select(
                            label="渠道类型",
                            value=draft.channel_type,
                            options=CHANNEL_OPTIONS,
                            width=220,
                            on_change=lambda e: cb["field"]("channel_type", e),
                        ),
                    ],
                    spacing=12,
                ),
                Input(
                    label="Webhook 地址（必填）",
                    value=draft.webhook_url,
                    placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/...",
                    error_text=required_error(draft.webhook_url, show_errors),
                    on_change=lambda e: cb["field"]("webhook_url", e),
                ),
            ],
            spacing=12,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        ),
        footer=ft.Row(
            [
                btn("保存", cb["save"], primary=True),
                btn("测试发送", cb["test_send"]),
                btn("取消", cb["cancel"]),
            ],
            spacing=10,
        ),
        padding=16,
    )


def _channel_item(index, channel, cb):
    """已保存渠道卡片：概要信息 + 启用开关与操作按钮。"""
    return AccordionItem(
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
                ft.Row(
                    [
                        Switch(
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
        affected = notify_store.update_channel(index, channel)
        refresh()
        if affected:
            show_message(
                "已停用渠道，并从以下计划的通知渠道中同步移除（计划保留）：\n"
                + "、".join(affected),
                title="渠道已停用",
            )

    def on_save(e):
        # 必填校验：渠道名称、Webhook 地址
        if (
            not draft.name.strip()
            or not draft.webhook_url.strip()
        ):
            set_show_errors(True)  # 必填项未填写：显示错误提示
            return
        channel = replace(draft, name=draft.name.strip())
        affected: list[str] = []
        try:
            if draft_index is None:
                notify_store.add_channel(channel)
            else:
                affected = notify_store.update_channel(draft_index, channel)
        except ValueError as ex:  # 渠道名查重失败
            show_message(str(ex), title="保存失败")
            return
        refresh()
        set_draft(None)
        set_draft_index(None)
        set_show_errors(False)
        if affected:
            show_message(
                "渠道当前为停用状态，已从以下计划的通知渠道中同步移除（计划保留）：\n"
                + "、".join(affected),
                title="已更新计划",
            )

    async def send_channel(channel):
        """发送固定连接测试消息到指定渠道，返回 (是否成功, 说明)。"""
        try:
            await asyncio.to_thread(
                notifiers.create_notifier(channel).send,
                channel,
                "通知渠道测试：飞书机器人连接正常。",
            )
            return True, "测试通知已发送，请到飞书群查看消息。"
        except notifiers.NotifyError as ex:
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
        "test_send": on_test_send,
        "cancel": on_cancel,
        "edit": start_edit,
        "test_send_saved": on_test_send_saved,
        "delete_request": on_delete_request,
    }

    content: list[ft.Control] = [
        page_title("通知"),
        empty_hint(
            "配置通知渠道；消息模板在测试计划中设置，"
            "执行结果将按计划模式推送到已启用的渠道。"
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
        content.append(empty_hint("暂无通知渠道，点击右下角“添加通知渠道”。"))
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
                content=Button(
                    "添加通知渠道",
                    leading=shad.LucideIcons.PLUS,
                    on_click=start_create,
                ),
                right=20,
                bottom=20,
            ),
        ],
    )
