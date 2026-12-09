"""Case 实体类：测试用例相关的数据模型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class TestResult(str, Enum):
    """单条 case 的测试结果。"""

    __test__ = False  # 防止 pytest 把本枚举当作测试类收集

    NOT_RUN = "not_run"
    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"
    SKIPPED = "skipped"


@dataclass
class Case:
    """Case 基类，记录 case 的公共信息。"""

    name: str = ""
    description: str = ""

    def to_dict(self) -> dict:
        return {"type": "base", "name": self.name, "description": self.description}

    @classmethod
    def from_dict(cls, data: dict) -> "Case":
        kind = data.get("type", "case")
        if kind == "set":
            return CaseSet(
                name=data.get("name", ""),
                description=data.get("description", ""),
                title=data.get("title", ""),
                cases=[Case.from_dict(c) for c in data.get("cases", [])],
            )
        if kind == "base":
            return Case(
                name=data.get("name", ""),
                description=data.get("description", ""),
            )
        return SingleCase(
            name=data.get("name", ""),
            description=data.get("description", ""),
            tags=list(data.get("tags", [])),
            result=TestResult(data.get("result", TestResult.NOT_RUN.value)),
        )


@dataclass
class SingleCase(Case):
    """单条 case：名字、标签、描述（继承）、测试结果。"""

    tags: list[str] = field(default_factory=list)
    result: TestResult = TestResult.NOT_RUN

    def to_dict(self) -> dict:
        return {
            "type": "case",
            "name": self.name,
            "description": self.description,
            "tags": list(self.tags),
            "result": self.result.value,
        }


@dataclass
class CaseSet(Case):
    """测试 case 集合：标题、多条 case（也可以嵌套子集合）。"""

    title: str = ""
    cases: list[Case] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "type": "set",
            "name": self.name,
            "description": self.description,
            "title": self.title,
            "cases": [c.to_dict() for c in self.cases],
        }


def count_cases(cases: list[Case]) -> int:
    """递归统计用例数（集合内嵌套的子集合按其中的用例计）。"""
    return sum(count_cases(c.cases) if isinstance(c, CaseSet) else 1 for c in cases)
