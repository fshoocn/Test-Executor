"""脚本导入器的测试：pytest 导入时一次解析好自定义选项。"""

from models import PytestOption, Script
from services.scripts import pytest_options, script_importers


def test_pytest_import_discovers_options(monkeypatch, tmp_path):
    """导入 pytest 脚本：用例解析后立即解析自定义选项并随脚本保存。"""
    monkeypatch.setattr(
        script_importers.pytest_parser,
        "parse_pytest_folder",
        lambda f: Script(name="s", path=f),
    )
    monkeypatch.setattr(
        pytest_options, "discover", lambda f: [PytestOption(name="--car-model")]
    )

    script = script_importers._parse_pytest_with_options(tmp_path)

    assert [o.name for o in script.options] == ["--car-model"]


def test_pytest_import_options_failure_keeps_cases(monkeypatch, tmp_path):
    """选项发现失败不阻塞用例导入：options 留 None（任务编辑时自动补解析）。"""
    monkeypatch.setattr(
        script_importers.pytest_parser,
        "parse_pytest_folder",
        lambda f: Script(name="s", path=f),
    )

    def boom(f):
        raise RuntimeError("pytest --help 失败")

    monkeypatch.setattr(pytest_options, "discover", boom)

    script = script_importers._parse_pytest_with_options(tmp_path)

    assert script.name == "s" and script.options is None
