import flet as ft

from services import app_log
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
    page.render_views(App)


if __name__ == "__main__":
    ft.run(main)