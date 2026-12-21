"""脚本导入扩展接口。

新脚本类型只需注册一个 :class:`ScriptImporter`（选择方式 + 解析函数），
脚本页“新建脚本”菜单和导入流程自动接入，无需修改页面代码。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from models import Script
from services.canoe import canoe_parser
from services.common import app_log
from services.scripts import pytest_parser

logger = app_log.get_logger(__name__)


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


def importer_for_path(path: Path | str | None) -> ScriptImporter:
    """按路径扩展名匹配导入器；普通文件夹默认视为 pytest。"""
    suffix = Path(path).suffix.lower().removeprefix(".") if path else ""
    if suffix:
        for importer in _importers:
            if suffix in importer.extensions:
                return importer
    return find("pytest") or _importers[0]


def _parse_pytest_with_options(folder: Path) -> Script:
    """解析 pytest 脚本：用例树 + 自定义选项一次解析好。

    选项来自脚本目录的 ``pytest --help``（conftest 的 pytest_addoption），
    随脚本保存；任务编辑时直接使用，无需再手动“发现选项”。
    发现失败不阻塞用例导入（``options`` 留 None，任务编辑时自动补解析）。
    """
    from services.scripts import pytest_options

    script = pytest_parser.parse_pytest_folder(folder)
    try:
        script.options = pytest_options.discover(folder)
    except Exception:
        logger.exception("发现 pytest 选项失败（用例照常导入，选项稍后自动补解析）：%s", folder)
        script.options = None
    return script


register(
    ScriptImporter(
        kind="pytest",
        label="pytest",
        parse=_parse_pytest_with_options,
        pick="folder",
        pick_title="选择 pytest 测试用例文件夹",
        busy_message="正在解析 pytest 测试用例与自定义选项…",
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
        busy_message="正在打开 CANoe 工程并读取测试模块…",
    )
)
