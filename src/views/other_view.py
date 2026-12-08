import flet as ft


@ft.component
def OtherView():
    return ft.Column(
        [
            ft.Text("其他", size=28, weight=ft.FontWeight.BOLD),
            ft.Text("这里是其他页面的内容。"),
        ],
        spacing=12,
    )
