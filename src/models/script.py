"""脚本实体类。"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path

from .case import Case
from .ids import new_id
from .task import ParamKind, TaskParam


@dataclass
class PytestOption:
    """pytest 自定义选项（导入脚本时从 ``pytest --help`` 解析并随脚本保存）。"""

    __test__ = False  # 防止 pytest 把本实体当作测试类收集

    name: str = ""
    kind: ParamKind = ParamKind.VALUE
    choices: list[str] = field(default_factory=list)
    help: str = ""

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "kind": self.kind.value,
            "choices": list(self.choices),
            "help": self.help,
        }

    @classmethod
    def from_dict(cls, data: dict) -> PytestOption:
        try:
            kind = ParamKind(data.get("kind"))
        except ValueError:
            kind = ParamKind.VALUE
        return cls(
            name=data.get("name", ""),
            kind=kind,
            choices=list(data.get("choices", [])),
            help=data.get("help", ""),
        )


@dataclass
class Script:
    """脚本：名字、描述、文件夹或文件路径、case 信息、pytest 自定义选项、预设参数模板。

    ``options`` 仅 pytest 脚本有值：``None`` 表示尚未解析（旧存档），
    空列表表示已解析且无自定义选项；CANoe 脚本恒为 ``None``。
    ``param_template`` 为预设参数模板（导入脚本时配置）：创建测试任务时
    自动带出这些参数，可在任务中微调。
    """

    id: str = field(default_factory=new_id)  # 稳定标识（与名称/列表索引解耦）
    name: str = ""
    description: str = ""
    path: Path | None = None
    cases: list[Case] = field(default_factory=list)
    options: list[PytestOption] | None = None
    param_template: list[TaskParam] = field(default_factory=list)

    def param_template_copy(self) -> list[TaskParam]:
        """预设参数模板的独立副本（任务创建时带出，按需微调）。"""
        return [replace(p, choices=list(p.choices)) for p in self.param_template]

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "path": str(self.path) if self.path is not None else None,
            "cases": [c.to_dict() for c in self.cases],
            "options": (
                [o.to_dict() for o in self.options] if self.options is not None else None
            ),
            "param_template": [p.to_dict() for p in self.param_template],
        }

    @classmethod
    def from_dict(cls, data: dict) -> Script:
        raw_options = data.get("options")
        return cls(
            id=data.get("id") or new_id(),
            name=data.get("name", ""),
            description=data.get("description", ""),
            path=Path(data["path"]) if data.get("path") else None,
            cases=[Case.from_dict(c) for c in data.get("cases", [])],
            options=(
                [PytestOption.from_dict(d) for d in raw_options]
                if raw_options is not None
                else None
            ),
            param_template=[
                TaskParam.from_dict(d) for d in data.get("param_template", [])
            ],
        )
