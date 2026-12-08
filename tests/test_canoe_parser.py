"""CANoe 测试工程解析的测试（模拟 py_canoe 包装接口，不需要安装 Vector CANoe）。"""

from pathlib import Path

import pytest

from services.canoe_parser import NoTestDataError, _build_script, parse_canoe_cfg


class FakeCase:
    """模拟 py_canoe 的 TestCase。"""

    def __init__(self, name, title=""):
        self.name = name
        self.title = title


class FakeModule:
    """模拟 py_canoe 的 TestModule 包装。"""

    def __init__(self, name, full_name="", cases=None):
        self.name = name
        self.full_name = full_name
        self._cases = cases or []
        # 模拟健康版本可取 Sequence：探测通过后才走 get_all_test_cases
        # （CANoe 18.5 类型库缺该属性时解析器会跳过官方入口走强类型回退）
        self.sequence = object()

    def get_all_test_cases(self):
        return {c.name: c for c in self._cases}


class FakeFolder:
    """模拟 py_canoe 的 TestSetupFolder（含 items 集合）。"""

    def __init__(self, items):
        self.name = "folder"
        self.items = items


class FakeItems:
    """模拟 py_canoe 的 TestSetupItems（item() 自动包装）。"""

    def __init__(self, wrapped):
        self._wrapped = wrapped

    def item(self):
        return list(self._wrapped)


class FakeEnv:
    """模拟 py_canoe 的 TestEnvironment；modules=None 表示 TestModules 集合缺失。"""

    def __init__(self, modules=None, items=None):
        self._modules = modules
        self.items = items

    def get_all_test_modules(self):
        if self._modules is None:
            raise AttributeError("object has no attribute 'TestModules'")
        return self._modules


class FakeConfiguration:
    def __init__(self, environments):
        self._environments = environments

    def get_test_environments(self):
        return self._environments


class FakeApp:
    def __init__(self, environments):
        self.configuration = FakeConfiguration(environments)

    # 守卫：解析只读静态配置，绝不能把工程“跑起来”
    def start_measurement(self):
        raise AssertionError("解析不应启动 measurement")

    def execute_test_module(self, *args, **kwargs):
        raise AssertionError("解析不应执行测试模块")

    def execute_all_test_modules_in_test_env(self, *args, **kwargs):
        raise AssertionError("解析不应执行测试环境")

    def execute_all_test_configurations(self, *args, **kwargs):
        raise AssertionError("解析不应执行测试配置")


def test_build_script_maps_hierarchy():
    module = FakeModule(
        "DiagModule",
        r"C:\proj\Diag.can",
        [FakeCase("tc_001", title="诊断会话"), FakeCase("tc_002", title="故障读取")],
    )
    app = FakeApp({"SmokeEnv": FakeEnv(modules={"DiagModule": module})})
    script = _build_script(Path(r"C:\proj\demo.cfg"), app)

    assert script.name == "demo"
    assert script.description == "CANoe 测试工程"
    assert script.path == Path(r"C:\proj\demo.cfg")

    module_set = script.cases[0]  # 模块直接挂顶层（≈ pytest 的单个 py 文件）
    assert module_set.title == "DiagModule"
    assert [c.name for c in module_set.cases] == ["tc_001", "tc_002"]
    assert module_set.cases[0].description == "诊断会话"


def test_module_without_cases_becomes_single_case():
    app = FakeApp({"Env": FakeEnv(modules={"EmptyModule": FakeModule("EmptyModule")})})
    script = _build_script(Path("demo.cfg"), app)
    module_set = script.cases[0]
    assert [c.name for c in module_set.cases] == ["EmptyModule"]


def test_parse_rejects_non_cfg():
    with pytest.raises(ValueError):
        parse_canoe_cfg("not_a_cfg.txt")


# ---- 多来源容错合并（TestModules 缺失时走 env.items 官方包装） ----


def test_fallback_reads_env_items_when_test_modules_missing():
    """TestModules 集合缺失（CANoe 18.5 常见）时，走 env.items 官方包装。"""
    module = FakeModule(
        "SecModule",
        r"C:\proj\sec.can",
        [FakeCase("tc_a", title="用例A"), FakeCase("tc_b")],
    )
    env = FakeEnv(modules=None, items=FakeItems([module]))  # get_all_test_modules 抛异常
    app = FakeApp({"TestEnvironment": env})
    script = _build_script(Path("demo.cfg"), app)

    module_set = script.cases[0]
    assert module_set.title == "SecModule"
    assert [c.name for c in module_set.cases] == ["tc_a", "tc_b"]
    assert module_set.cases[0].description == "用例A"


def test_folder_items_recursed():
    """文件夹中的模块也能递归找到。"""
    inner = FakeModule("InnerModule", cases=[FakeCase("tc_x")])
    folder = FakeFolder(FakeItems([inner]))
    env = FakeEnv(modules=None, items=FakeItems([folder]))
    app = FakeApp({"Env": env})
    script = _build_script(Path("demo.cfg"), app)

    module_set = script.cases[0]
    assert module_set.title == "InnerModule"
    assert [c.name for c in module_set.cases] == ["tc_x"]


def test_same_module_deduped_across_sources():
    """两个来源都有同一模块时按名字去重。"""
    m1 = FakeModule("Mod", cases=[FakeCase("tc_1")])
    m2 = FakeModule("Mod", cases=[FakeCase("tc_1"), FakeCase("tc_2")])
    env = FakeEnv(modules={"Mod": m1}, items=FakeItems([m2]))
    app = FakeApp({"Env": env})
    script = _build_script(Path("demo.cfg"), app)
    assert len(script.cases) == 1  # 模块级去重（顶层即模块）


def test_no_data_raises_no_test_data_error():
    with pytest.raises(NoTestDataError):
        _build_script(Path("empty.cfg"), FakeApp({}))
    with pytest.raises(NoTestDataError):
        _build_script(
            Path("empty.cfg"),
            FakeApp({"Env": FakeEnv(modules={}, items=FakeItems([]))}),
        )


def test_compat_shim_rescues_broken_wrap(monkeypatch):
    """py_canoe 包装读不到用例时，经兼容垫片拿到真实用例。"""
    broken = FakeModule("Mod")  # get_all_test_cases 为空（模拟 ITestSetupItem 包装）
    monkeypatch.setattr(
        "services.canoe_parser._compat_fetch_cases",
        lambda m: [("组A", "", [("tc_fix", "修复后", [])])],
    )
    app = FakeApp({"Env": FakeEnv(modules={"Mod": broken})})
    script = _build_script(Path("demo.cfg"), app)

    module_set = script.cases[0]
    group = module_set.cases[0]  # 测试组保留为嵌套 CaseSet
    assert group.title == "组A"
    assert [c.name for c in group.cases] == ["tc_fix"]
    assert group.cases[0].description == "修复后"


def test_module_cases_skips_official_api_without_sequence(monkeypatch):
    """CANoe 18.5 缺 sequence 属性时跳过 get_all_test_cases（其必刷 ERROR 日志），直接走回退。"""
    from services import canoe_parser

    class BrokenModule:
        name = "M"
        called = False

        @property
        def sequence(self):
            raise AttributeError("object has no attribute 'sequence'")

        def get_all_test_cases(self):
            BrokenModule.called = True
            return {}

    monkeypatch.setattr(
        canoe_parser, "_compat_fetch_cases", lambda m: [("tc", "", [])]
    )
    nodes = canoe_parser._module_cases(BrokenModule())
    assert not BrokenModule.called  # 官方入口未被惊动，不产生 ERROR 日志
    assert nodes == [("tc", "", [])]
