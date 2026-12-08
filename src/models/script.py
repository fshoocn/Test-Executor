"""脚本实体类。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .case import Case


@dataclass
class Script:
    """脚本：名字、描述、文件夹或文件路径、case 信息。"""

    name: str = ""
    description: str = ""
    path: Path | None = None
    cases: list[Case] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "path": str(self.path) if self.path is not None else None,
            "cases": [c.to_dict() for c in self.cases],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Script":
        return cls(
            name=data.get("name", ""),
            description=data.get("description", ""),
            path=Path(data["path"]) if data.get("path") else None,
            cases=[Case.from_dict(c) for c in data.get("cases", [])],
        )
