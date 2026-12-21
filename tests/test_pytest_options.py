"""pytest 自定义选项发现与时间变量解析测试。"""

from datetime import datetime

import pytest

from models import ParamKind
from services.scripts.pytest_options import (
    available_options,
    expand_time_variables,
    grouped_options,
    parse_help,
    resolve_param_value,
)

_HELP = """\
usage: pytest [options] [file_or_dir] [file_or_dir] [...]

Custom options:
  --nofarm              使用非Farm环境
  --project-name=PROJECT_NAME
                        测试项目名称
  --car-model={N801A,N801AM,P801A}
                        车型配置名称，默认使用N801AM
  --mbf-dir=MBF_DIR     刷写MBF文件地址

  [pytest] ini-options in the first pytest.ini|tox.ini|setup.cfg|pyproject.toml file found:

  markers (linelist):   Register new markers for test functions
"""


def test_parse_flags_values_and_choices():
    opts = {o.name: o for o in parse_help(_HELP)}
    assert list(opts) == ["--nofarm", "--project-name", "--car-model", "--mbf-dir"]

    assert opts["--nofarm"].kind == ParamKind.FLAG
    assert opts["--nofarm"].help == "使用非Farm环境"

    assert opts["--project-name"].kind == ParamKind.VALUE
    assert opts["--project-name"].choices == []
    assert opts["--project-name"].help == "测试项目名称"  # 说明在下一行

    assert opts["--car-model"].choices == ["N801A", "N801AM", "P801A"]
    assert opts["--car-model"].help == "车型配置名称，默认使用N801AM"

    assert opts["--mbf-dir"].kind == ParamKind.VALUE
    assert opts["--mbf-dir"].help == "刷写MBF文件地址"


def test_no_custom_options_section_returns_empty():
    assert parse_help("usage: pytest\n\n[pytest] ini-options:\n  markers\n") == []


def test_discover_raises_when_conftest_fails_to_load(monkeypatch):
    """pytest 9 对 conftest 加载失败只发告警（返回码仍为 0）：不得当作
    “无自定义选项”，必须报错并提取底层原因（如脚本依赖缺失）。"""
    from services.common import python_runtime
    from services.scripts import pytest_options

    monkeypatch.setattr(python_runtime, "pytest_python", lambda: "python")
    calls = []

    class Result:
        def __init__(self, returncode, stdout, stderr):
            self.returncode = returncode
            self.stdout = stdout
            self.stderr = stderr

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if len(calls) > 1:  # 第二次运行仅用于提取底层原因
            return Result(
                1,
                "",
                "Traceback (most recent call last):\n  ...\n"
                "ModuleNotFoundError: No module named 'paramiko'\n\n"
                "The above exception was the direct cause of the following exception:\n",
            )
        return Result(
            0,
            "usage: pytest [options]\n"
            "warning : PytestConfigWarning: could not load initial conftests: x/conftest.py\n",
            "",
        )

    monkeypatch.setattr(pytest_options.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError, match="paramiko"):
        pytest_options.discover("somewhere")
    assert len(calls) == 2


def test_builtin_options_are_available_with_discovered_options():
    custom = parse_help(_HELP)
    names = [option.name for option in available_options(custom)]

    assert "--html" in names
    assert "--self-contained-html" in names
    assert "-v" in names
    assert "--nofarm" in names
    assert "--car-model" in names


def test_grouped_options_separates_custom_and_builtin():
    """自定义与内置分组展示：互不混入，同名以脚本声明为准。"""
    custom, builtin = grouped_options(parse_help(_HELP))

    assert [o.name for o in custom] == ["--nofarm", "--project-name", "--car-model", "--mbf-dir"]
    builtin_names = [o.name for o in builtin]
    assert "--html" in builtin_names and "-v" in builtin_names
    assert not any(name in builtin_names for name in ("--nofarm", "--car-model"))

    # 同名选项：脚本声明占位，内置组不再重复
    shadowing = parse_help("Custom options:\n  --tb=TB\n                        自定义 tb\n")
    custom, builtin = grouped_options(shadowing)
    assert [o.name for o in custom] == ["--tb"]
    assert custom[0].help == "自定义 tb"
    assert "--tb" not in [o.name for o in builtin]


def test_grouped_options_without_discovery_is_builtin_only():
    custom, builtin = grouped_options(None)
    assert custom == []
    assert "--html" in [o.name for o in builtin]


def test_resolve_named_datetime_variables():
    now = datetime(2026, 12, 10, 10, 20, 11)

    assert resolve_param_value(
        r"Reports\{key}_{datetime}.html",
        now=now,
        context={"task_name": "Key", "key": "Key"},
    ) == r"Reports\Key_20261210_102011.html"
    assert resolve_param_value(
        "{{ iso_date }}_{{ iso_time }}",
        now=now,
    ) == "2026-12-10_10-20-11"


def test_resolve_strftime_and_custom_format_variables():
    now = datetime(2026, 12, 10, 10, 20, 11)

    assert resolve_param_value(
        r"Reports\Key_%Y%m%d_%H%M%S.html",
        now=now,
    ) == r"Reports\Key_20261210_102011.html"
    assert resolve_param_value(
        "{datetime:%Y-%m-%d_%H-%M-%S}",
        now=now,
    ) == "2026-12-10_10-20-11"
    assert expand_time_variables("${date}_${time}", now=now) == "20261210_102011"


def test_unknown_variable_is_preserved():
    now = datetime(2026, 12, 10, 10, 20, 11)
    assert resolve_param_value("Reports\\{unknown}.html", now=now) == "Reports\\{unknown}.html"
