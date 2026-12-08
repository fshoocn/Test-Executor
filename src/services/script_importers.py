"""脚本导入扩展接口。

新脚本类型只需注册一个 :class:`ScriptImporter`（选择方式 + 解析函数），
脚本页“新建脚本”菜单和导入流程自动接入，无需修改页面代码。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from models import Script
from services import canoe_parser, pytest_parser


@dataclass(frozen=True)
class ScriptImporter:
    """脚本导入器：描述一种脚本类型的选择方式与解析入口。"""

    kind: str  # 标识（pytest/canoe/...）
    label: str  # 菜单文字
    parse: Callable[[Path], Script]  # 解析入口：路径 -> Script 实体
    pick: str = "folder"  # "folder"=选择文件夹 | "files"=选择文件
    extensions: tuple[str, ...] = ()  # pick="files" 时的扩展名过滤
    pick_title: str = ""  # 选择对话框标题
    busy_message: str = "正在解析…"  # 解析期间的遮罩文案

    def import_script(self, path: Path) -> Script:
        return self.parse(Path(path))


_importers: list[ScriptImporter] = []


def register(importer: ScriptImporter) -> ScriptImporter:
    """注册脚本导入器（注册顺序 = 菜单顺序）。"""
    _importers.append(importer)
    return importer


def all_importers() -> list[ScriptImporter]:
    return list(_importers)


def find(kind: str) -> ScriptImporter | None:
    return next((i for i in _importers if i.kind == kind), None)


register(
    ScriptImporter(
        kind="pytest",
        label="pytest",
        parse=pytest_parser.parse_pytest_folder,
        pick="folder",
        pick_title="选择 pytest 测试用例文件夹",
        busy_message="正在解析 pytest 测试用例…",
    )
)

register(
    ScriptImporter(
        kind="canoe",
        label="CANoe",
        parse=canoe_parser.parse_canoe_cfg,
        pick="files",
        extensions=("cfg",),
        pick_title="选择 CANoe 工程的 cfg 文件",
        busy_message="正在打开 CANoe 工程并读取测试模块（无 GUI）…",
    )
)
