import flet as ft
import flet_shadcn_ui as shad

from services.common import app_log, single_instance
from views import NotifyView, PlanView, ScriptView, TaskView, TestView
from views.ui_kit import APP_FONT_FAMILY, Button, font_text

# (route path, nav label, icon) — index 0 is the index route "/"
NAV_ITEMS = [
    ("/", "测试", shad.LucideIcons.BUG_PLAY),
    ("/plan", "计划", shad.LucideIcons.CALENDAR_DAYS),
    ("/task", "任务", shad.LucideIcons.LIST_CHECKS),
    ("/script", "脚本", shad.LucideIcons.FILE_CODE_2),
    ("/notify", "通知", shad.LucideIcons.BELL),
]


@ft.component
def RootLayout():
    outlet = ft.use_route_outlet()
    collapsed, set_collapsed = ft.use_state(False)

    selected = 0
    for i, (path, _, _) in enumerate(NAV_ITEMS):
        if ft.is_route_active(path):
            selected = i
            break

    def navigate(path):
        ft.context.page.navigate(path)

    def toggle_sidebar(_=None):
        set_collapsed(lambda prev: not prev)

    sidebar_width = 56 if collapsed else 150
    inner_width = sidebar_width - 16

    nav_buttons = []
    for index, (path, label, icon) in enumerate(NAV_ITEMS):
        variant = (
            shad.ButtonVariant.SECONDARY
            if index == selected
            else shad.ButtonVariant.GHOST
        )
        if collapsed:
            nav_buttons.append(
                shad.IconButton(
                    icon=icon,
                    variant=variant,
                    width=inner_width,
                    height=40,
                    tooltip=label,
                    on_click=lambda e, path=path: navigate(path),
                )
            )
        else:
            nav_buttons.append(
                Button(
                    content=font_text(
                        label,
                        size=14,
                        weight=ft.FontWeight.W_400,
                        color=ft.Colors.ON_SURFACE,
                    ),
                    leading=icon,
                    width=inner_width,
                    variant=variant,
                    on_click=lambda e, path=path: navigate(path),
                )
            )

    if collapsed:
        header = shad.IconButton(
            icon=shad.LucideIcons.PANEL_LEFT_OPEN,
            variant=shad.ButtonVariant.GHOST,
            icon_size=18,
            width=inner_width,
            height=40,
            tooltip="展开导航",
            on_click=toggle_sidebar,
        )
    else:
        header = ft.Stack(
            width=inner_width,
            height=40,
            controls=[
                ft.Container(
                    content=font_text(
                        "测试执行器",
                        size=15,
                        weight=ft.FontWeight.BOLD,
                        text_align=ft.TextAlign.CENTER,
                        no_wrap=True,
                    ),
                    alignment=ft.Alignment.CENTER,
                    width=inner_width,
                    height=40,
                ),
                ft.Container(
                    content=shad.IconButton(
                        icon=shad.LucideIcons.PANEL_LEFT_CLOSE,
                        variant=shad.ButtonVariant.GHOST,
                        icon_size=16,
                        width=26,
                        height=26,
                        tooltip="折叠导航",
                        on_click=toggle_sidebar,
                    ),
                    alignment=ft.Alignment.CENTER_RIGHT,
                    width=inner_width,
                    height=40,
                ),
            ],
        )

    return ft.View(
        route="/",  # fixed key — no transition animation between top-level pages
        can_pop=False,
        controls=[
            shad.Theme(
                content=ft.Row(
                    [
                        ft.Container(
                            width=sidebar_width,
                            padding=ft.Padding.symmetric(
                                horizontal=8, vertical=12
                            ),
                            content=ft.Column(
                                [
                                    header,
                                    shad.Separator(
                                        margin=ft.Margin.symmetric(vertical=6)
                                    ),
                                    *nav_buttons,
                                ],
                                spacing=4,
                                tight=True,
                            ),
                        ),
                        shad.Separator(vertical=True, margin=0),
                        ft.Container(content=outlet, expand=True, padding=20),
                    ],
                    expand=True,
                    vertical_alignment=ft.CrossAxisAlignment.STRETCH,
                ),
                expand=True,
            ),
        ],
    )


@ft.component
def App():
    return ft.Router(
        routes=[
            ft.Route(
                component=RootLayout,
                outlet=True,
                children=[
                    ft.Route(index=True, component=TestView),
                    ft.Route(path="plan", component=PlanView),
                    ft.Route(path="task", component=TaskView),
                    ft.Route(path="script", component=ScriptView),
                    ft.Route(path="notify", component=NotifyView),
                ],
            ),
        ],
        manage_views=True,
    )


def main(page: ft.Page):
    app_log.setup()
    page.title = "测试执行器"
    page.theme = ft.Theme(font_family=APP_FONT_FAMILY)
    page.dark_theme = ft.Theme(font_family=APP_FONT_FAMILY)
    # 管理员权限由打包清单（flet pack --uac-admin）保证：双击启动即弹 UAC，
    # 授权后进程以管理员身份运行，python 测试脚本全程继承，不再弹任何授权框。
    try:
        single_instance.acquire()
    except RuntimeError as ex:  # 只允许一个执行器在线（多开争用 CANoe 与数据文件）
        _show_startup_error(page, str(ex))
        return
    except Exception as ex:  # 防御：锁机制自身出错也不崩溃会话
        app_log.get_logger(__name__).exception("单实例锁获取失败")
        _show_startup_error(page, f"单实例锁获取失败，启动中止：{type(ex).__name__}: {ex}")
        return
    page.render_views(App)


def _show_startup_error(page: ft.Page, message: str, title: str = "无法启动") -> None:
    page.show_dialog(
        shad.Dialog(
            modal=True,
            variant=shad.DialogVariant.ALERT,
            title=ft.Text(title),
            content=ft.Text(message, selectable=True),
            actions=[
                Button(
                    "知道了",
                    on_click=lambda e: page.pop_dialog(),
                )
            ],
        )
    )


if __name__ == "__main__":
    ft.run(main)
