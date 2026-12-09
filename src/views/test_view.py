"""测试页面：展示测试计划的执行情况——每个任务的执行状态、总体执行
情况和执行过程日志（实时刷新）。"""

import flet as ft
import flet_shadcn_ui as shad

from models import RunStatus
from services import run_store

_STATUS_LABELS = {
    RunStatus.PENDING: "待执行",
    RunStatus.RUNNING: "执行中",
    RunStatus.PASSED: "通过",
    RunStatus.FAILED: "失败",
    RunStatus.STOPPED: "已停止",
    RunStatus.SKIPPED: "跳过",
}

_STATUS_COLORS = {
    RunStatus.PASSED: ft.Colors.GREEN,
    RunStatus.FAILED: ft.Colors.RED,
    RunStatus.RUNNING: ft.Colors.BLUE,
    RunStatus.STOPPED: ft.Colors.ORANGE,
    RunStatus.SKIPPED: ft.Colors.GREY,
    RunStatus.PENDING: ft.Colors.GREY,
}


def _status_text(status: RunStatus) -> ft.Text:
    return ft.Text(
        _STATUS_LABELS.get(status, status.value),
        size=13,
        color=_STATUS_COLORS.get(status, ft.Colors.GREY),
        weight=ft.FontWeight.BOLD,
    )


@ft.component
def TestView():
    tick, set_tick = ft.use_state(0)
    sub_ref = ft.use_ref(None)
    if sub_ref.current is None:
        sub_ref.current = lambda: set_tick(lambda prev: prev + 1)
        run_store.subscribe(sub_ref.current)

    run = run_store.get_current()

    content: list[ft.Control] = [
        ft.Text("测试", size=28, weight=ft.FontWeight.BOLD),
    ]

    if run is None:
        content.append(
            ft.Text("暂无执行记录，可在“计划”页点击“执行”发起测试。", color=ft.Colors.GREY)
        )
    else:
        done, total = run.progress
        content.append(
            ft.Row(
                [
                    ft.Text(
                        f"计划：{run.plan_name}",
                        size=18,
                        weight=ft.FontWeight.BOLD,
                        expand=True,
                    ),
                    _status_text(run.status),
                ],
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            )
        )
        content.append(
            ft.Text(
                f"总体进度：{done}/{total} 个任务"
                f"　开始：{run.started_at}"
                f"{'　结束：' + run.finished_at if run.finished_at else ''}",
                size=13,
                color=ft.Colors.GREY,
            )
        )
        if run.log_file:
            content.append(
                ft.Text(
                    f"日志文件：{run.log_file}",
                    size=12,
                    color=ft.Colors.GREY,
                    selectable=True,
                )
            )
        content.append(
            shad.Table(
                columns=[
                    shad.TableColumn("任务", width=220),
                    shad.TableColumn("状态", width=110),
                    shad.TableColumn("用例（通过/失败/总）", width=180),
                    shad.TableColumn("耗时(秒)", width=100),
                    shad.TableColumn("报告/日志", width=230),
                    shad.TableColumn("说明", fill=True),
                ],
                rows=[
                    shad.TableRow(
                        cells=[
                            shad.TableCell(t.name),
                            shad.TableCell(_status_text(t.status)),
                            shad.TableCell(f"{t.passed} / {t.failed} / {t.total}"),
                            shad.TableCell(f"{t.duration:g}"),
                            shad.TableCell(
                                ft.Column(
                                    [
                                        ft.Row(
                                            [
                                                ft.Text(
                                                    t.report_path or "—",
                                                    size=11,
                                                    no_wrap=True,
                                                    selectable=True,
                                                )
                                            ],
                                            scroll=ft.ScrollMode.AUTO,
                                        ),
                                        ft.Row(
                                            [
                                                ft.Text(
                                                    t.log_dir or "—",
                                                    size=11,
                                                    no_wrap=True,
                                                    selectable=True,
                                                )
                                            ],
                                            scroll=ft.ScrollMode.AUTO,
                                        ),
                                    ],
                                    spacing=0,
                                )
                            ),
                            shad.TableCell(t.message),
                        ]
                    )
                    for t in run.tasks
                ],
            )
        )
        content.append(ft.Text("执行日志", size=16, weight=ft.FontWeight.BOLD))
        log_lines = run.logs or ["（暂无日志）"]
        max_lines = 500  # 只渲染最近 500 行，避免长日志拖慢界面
        if len(log_lines) > max_lines:
            log_lines = [
                f"…（仅显示最近 {max_lines} 行，共 {len(log_lines)} 行）…",
                *log_lines[-max_lines:],
            ]
        content.append(
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text(
                            "\n".join(log_lines),
                            size=12,
                            font_family="Consolas",
                            selectable=True,
                        )
                    ],
                    scroll=ft.ScrollMode.AUTO,
                    auto_scroll=True,
                ),
                height=320,
                border=ft.Border.all(1, ft.Colors.GREY_300),
                border_radius=8,
                padding=10,
            )
        )

    return ft.Column(content, spacing=12, expand=True, scroll=ft.ScrollMode.AUTO)
