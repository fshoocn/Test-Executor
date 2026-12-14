import flet as ft

from services import app_log, elevation, single_instance
from views import NotifyView, PlanView, ScriptView, TaskView, TestView

# (route path, nav label, icon) — index 0 is the index route "/"
NAV_ITEMS = [
    ("/", "测试", ft.Icons.BUG_REPORT_OUTLINED),
    ("/plan", "计划", ft.Icons.CALENDAR_MONTH_OUTLINED),
    ("/task", "任务", ft.Icons.CHECKLIST),
    ("/script", "脚本", ft.Icons.CODE),
    ("/notify", "通知", ft.Icons.NOTIFICATIONS_OUTLINED),
]


@ft.component
def RootLayout():
    outlet = ft.use_route_outlet()

    selected = 0
    for i, (path, _, _) in enumerate(NAV_ITEMS):
        if ft.is_route_active(path):
            selected = i
            break

    def on_nav_change(e):
        ft.context.page.navigate(NAV_ITEMS[e.control.selected_index][0])

    return ft.View(
        route="/",  # fixed key — no transition animation between top-level pages
        can_pop=False,
        controls=[
            ft.Row(
                [
                    ft.NavigationRail(
                        selected_index=selected,
                        label_type=ft.NavigationRailLabelType.ALL,
                        min_width=30,
                        max_width=50,
                        destinations=[
                            ft.NavigationRailDestination(
                                icon=icon,
                                selected_icon=icon,
                                label=label,
                            )
                            for _, label, icon in NAV_ITEMS
                        ],
                        on_change=on_nav_change,
                    ),
                    ft.VerticalDivider(width=1),
                    ft.Container(content=outlet, expand=True, padding=20),
                ],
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
    page.title = "冒烟测试"
    # 启动时一次性获取管理员权限：之后执行的 python 脚本全部继承管理员
    # 身份，测试过程（可能无人值守）中不再弹出任何授权框。
    if not elevation.is_admin():
        if elevation.relaunch_elevated():
            try:
                page.window.close()  # 已发起提权重启，退出当前非管理员实例
            except Exception:
                import os

                os._exit(0)
            return
        # 用户拒绝 UAC：继续无管理员运行（需要管理员的用例会被跳过）
        app_log.get_logger(__name__).warning("未获取管理员权限，继续无管理员运行")
        _show_startup_error(
            page,
            "未获取管理员权限，继续运行时需要管理员的测试用例会被跳过。\n"
            "如需完整执行，请关闭后重新启动并在 UAC 弹窗中选择“是”。",
            title="权限不足",
        )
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
        ft.AlertDialog(
            modal=True,
            title=ft.Text(title),
            content=ft.Text(message, selectable=True),
        )
    )


if __name__ == "__main__":
    ft.run(main)