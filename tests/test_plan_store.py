"""测试计划实体、持久化与环境变量合并的测试。"""

from pathlib import Path

from models import EnvParam, FailureAction, ParamKind, Task, TestPlan
from services import plan_service, plan_store
from services.json_store import JsonListStore


def _sample_plan() -> TestPlan:
    return TestPlan(
        name="冒烟计划",
        description="一轮冒烟测试",
        task_names=["登录测试", "支付测试"],
        notify_channels=["飞书告警群"],
        params=[
            EnvParam(name="BASE_URL", kind=ParamKind.VARIABLE, value="http://127.0.0.1"),
            EnvParam(name="THREADS", kind=ParamKind.CONSTANT, value="4"),
        ],
        task_failure={"登录测试": FailureAction.CONTINUE},
    )


def test_per_task_failure_action():
    """失败处理按任务独立设置；未设置默认停止；兼容旧的计划级字段。"""
    plan = TestPlan(
        task_names=["A", "B"], task_failure={"A": FailureAction.CONTINUE}
    )
    assert plan.failure_action("A") == FailureAction.CONTINUE
    assert plan.failure_action("B") == FailureAction.STOP  # 未设置默认失败即停

    # 往返序列化保留按任务设置
    assert TestPlan.from_dict(plan.to_dict()) == plan

    # 旧存档：计划级 on_task_failure 迁移到计划内所有任务
    legacy = TestPlan.from_dict(
        {"name": "P", "task_names": ["A", "B"], "on_task_failure": "continue"}
    )
    assert legacy.failure_action("A") == FailureAction.CONTINUE
    assert legacy.failure_action("B") == FailureAction.CONTINUE

    # 非法值回退默认
    bad = TestPlan.from_dict({"name": "P", "task_failure": {"A": "bogus"}})
    assert bad.failure_action("A") == FailureAction.STOP


def test_plan_round_trip():
    plan = _sample_plan()
    assert TestPlan.from_dict(plan.to_dict()) == plan
    assert plan.notify_channels == ["飞书告警群"]
    # 旧存档没有 notify_channels 字段：默认不勾选渠道（不发送通知）
    legacy = TestPlan.from_dict({"name": "P", "task_names": ["T"]})
    assert legacy.notify_channels == []


def test_plan_store_persists_across_reload(tmp_path, monkeypatch):
    def fresh():
        monkeypatch.setattr(
            plan_store,
            "_store",
            JsonListStore(tmp_path / "plans.json", TestPlan.from_dict),
        )

    fresh()
    plan_store.add_plan(_sample_plan())
    plan_store.update_plan(0, _sample_plan())

    # 模拟应用重启
    fresh()
    assert plan_store.get_plans() == [_sample_plan()]

    plan_store.delete_plan(0)
    fresh()
    assert plan_store.get_plans() == []


def test_same_var_name_filled_once_and_shared():
    """同一计划内多个任务的同名变量合并为一条：只填一次，所有任务共享。"""
    t1 = Task(
        name="登录测试",
        params=[
            EnvParam(name="BASE_URL", kind=ParamKind.VARIABLE),
            EnvParam(name="USER", kind=ParamKind.CONSTANT, value="admin"),
        ],
    )
    t2 = Task(
        name="支付测试",
        params=[
            EnvParam(name="BASE_URL", kind=ParamKind.VARIABLE),
            EnvParam(name="ORDER", kind=ParamKind.VARIABLE),
        ],
    )
    plan = TestPlan(name="P", task_names=["登录测试", "支付测试"])
    params = plan_service.plan_params(plan, [t1, t2])
    names = [p.name for p in params]
    assert names.count("BASE_URL") == 1  # 同名只一条
    assert names == ["BASE_URL", "USER", "ORDER"]

    # 计划内填写一次的值，对该名字的变量全局生效（两个任务共享同一值）
    plan.params = [EnvParam(name="BASE_URL", kind=ParamKind.VARIABLE, value="http://x")]
    shared = [p for p in plan_service.plan_params(plan, [t1, t2]) if p.name == "BASE_URL"]
    assert len(shared) == 1
    assert shared[0].value == "http://x"


def test_plan_only_includes_task_params():
    """计划的环境变量只来自任务：手工/未命名参数不纳入。"""
    plan = TestPlan(
        task_names=[],
        params=[
            EnvParam(name="NEW", kind=ParamKind.CONSTANT, value="v"),
            EnvParam(kind=ParamKind.VARIABLE),
        ],
    )
    assert plan_service.plan_params(plan, []) == []


def test_param_kind_comes_from_task():
    """类型由任务定义，计划只覆盖填写的值。"""
    task = Task(name="T", params=[EnvParam(name="MODE", kind=ParamKind.CONSTANT, value="old")])
    plan = TestPlan(
        task_names=["T"],
        params=[EnvParam(name="MODE", kind=ParamKind.VARIABLE, value="new")],
    )
    merged = plan_service.plan_params(plan, [task])
    assert len(merged) == 1
    assert merged[0].kind == ParamKind.CONSTANT  # 类型跟随任务
    assert merged[0].value == "new"  # 值来自计划内填写
