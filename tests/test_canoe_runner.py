"""CANoe 执行器测试：app 用假件替代，校验对 py_canoe 的调用序列与结果口径。

执行逻辑完全对齐参考脚本 DA804_APP_UWB_NBU_Smoke_Test.py 的 run()：
每个模块一轮 open -> start_measurement -> execute(enable_test_cases)
-> get_result -> stop_measurement -> 等 5s；不扫描、用例 key 直接给出模块与用例名。
"""

import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from models import ExecResult, Task
from services.canoe import canoe_parser, canoe_runner


@pytest.fixture(autouse=True)
def _canoe_not_running(monkeypatch):
    """默认桩掉“CANoe 是否在运行”探测与进程扫描：测试不得依赖台架真实状态。"""
    monkeypatch.setattr(canoe_parser, "_canoe_running", lambda: False)
    monkeypatch.setattr(canoe_parser, "_canoe_process_running", lambda: False)
    yield


class FakeApp:
    """记录调用序列的假 CANoe app（替代 py_canoe.CANoe）。"""

    def __init__(self, results=None):
        self.results = results or {}
        self.calls = []
        self.fail_start = False

    def open(self, cfg, timeout=None):
        self.calls.append(("open", cfg, timeout))

    def start_measurement(self, timeout=None):
        self.calls.append(("start_measurement", timeout))
        if self.fail_start:
            raise RuntimeError("license required")

    def stop_measurement(self, timeout=None):
        self.calls.append(("stop_measurement", timeout))

    def set_configuration_modified(self, flag):
        self.calls.append(("set_configuration_modified", flag))

    def set_environment_variable_value(self, name, value):
        self.calls.append(("env", name, value))

    def execute_test_module(self, module_name, enable_test_cases=None, **kw):
        self.calls.append(("execute", module_name, list(enable_test_cases or [])))
        return True

    def get_test_module_result(self, module_name):
        self.calls.append(("get_result", module_name))
        return self.results.get(module_name, {"test_cases": []})

    attached = False

    def attach_to_active_application(self):
        self.calls.append(("attach",))
        return self.attached

    def quit(self):
        self.calls.append(("quit",))


def _task(keys):
    return Task(name="t1", script_path="D:/cfg/x.cfg", case_keys=set(keys))


def _pats(*names):
    return [canoe_runner._case_pattern(n) for n in names]


def _result(cases, verdict_name="Passed", report_path=""):
    return {
        "test_cases": cases,
        "verdict": 1,
        "verdict_name": verdict_name,
        "report": {"generated_full_name": report_path} if report_path else {},
    }


def test_plan_from_keys_uses_first_and_last_segment():
    """key 首段=模块名、末段=用例名（中间测试组忽略）；非法 key 只告警。"""
    slog = []
    plan = canoe_runner._plan_from_keys(
        ["Mod A/G1/c1", "Mod A/c3", "Mod A/G2/c1", "Mod B/c9", "BadKey"],
        slog.append,
    )
    assert plan == {"Mod A": ["c1", "c3"], "Mod B": ["c9"]}  # 同名用例去重
    assert any("无法解析" in line for line in slog)


def test_run_one_module_follows_reference_flow(monkeypatch):
    """调用顺序与参考 run() 一致：open -> start -> execute -> result -> stop。"""
    monkeypatch.setattr(canoe_runner, "STOP_INTERVAL_S", 0)  # 不真等 5s
    app = FakeApp(
        results={
            "Mod A": _result(
                [
                    {"name": "c1", "verdict": 1, "verdict_name": "Passed"},
                    {"name": "c2", "verdict": 0, "verdict_name": "NotAvailable"},
                    {"name": "c3", "verdict": 1, "verdict_name": "Passed"},
                ],
                report_path="R:/report.html",
            )
        }
    )
    res = canoe_runner._run_one_module(
        app, "D:/cfg/x.cfg", "Mod A", ["c1", "c3"], [], lambda _line: None
    )
    assert [c[0] for c in app.calls] == [
        "open", "start_measurement", "execute", "get_result", "stop_measurement",
    ]
    # open/start/stop 显式给足 30s 超时（部署版库默认 5s 会假失败）
    assert ("open", "D:/cfg/x.cfg", 30) in app.calls
    assert ("start_measurement", 30) in app.calls
    assert ("stop_measurement", 30) in app.calls
    # 固定 enable：只把勾选用例（精确匹配模式）传给 enable_test_cases；未勾选的 c2=NotAvailable 计跳过
    assert ("execute", "Mod A", _pats("c1", "c3")) in app.calls
    assert res.ok and res.report_path == "R:/report.html" and res.passed == 2


def test_result_counting_matches_reference_summary(monkeypatch):
    """统计口径与参考 get_summary 一致：NotAvailable=跳过、Passed=通过、其它=失败。"""
    monkeypatch.setattr(canoe_runner, "STOP_INTERVAL_S", 0)
    app = FakeApp(
        results={
            "Mod A": _result(
                [
                    {"name": "c1", "verdict": 1, "verdict_name": "Passed"},
                    {"name": "c2", "verdict": 2, "verdict_name": "Failed"},
                    {"name": "c3", "verdict": 0, "verdict_name": "NotAvailable"},
                ]
            )
        }
    )
    lines = []
    res = canoe_runner._run_one_module(
        app, "D:/cfg/x.cfg", "Mod A", ["c1", "c2", "c9"], [], lines.append
    )
    assert (res.passed, res.failed, res.total) == (1, 1, 2)  # 跳过不计总数
    assert not res.ok
    assert "c2(Failed)" in res.message and "跳过(未勾选) 1" in res.message
    assert res.failed_case_names == ["c2"]
    # 勾选但无结果的 c9：只告警不算失败
    assert any("c9" in line for line in lines)
    assert (res.passed, res.failed) == (1, 1)


def test_run_one_module_env_vars_injected(monkeypatch):
    monkeypatch.setattr(canoe_runner, "STOP_INTERVAL_S", 0)
    from models import ParamKind, ParamSource, TaskParam

    app = FakeApp(results={"Mod A": _result([{"name": "c1", "verdict": 1}])})
    params = [
        TaskParam(name="CONST_X", value="1"),
        TaskParam(name="VAR_Y", value=""),
        TaskParam(name="--nofarm", source=ParamSource.OPTION, kind=ParamKind.FLAG, value="true"),
    ]
    res = canoe_runner._run_one_module(
        app, "D:/cfg/x.cfg", "Mod A", ["c1"], params, lambda _line: None
    )
    assert ("env", "CONST_X", "1") in app.calls
    assert not any(c[0] == "env" and c[1] in ("VAR_Y", "--nofarm") for c in app.calls)
    kinds = [c[0] for c in app.calls]
    assert kinds.index("start_measurement") < kinds.index("env") < kinds.index("execute")
    assert res.ok


def test_run_canoe_task_end_to_end(monkeypatch, tmp_path):
    """整体流程：key 直接给出模块/用例 -> 逐模块 -> 汇总；产物路径 + finally 清理。"""
    monkeypatch.setattr(canoe_runner, "STOP_INTERVAL_S", 0)
    monkeypatch.setattr("os.path.isfile", lambda p: True)  # 假 cfg 路径
    monkeypatch.setattr(canoe_runner, "_canoe_log_dir", lambda task: str(tmp_path))

    app = FakeApp(
        results={
            "Mod A": _result(
                [{"name": "c1", "verdict": 1}], report_path="R:/a.html"
            ),
            "Mod B": _result([{"name": "c9", "verdict": 1}], report_path="R:/b.html"),
        }
    )
    fake_mod = types.ModuleType("py_canoe")
    fake_mod.CANoe = lambda py_canoe_log_dir=None, clean_gen_py_cache=None: app
    monkeypatch.setitem(sys.modules, "py_canoe", fake_mod)

    logs = []
    task = _task(["Mod A/G1/c1", "Mod B/c9"])
    res = canoe_runner.run_canoe_task(task, [], logs.append)

    assert isinstance(res, ExecResult)
    assert res.ok and (res.passed, res.failed, res.total) == (2, 0, 2)
    assert res.report_path == "R:/a.html；R:/b.html"  # 各模块报告，按模块序收集
    assert res.log_dir == str(tmp_path)
    # 每模块一轮完整会话（模块按名字排序，顺序确定）
    executes = [c for c in app.calls if c[0] == "execute"]
    assert executes == [("execute", "Mod A", _pats("c1")), ("execute", "Mod B", _pats("c9"))]
    # finally 清理：勾选不写回 cfg + quit（py_canoe 无 close，quit 即关闭）
    assert ("set_configuration_modified", False) in app.calls
    kinds = [c[0] for c in app.calls]
    assert kinds[-1] == "quit"


def test_run_canoe_task_aborts_when_canoe_running(monkeypatch, tmp_path):
    """默认不触碰用户的 CANoe：发现正在运行的 CANoe 时直接中止任务，
    绝不强制退出、绝不执行任何测试模块、也不创建任何 COM 会话。"""
    monkeypatch.setattr(canoe_parser, "_canoe_running", lambda: True)
    monkeypatch.setattr(canoe_runner, "STOP_INTERVAL_S", 0)
    monkeypatch.setattr("os.path.isfile", lambda p: True)
    monkeypatch.setattr(canoe_runner, "_canoe_log_dir", lambda task: str(tmp_path))

    app = FakeApp(results={"Mod A": _result([{"name": "c1", "verdict": 1}])})
    fake_mod = types.ModuleType("py_canoe")
    fake_mod.CANoe = lambda py_canoe_log_dir=None, clean_gen_py_cache=None: app
    monkeypatch.setitem(sys.modules, "py_canoe", fake_mod)

    res = canoe_runner.run_canoe_task(_task(["Mod A/c1"]), [], lambda _line: None)

    assert app.calls == []  # 探测不创建 COM 会话；不 quit 用户的 CANoe、不执行任何模块
    assert not res.ok and "正在运行" in res.message


def test_run_canoe_task_stops_on_cancel(monkeypatch, tmp_path):
    """取消后不再启动任何测试模块，任务结果标记取消原因。"""
    monkeypatch.setattr(canoe_runner, "STOP_INTERVAL_S", 0)
    monkeypatch.setattr("os.path.isfile", lambda p: True)
    monkeypatch.setattr(canoe_runner, "_canoe_log_dir", lambda task: str(tmp_path))
    monkeypatch.setattr(canoe_runner.run_control, "is_cancelled", lambda: True)

    app = FakeApp(results={"Mod A": _result([{"name": "c1", "verdict": 1}])})
    fake_mod = types.ModuleType("py_canoe")
    fake_mod.CANoe = lambda py_canoe_log_dir=None, clean_gen_py_cache=None: app
    monkeypatch.setitem(sys.modules, "py_canoe", fake_mod)

    res = canoe_runner.run_canoe_task(_task(["Mod A/c1"]), [], lambda _line: None)

    kinds = [c[0] for c in app.calls]
    assert "execute" not in kinds  # 取消后不启动任何测试模块
    assert not res.ok and "已取消" in res.message


def test_run_canoe_task_quits_canoe_when_module_fails(monkeypatch, tmp_path):
    """模块执行异常时仍在 finally 中退出 CANoe，避免后续 pytest 任务的 Open 因 COM 口被占用而失败。"""
    monkeypatch.setattr(canoe_runner, "STOP_INTERVAL_S", 0)
    monkeypatch.setattr("os.path.isfile", lambda p: True)
    monkeypatch.setattr(canoe_runner, "_canoe_log_dir", lambda task: str(tmp_path))

    app = FakeApp(results={})

    def boom(module_name, enable_test_cases=None, **kw):
        raise RuntimeError("selection failed")

    app.execute_test_module = boom
    fake_mod = types.ModuleType("py_canoe")
    fake_mod.CANoe = lambda py_canoe_log_dir=None, clean_gen_py_cache=None: app
    monkeypatch.setitem(sys.modules, "py_canoe", fake_mod)

    res = canoe_runner.run_canoe_task(_task(["Mod A/c1"]), [], lambda _line: None)

    assert not res.ok and "selection failed" in res.message
    assert [c[0] for c in app.calls][-1] == "quit"


def test_case_pattern_selects_only_its_own_case_despite_metacharacters():
    """用例名含 [ ] ( ) * 等字符时，py_canoe 仍只启用该用例本身（不被当 glob/正则解释）。"""
    from py_canoe.core.configuration import Configuration

    names = ["TC[1]", "CAN_[FD]_x", "TC(a)", "Test*x", "TC_001", "TC_0011"]
    for name in names:
        pattern = canoe_runner._case_pattern(name)
        matched = [n for n in names if Configuration._match_test_case_name(n, pattern)]
        assert matched == [name]


def test_run_canoe_task_all_skipped_fails(monkeypatch, tmp_path):
    """成功 = 无失败且有通过：全跳过（未勾选）不算成功。"""
    monkeypatch.setattr(canoe_runner, "STOP_INTERVAL_S", 0)
    monkeypatch.setattr("os.path.isfile", lambda p: True)
    monkeypatch.setattr(canoe_runner, "_canoe_log_dir", lambda task: str(tmp_path))
    app = FakeApp(results={"Mod A": _result([{"name": "c1", "verdict": 0}])})
    fake_mod = types.ModuleType("py_canoe")
    fake_mod.CANoe = lambda py_canoe_log_dir=None, clean_gen_py_cache=None: app
    monkeypatch.setitem(sys.modules, "py_canoe", fake_mod)

    res = canoe_runner.run_canoe_task(_task(["Mod A/c1"]), [], lambda _line: None)
    assert not res.ok and res.passed == 0 and res.failed == 0


def test_canoe_log_dir_anchored_to_data_dir(monkeypatch, tmp_path):
    """日志目录锚定代码目录 data/，不随启动 CWD 漂移。"""
    from services.common import paths

    monkeypatch.setattr(paths, "DATA_DIR", tmp_path / "data")
    monkeypatch.chdir(tmp_path)  # 模拟从其他目录启动
    d = Path(canoe_runner._canoe_log_dir(_task(["Mod A/c1"])))
    assert d.is_relative_to(tmp_path / "data" / "canoe_logs")
    assert d.is_dir()
