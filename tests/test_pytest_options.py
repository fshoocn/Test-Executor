"""pytest 自定义选项发现（解析 pytest --help）的测试。"""

from models import ParamKind
from services.pytest_options import parse_help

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
