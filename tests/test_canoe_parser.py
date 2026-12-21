"""CANoe 测试工程解析的测试（模拟 py_canoe 包装接口，不需要安装 Vector CANoe）。"""

import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from models import CaseSet, SingleCase
from services.canoe import canoe_parser
from services.canoe.canoe_parser import (
    NoTestDataError,
    _build_script,
    parse_canoe_cfg,
)


@pytest.fixture(autouse=True)
def _no_canoe_process(monkeypatch):
    """桩掉进程扫描：quit 后的“等待进程退出”在测试中立即返回。"""
    monkeypatch.setattr(canoe_parser, "_canoe_process_running", lambda: False)
    yield


def make_node(kind, name, children=(), ident=""):
    """模拟 py_canoe 的 TestTreeNode（kind 只需 name 属性，与 TestTreeNodeKind 一致）。"""
    return SimpleNamespace(
        kind=SimpleNamespace(name=kind),
        name=name,
        enabled=True,
        ident=ident,
        children=tuple(children),
    )


def make_case(name, ident=""):
    return make_node("CASE", name, ident=ident)


def make_group(name, *children):
    return make_node("GROUP", name, children)


def make_module(name, *children):
    return make_node("MODULE", name, children)


def make_folder(name, *children):
    return make_node("FOLDER", name, children)


class FakeEnv:
    """模拟 py_canoe 的 TestEnvironment；get_test_module_tree() 返回 tree。"""

    def __init__(self, tree=(), error=None):
        self._tree = list(tree)
        self._error = error

    def get_test_module_tree(self):
        if self._error is not None:
            raise self._error
        return self._tree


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


def test_build_script_maps_module_group_case_hierarchy():
    """测试模块 → 测试组 → 测试用例按 CANoe 树层级映射，组保留层级。"""
    tree = [
        make_module(
            "DiagModule",
            make_group(
                "x2701",
                make_case("tc_001", ident="DIAG-1"),
                make_group("x2705", make_case("tc_002")),
            ),
            make_case("tc_003"),
        )
    ]
    script = _build_script(Path(r"C:\proj\demo.cfg"), FakeApp({"SmokeEnv": FakeEnv(tree)}))

    assert script.name == "demo"
    assert script.description == "CANoe 测试工程"
    assert script.path == Path(r"C:\proj\demo.cfg")

    module_set = script.cases[0]  # 模块直接挂顶层（≈ pytest 的单个 py 文件）
    assert module_set.title == "DiagModule"
    group_set, top_case = module_set.cases
    assert isinstance(group_set, CaseSet) and group_set.title == "x2701"
    tc_001, subgroup = group_set.cases
    assert (tc_001.name, tc_001.description) == ("tc_001", "DIAG-1")
    assert subgroup.title == "x2705"
    assert [c.name for c in subgroup.cases] == ["tc_002"]
    assert isinstance(top_case, SingleCase) and top_case.name == "tc_003"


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
    app = FakeApp({"Env": FakeEnv([make_module("EmptyModule", make_group("empty"))])})
    with pytest.raises(NoTestDataError):
        _build_script(Path("demo.cfg"), app)


def test_parse_rejects_non_cfg():
    with pytest.raises(ValueError):
        parse_canoe_cfg("not_a_cfg.txt")


def test_folders_are_flattened_recursively():
    """文件夹递归展开，其中的模块与顶层模块一样生成 CaseSet。"""
    tree = [
        make_folder("Outer", make_folder("Inner", make_module("Deep", make_case("tc_d")))),
        make_module("Top", make_case("tc_t")),
    ]
    script = _build_script(Path("demo.cfg"), FakeApp({"Env": FakeEnv(tree)}))
    assert [s.title for s in script.cases] == ["Deep", "Top"]


def test_undefined_nodes_and_empty_groups_are_skipped():
    """非用例节点跳过，空测试组不生成空 CaseSet。"""
    tree = [
        make_module(
            "Mod",
            make_node("UNDEFINED", "weird"),
            make_group("empty_group"),
            make_case("tc_1"),
        )
    ]
    script = _build_script(Path("demo.cfg"), FakeApp({"Env": FakeEnv(tree)}))
    module_set = script.cases[0]
    assert [c.name for c in module_set.cases] == ["tc_1"]


def test_same_module_deduped_across_environments_first_wins():
    """多个测试环境出现同名模块时只保留第一个。"""
    env_a = FakeEnv([make_module("Mod", make_case("tc_1"))])
    env_b = FakeEnv([make_module("Mod", make_case("tc_1"), make_case("tc_2"))])
    script = _build_script(Path("demo.cfg"), FakeApp({"A": env_a, "B": env_b}))
    assert len(script.cases) == 1
    assert [c.name for c in script.cases[0].cases] == ["tc_1"]


def test_tree_read_error_is_raised_not_swallowed():
    """读取测试模块树失败必须原样抛出，不能被当作“无数据”掩盖。"""
    env = FakeEnv(error=RuntimeError("COM gone"))
    with pytest.raises(RuntimeError, match="COM gone"):
        _build_script(Path("demo.cfg"), FakeApp({"Env": env}))


def test_no_data_raises_no_test_data_error():
    with pytest.raises(NoTestDataError):
        _build_script(Path("empty.cfg"), FakeApp({}))
    with pytest.raises(NoTestDataError):
        _build_script(Path("empty.cfg"), FakeApp({"Env": FakeEnv(tree=[])}))


# ---- parse_canoe_cfg：可见模式打开、加载未就绪绝不读数据 ----


def _install_fake_py_canoe(
    monkeypatch,
    *,
    opened=True,
    full_name="",
    loaded_full_name="",
    environments=None,
    attached=False,
    running_before=None,
):
    """把假 py_canoe.CANoe 会话塞进 sys.modules，返回取实例的函数。

    ``running_before`` 控制 :func:`canoe_parser._canoe_running` 的探测结果
    （默认与 ``attached`` 一致）；解析只应按探测结果分支，不得把
    ``attach_to_active_application`` 当作“是否在运行”的判据。
    """
    holder = {}
    if running_before is None:
        running_before = attached
    monkeypatch.setattr(canoe_parser, "_canoe_running", lambda: running_before)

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
    from services.canoe import canoe_parser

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
    from services.canoe import canoe_parser

    get_app = _install_fake_py_canoe(
        monkeypatch,
        opened=False,
        loaded_full_name=str(Path("demo.cfg").resolve()),
        environments={"Env": FakeEnv([make_module("Mod", make_case("tc_1"))])},
    )
    monkeypatch.setattr(canoe_parser, "OPEN_GRACE_S", 0)

    script = parse_canoe_cfg(Path("demo.cfg"))

    app = get_app()
    assert script.cases[0].title == "Mod"
    assert app.application.configuration.reads == 1  # 确认就绪后才读取


def test_parse_attaches_to_already_loaded_configuration(monkeypatch):
    """目标工程已打开时不再调用 Open；解析完成关闭 CANoe（附着的实例也退出，
    不残留被打开的工程），且全程不写回工程文件。"""
    target = str(Path("demo.cfg").resolve())
    get_app = _install_fake_py_canoe(
        monkeypatch,
        opened=True,
        loaded_full_name=target,
        environments={"Env": FakeEnv([make_module("Mod", make_case("tc_1"))])},
        attached=True,
    )

    script = parse_canoe_cfg(Path("demo.cfg"))

    app = get_app()
    assert app.open_kwargs is None
    assert app.quit_timeouts == [canoe_parser.QUIT_TIMEOUT_S]  # 解析结束关闭 CANoe
    assert script.cases[0].title == "Mod"
    assert app.application.configuration.reads == 1


def test_parse_ignores_attach_probe_when_no_canoe_running(monkeypatch):
    """CANoe 未运行时必须走自行打开流程：attach 探测可能自己拉起 CANoe
    并自动恢复上次工程，绝不能误判为“已附着”而把工程留着不关。"""
    get_app = _install_fake_py_canoe(
        monkeypatch,
        opened=True,
        loaded_full_name=str(Path("demo.cfg").resolve()),
        environments={"Env": FakeEnv([make_module("Mod", make_case("tc_1"))])},
        attached=True,  # 模拟 attach 会“成功”（拉起 CANoe/恢复上次工程）
        running_before=False,  # 但解析前 CANoe 并未在运行
    )

    script = parse_canoe_cfg(Path("demo.cfg"))

    app = get_app()
    assert app.open_kwargs is not None  # 走自行打开流程，不做附着读取
    assert app.quit_timeouts == [canoe_parser.QUIT_TIMEOUT_S]  # 读取完成后关闭
    assert script.cases[0].title == "Mod"


def test_parse_refuses_to_hijack_running_canoe_with_other_project(monkeypatch):
    """用户 CANoe 正使用其它工程时：不 Open 抢占（会替换用户工程）、不退出其
    会话（中止解析且保持原状），只断开 COM 并报错。"""

    get_app = _install_fake_py_canoe(
        monkeypatch,
        opened=True,
        loaded_full_name="",  # 目标工程未加载
        attached=True,
    )

    with pytest.raises(RuntimeError, match="正在运行"):
        parse_canoe_cfg(Path("demo.cfg"))

    app = get_app()
    assert app.open_kwargs is None  # 不抢占用户打开的工程
    assert app.quit_timeouts == []  # 不退出用户的 CANoe
    assert app.application.closed  # 只断开 COM 会话


def test_wait_configuration_loaded_uses_configuration_full_name(monkeypatch):
    """不能把 CANoe Application.FullName（可执行文件路径）误当成配置路径。"""
    from services.canoe import canoe_parser

    target = Path("demo.cfg")
    app = SimpleNamespace(
        application=SimpleNamespace(
            full_name=r"C:\CANoe64.exe",
            configuration=SimpleNamespace(full_name=str(target.resolve())),
        )
    )

    assert canoe_parser._wait_configuration_loaded(app, target, 0)


# ---- 解析完成后必须退出 CANoe（附着的实例也退出，不残留打开的工程） ----


def test_parse_quits_canoe_even_on_failure(monkeypatch):
    """解析失败（未加载完成）也必须退出 CANoe，不能残留占用 COM 口。"""
    from services.canoe import canoe_parser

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

    canoe_parser.quit_canoe(LegacyCANoe())
    assert calls == ["quit"]


def test_quit_canoe_detaches_com_when_quit_fails():
    """quit 失败时至少 close() 断开 COM 会话，且不向外抛异常。"""
    closed = []

    class BrokenCANoe:
        application = SimpleNamespace(close=lambda: closed.append(True))

        def quit(self, timeout=None):
            raise RuntimeError("com gone")

    canoe_parser.quit_canoe(BrokenCANoe())
    assert closed == [True]


def test_detach_canoe_never_quits():
    """detach_canoe 只断开 COM 会话：不 quit、不影响用户的 CANoe 会话。"""
    calls = []

    class AttachedCANoe:
        application = SimpleNamespace(close=lambda: calls.append("close"))

        def quit(self, timeout=None):
            calls.append("quit")

    canoe_parser.detach_canoe(AttachedCANoe())
    assert calls == ["close"]


def test_canoe_process_running_uses_module_file_name(monkeypatch):
    """进程探测必须用 GetModuleFileNameEx 取可执行文件名（GetModuleBaseName 在 pywin32 中不存在）。"""
    import sys
    import types

    monkeypatch.undo()  # 撤销 autouse 桩，测试真实实现

    class FakeHandle:
        pass

    win32api = types.ModuleType("win32api")
    win32api.OpenProcess = lambda access, inherit, pid: FakeHandle()
    win32api.CloseHandle = lambda handle: None
    win32process = types.ModuleType("win32process")
    win32process.EnumProcesses = lambda: [1, 2]
    win32process.GetModuleFileNameEx = lambda handle, index: (
        r"C:\Program Files\Vector CANoe 17\Exec64\CANoe64.exe"
    )

    monkeypatch.setitem(sys.modules, "win32api", win32api)
    monkeypatch.setitem(sys.modules, "win32process", win32process)

    assert canoe_parser._canoe_process_running() is True


def test_quit_canoe_waits_until_process_gone(monkeypatch):
    """quit 后必须等 CANoe 进程真正退出（COM 控制权释放）才返回，
    否则下一个任务自带的 CANoe Open 会撞上垂死实例报 com_error。"""
    states = iter([True, True, False])  # 进程滞后 2 次轮询才消失
    monkeypatch.setattr(canoe_parser, "_canoe_process_running", lambda: next(states))

    class OKCanoe:
        application = SimpleNamespace()

        def quit(self, timeout=None):
            return True

    logs = []
    canoe_parser.quit_canoe(OKCanoe(), logs.append)
    assert not any("未在" in line for line in logs)  # 等到进程消失，无告警


def test_quit_canoe_warns_when_process_lingers(monkeypatch):
    """CANoe 进程迟迟不退出：等待超时后明确告警（不静默交棒）。"""
    monkeypatch.setattr(canoe_parser, "_canoe_process_running", lambda: True)
    monkeypatch.setattr(canoe_parser, "EXIT_WAIT_S", 0)

    class OKCanoe:
        application = SimpleNamespace()

        def quit(self, timeout=None):
            return True

    logs = []
    canoe_parser.quit_canoe(OKCanoe(), logs.append)
    assert any("未在" in line and "退出" in line for line in logs)
