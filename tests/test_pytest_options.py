"""pytest 自定义选项发现与时间变量解析测试。"""

from datetime import datetime

from models import ParamKind
from services.pytest_options import (
    available_options,
    expand_time_variables,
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


def test_builtin_options_are_available_with_discovered_options():
    custom = parse_help(_HELP)
    names = [option.name for option in available_options(custom)]

    assert "--html" in names
    assert "--self-contained-html" in names
    assert "-v" in names
    assert "--nofarm" in names
    assert "--car-model" in names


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
