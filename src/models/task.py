"""任务实体类：任务关联一个脚本、筛选用例集合和执行参数（默认值）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .ids import new_id


class ParamSource(str, Enum):
    """参数的来源（作用方式）。"""

    ENV = "env"  # 环境变量：注入 pytest 进程的 os.environ
    OPTION = "option"  # pytest 命令行选项：追加到 pytest 命令行


class CaseMode(str, Enum):
    """任务执行用例的范围模式。"""

    ALL = "all"  # 执行脚本当前全部用例（动态跟随脚本变化）
    SELECTED = "selected"  # 仅执行 case_keys 中勾选的用例


class ParamKind(str, Enum):
    """参数的形式。"""

    VALUE = "value"  # 键值：--name=value（环境变量恒为键值）
    FLAG = "flag"  # 开关：为 true 时追加 --name（仅 pytest 选项）


@dataclass
class TaskParam:
    """执行参数：来源（环境变量/pytest 选项）、形式（键值/开关）、名字、默认值。

    - 开关的值为 ``"true"`` / ``"false"``；
    - ``choices`` 为选项声明的可选值（来自 pytest --help 的 ``{A,B}``），为空则自由输入。
    """

    name: str = ""
    source: ParamSource = ParamSource.ENV
    kind: ParamKind = ParamKind.VALUE
    value: str = ""
    choices: list[str] = field(default_factory=list)

    @property
    def key(self) -> tuple[str, str]:
        """同名合并的键：来源 + 名字（环境变量与同名选项互不影响）。"""
        return (self.source.value, self.name)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "source": self.source.value,
            "kind": self.kind.value,
            "value": self.value,
            "choices": list(self.choices),
        }

    @classmethod
    def from_dict(cls, data: dict) -> TaskParam:
        return cls(
            name=data.get("name", ""),
            source=_enum_or(ParamSource, data.get("source"), ParamSource.ENV),
            kind=_enum_or(ParamKind, data.get("kind"), ParamKind.VALUE),
            value=data.get("value", ""),
            choices=list(data.get("choices", [])),
        )


def _enum_or(enum_cls, raw, default):
    """解析枚举值；缺失或非法（如旧版本存档）时回退默认值。"""
    try:
        return enum_cls(raw)
    except ValueError:
        return default


@dataclass
class Task:
    """任务：名字、描述、关联的一个脚本、筛选用例、环境变量参数。

    ``timeout_s`` 为执行超时（秒）：``None`` 或 ``0`` 都表示**不限制**，
    正整数为限时秒数。
    """

    id: str = field(default_factory=new_id)  # 稳定标识（与名称/列表索引解耦）
    name: str = ""
    description: str = ""
    script_id: str = ""  # 关联脚本的稳定标识
    script_name: str = ""  # 关联脚本的名字（冗余保存，脚本删除后仍可识别）
    script_path: str = ""  # 关联脚本的路径（在 script_store 中定位脚本）
    case_keys: list[str] = field(default_factory=list)  # 筛选的用例（"文件/类/用例名"）
    case_mode: CaseMode | None = None  # 用例范围：全部用例 / 仅勾选用例
    params: list[TaskParam] = field(default_factory=list)
    timeout_s: int | None = None  # 执行超时（秒）；None/0=不限制

    def __post_init__(self) -> None:
        if self.case_mode is None:
            # 未显式指定时按旧数据形态推断：无 key 视为全部用例，有 key 视为筛选。
            self.case_mode = CaseMode.ALL if not self.case_keys else CaseMode.SELECTED
        elif not isinstance(self.case_mode, CaseMode):
            try:
                self.case_mode = CaseMode(self.case_mode)
            except ValueError:
                self.case_mode = CaseMode.SELECTED

    @property
    def effective_timeout_s(self) -> int:
        """实际生效的超时秒数（``0`` 表示不限制；留空即不限制）。"""
        return self.timeout_s or 0

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "script_id": self.script_id,
            "script_name": self.script_name,
            "script_path": self.script_path,
            "case_keys": list(self.case_keys),
            "case_mode": self.case_mode.value,
            "params": [p.to_dict() for p in self.params],
            "timeout_s": self.timeout_s,
        }

    @classmethod
    def from_dict(cls, data: dict) -> Task:
        timeout_s = data.get("timeout_s")
        try:
            timeout_s = int(timeout_s) if timeout_s is not None else None
        except (TypeError, ValueError):
            timeout_s = None
        raw_mode = data.get("case_mode")
        case_mode: CaseMode | None
        try:
            case_mode = CaseMode(raw_mode) if raw_mode is not None else None
        except ValueError:
            case_mode = None
        return cls(
            id=data.get("id") or new_id(),
            name=data.get("name", ""),
            description=data.get("description", ""),
            script_id=data.get("script_id", ""),
            script_name=data.get("script_name", ""),
            script_path=data.get("script_path", ""),
            case_keys=list(data.get("case_keys", [])),
            case_mode=case_mode,
            params=[TaskParam.from_dict(p) for p in data.get("params", [])],
            timeout_s=timeout_s,
        )
