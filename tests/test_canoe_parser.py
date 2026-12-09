"""CANoe 测试工程解析的测试（模拟 py_canoe 包装接口，不需要安装 Vector CANoe）。"""

import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from services import canoe_parser
from services.canoe_parser import (
    NoTestDataError,
    _build_script,
    _module_cases,
    _sequence_tree_cases,
    create_canoe_session,
    parse_canoe_cfg,
)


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
        self.reads = 0

    def get_test_environments(self):
        self.reads += 1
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


def test_create_canoe_session_cleans_gen_py_cache_only_once(monkeypatch):
    """同进程后续会话不得再清理 gen_py：否则 COM 包装失效，用例枚举为空。"""
    calls = []

    class FakeCANoe:
        def __init__(self, **kwargs):
            calls.append(kwargs)

    mod_canoe = types.ModuleType("py_canoe")
    mod_canoe.CANoe = FakeCANoe
    monkeypatch.setitem(sys.modules, "py_canoe", mod_canoe)
    monkeypatch.setattr(canoe_parser, "_gen_py_cleaned", False)

    canoe_parser.create_canoe_session("log")
    canoe_parser.create_canoe_session("log")

    assert [c["clean_gen_py_cache"] for c in calls] == [True, False]


def test_module_without_cases_does_not_create_fake_leaf():
    app = FakeApp({"Env": FakeEnv(modules={"EmptyModule": FakeModule("EmptyModule")})})
    with pytest.raises(NoTestDataError):
        _build_script(Path("demo.cfg"), app)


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


# ---- 测试组层级（Sequence 树读取，测试组不再被拍平） ----


class FakeSeqItem:
    """模拟 Sequence 中的 TestSequenceItem（测试组或测试用例）。"""

    def __init__(self, name, title="", is_group=False, children=None):
        self.Name = name
        self.Title = title
        self._is_group = is_group
        self.Sequence = FakeSequence(children or []) if is_group else ""


class FakeSequence(list):
    @property
    def Count(self):
        return len(self)


def _fake_cast(item, interface):
    if interface in ("ITestGroup", "ITestCase"):
        return item
    raise TypeError(interface)


def test_sequence_tree_keeps_test_groups():
    """Sequence 树读取保留测试组层级（get_all_test_cases 会把组拍平）。"""
    group = FakeSeqItem(
        "x2701",
        is_group=True,
        children=[FakeSeqItem("tc_001"), FakeSeqItem("tc_002")],
    )
    module = SimpleNamespace(sequence=FakeSequence([group]))

    nodes = _sequence_tree_cases(module, cast=_fake_cast)

    assert nodes == [("x2701", "", [("tc_001", "", []), ("tc_002", "", [])])]


def test_build_script_preserves_nested_sequence_groups(monkeypatch):
    """从解析入口映射时保留 CANoe 测试组及子组层级。"""
    group = FakeSeqItem(
        "x2701",
        is_group=True,
        children=[
            FakeSeqItem(
                "x2705",
                is_group=True,
                children=[FakeSeqItem("tc_001", title="诊断会话")],
            )
        ],
    )
    module = FakeModule("DiagModule", r"C:\proj\Diag.can")
    module.sequence = FakeSequence([group])
    monkeypatch.setattr("win32com.client.CastTo", _fake_cast)
    app = FakeApp({"Env": FakeEnv(modules={"DiagModule": module})})

    script = _build_script(Path("demo.cfg"), app)

    module_set = script.cases[0]
    group_set = module_set.cases[0]
    subgroup_set = group_set.cases[0]
    assert (group_set.title, subgroup_set.title) == ("x2701", "x2705")
    assert [(case.name, case.description) for case in subgroup_set.cases] == [
        ("tc_001", "诊断会话")
    ]


def test_module_cases_prefers_tree_over_flat(monkeypatch):
    """有测试组层级时优先树结果，不被扁平接口拍平（回归：x2701/x2705/x2709 丢失）。"""
    from services import canoe_parser

    monkeypatch.setattr(
        canoe_parser,
        "_sequence_tree_cases",
        lambda m: [("x2701", "", [("tc_1", "", [])])],
    )
    module = FakeModule("Mod", cases=[FakeCase("tc_flat")])

    assert _module_cases(module) == [("x2701", "", [("tc_1", "", [])])]


# ---- parse_canoe_cfg：可见模式打开、加载未就绪绝不读数据 ----


def _install_fake_py_canoe(
    monkeypatch,
    *,
    opened=True,
    full_name="",
    loaded_full_name="",
    environments=None,
    attached=False,
):
    """把假 py_canoe.CANoe 会话塞进 sys.modules，返回取实例的函数。"""
    holder = {}

    class FakeConfiguration:
        def __init__(self):
            self.full_name = loaded_full_name
            self._environments = environments or {}
            self.reads = 0

        def get_test_environments(self):
            self.reads += 1
            return self._environments

    class FakeApplication:
        def __init__(self):
            self.full_name = full_name
            self.configuration = FakeConfiguration()
            self.closed = False

        def close(self):
            self.closed = True

    class FakeCANoe:
        def __init__(self, clean_gen_py_cache=False, **kwargs):
            self.open_kwargs = None
            self.quit_timeouts = []
            self.application = FakeApplication()
            self._opened = opened
            self._attached = attached
            self.clean_gen_py_cache = clean_gen_py_cache
            holder["app"] = self

        def attach_to_active_application(self):
            return self._attached

        def open(self, cfg, **kwargs):
            self.open_kwargs = {"cfg": cfg, **kwargs}
            if self._opened:
                self.application.configuration.full_name = str(Path(cfg).resolve())
            return self._opened

        def quit(self, timeout=None):
            self.quit_timeouts.append(timeout)
            return True

    mod_canoe = types.ModuleType("py_canoe")
    mod_canoe.CANoe = FakeCANoe
    monkeypatch.setitem(sys.modules, "py_canoe", mod_canoe)
    return lambda: holder["app"]


def test_parse_opens_with_gui_and_refuses_unloaded_config(monkeypatch):
    """启用 COM 事件可见打开；加载未就绪时报错，绝不读取残缺用例数据。"""
    from services import canoe_parser

    get_app = _install_fake_py_canoe(monkeypatch, opened=False)
    monkeypatch.setattr(canoe_parser, "OPEN_GRACE_S", 0)

    with pytest.raises(RuntimeError, match="超时"):
        parse_canoe_cfg(Path("demo.cfg"))

    app = get_app()
    assert app.open_kwargs["visible"] is True  # 不再无头模式
    assert app.application.configuration.reads == 0  # 未就绪不读数据
    assert app.quit_timeouts == [canoe_parser.QUIT_TIMEOUT_S]


def test_parse_reads_after_load_completes_in_grace(monkeypatch):
    """open 超时但工程随后就绪（FullName 就位）时照常解析。"""
    from services import canoe_parser

    module = FakeModule("Mod", cases=[FakeCase("tc_1")])
    get_app = _install_fake_py_canoe(
        monkeypatch,
        opened=False,
        loaded_full_name=str(Path("demo.cfg").resolve()),
        environments={"Env": FakeEnv(modules={"Mod": module})},
    )
    monkeypatch.setattr(canoe_parser, "OPEN_GRACE_S", 0)

    script = parse_canoe_cfg(Path("demo.cfg"))

    app = get_app()
    assert script.cases[0].title == "Mod"
    assert app.application.configuration.reads == 1  # 确认就绪后才读取


def test_parse_attaches_to_already_loaded_configuration(monkeypatch):
    """目标工程已打开时不再调用 Open，解析后仍退出 CANoe 释放 COM 口。"""
    from services import canoe_parser

    module = FakeModule("Mod", cases=[FakeCase("tc_1")])
    target = str(Path("demo.cfg").resolve())
    get_app = _install_fake_py_canoe(
        monkeypatch,
        opened=True,
        loaded_full_name=target,
        environments={"Env": FakeEnv(modules={"Mod": module})},
        attached=True,
    )

    script = parse_canoe_cfg(Path("demo.cfg"))

    app = get_app()
    assert app.open_kwargs is None
    assert app.quit_timeouts == [canoe_parser.QUIT_TIMEOUT_S]  # 附着也退出，不占 COM 口
    assert script.cases[0].title == "Mod"
    assert app.application.configuration.reads == 1


def test_wait_configuration_loaded_uses_configuration_full_name(monkeypatch):
    """不能把 CANoe Application.FullName（可执行文件路径）误当成配置路径。"""
    from services import canoe_parser

    target = Path("demo.cfg")
    app = SimpleNamespace(
        application=SimpleNamespace(
            full_name=r"C:\CANoe64.exe",
            configuration=SimpleNamespace(full_name=str(target.resolve())),
        )
    )

    assert canoe_parser._wait_configuration_loaded(app, target, 0)


# ---- 解析完成后必须退出 CANoe（不占 COM 口） ----


def test_parse_quits_canoe_even_on_failure(monkeypatch):
    """解析失败（未加载完成）也必须退出 CANoe，不能残留占用 COM 口。"""
    from services import canoe_parser

    get_app = _install_fake_py_canoe(monkeypatch, opened=False)
    monkeypatch.setattr(canoe_parser, "OPEN_GRACE_S", 0)

    with pytest.raises(RuntimeError):
        parse_canoe_cfg(Path("demo.cfg"))

    assert get_app().quit_timeouts == [canoe_parser.QUIT_TIMEOUT_S]


def test_quit_canoe_falls_back_to_bare_quit_without_timeout_kw(monkeypatch):
    """旧版 py_canoe 的 quit() 不接受 timeout 参数时回退裸调用。"""
    calls = []

    class LegacyCANoe:
        application = SimpleNamespace()

        def quit(self):
            calls.append("quit")

    canoe_parser._quit_canoe(LegacyCANoe())
    assert calls == ["quit"]


def test_quit_canoe_detaches_com_when_quit_fails():
    """quit 失败时至少 close() 断开 COM 会话，且不向外抛异常。"""
    closed = []

    class BrokenCANoe:
        application = SimpleNamespace(close=lambda: closed.append(True))

        def quit(self, timeout=None):
            raise RuntimeError("com gone")

    canoe_parser._quit_canoe(BrokenCANoe())
    assert closed == [True]
