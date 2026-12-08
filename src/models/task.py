"""任务实体类：任务关联一个脚本、筛选用例集合和环境变量参数。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class ParamKind(str, Enum):
    """环境变量参数的类型。"""

    CONSTANT = "constant"  # 常量：值固定
    VARIABLE = "variable"  # 变量：下发测试计划时填写


@dataclass
class EnvParam:
    """环境变量参数：名字、类型（常量/变量）、值。"""

    name: str = ""
    kind: ParamKind = ParamKind.CONSTANT
    value: str = ""

    def to_dict(self) -> dict:
        return {"name": self.name, "kind": self.kind.value, "value": self.value}

    @classmethod
    def from_dict(cls, data: dict) -> "EnvParam":
        return cls(
            name=data.get("name", ""),
            kind=ParamKind(data.get("kind", ParamKind.CONSTANT.value)),
            value=data.get("value", ""),
        )


@dataclass
class Task:
    """任务：名字、描述、关联的一个脚本、筛选用例、环境变量参数。"""

    name: str = ""
    description: str = ""
    script_name: str = ""  # 关联脚本的名字（冗余保存，脚本删除后仍可识别）
    script_path: str = ""  # 关联脚本的路径（在 script_store 中定位脚本）
    case_keys: list[str] = field(default_factory=list)  # 筛选的用例（"文件/类/用例名"）
    params: list[EnvParam] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "script_name": self.script_name,
            "script_path": self.script_path,
            "case_keys": list(self.case_keys),
            "params": [p.to_dict() for p in self.params],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Task":
        return cls(
            name=data.get("name", ""),
            description=data.get("description", ""),
            script_name=data.get("script_name", ""),
            script_path=data.get("script_path", ""),
            case_keys=list(data.get("case_keys", [])),
            params=[EnvParam.from_dict(p) for p in data.get("params", [])],
        )
