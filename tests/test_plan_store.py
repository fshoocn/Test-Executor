"""测试计划实体、持久化与环境变量合并的测试。"""


from models import (
    FailureAction,
    NotificationMode,
    ParamKind,
    ParamSource,
    Task,
    TaskParam,
    TestPlan,
)
from services import plan_service, plan_store
from services.json_store import JsonListStore


def _sample_plan() -> TestPlan:
    return TestPlan(
        name="冒烟计划",
        description="一轮冒烟测试",
        task_ids=["task-login", "task-pay"],
        notify_channel_ids=["channel-feishu"],
        params=[
            TaskParam(name="BASE_URL", value="http://127.0.0.1"),
            TaskParam(name="--nofarm", source=ParamSource.OPTION, kind=ParamKind.FLAG, value="true"),
        ],
        task_failure={"task-login": FailureAction.CONTINUE},
    )


def test_per_task_failure_action():
    """失败处理按任务独立设置；未设置默认停止。"""
    plan = TestPlan(
        task_ids=["A", "B"], task_failure={"A": FailureAction.CONTINUE}
    )
    assert plan.failure_action("A") == FailureAction.CONTINUE
    assert not plan.needs_failure_action("B")
    assert plan.failure_action("B") == FailureAction.STOP

    # 往返序列化保留按任务设置
    assert TestPlan.from_dict(plan.to_dict()) == plan

    # 非法值回退默认
    bad = TestPlan.from_dict({
        "name": "P",
        "description": "",
        "task_ids": [],
        "notify_channel_ids": [],
        "notify_modes": ["plan_end"],
        "start_template": "开始模板",
        "plan_template": "汇总模板",
        "task_template": "任务模板",
        "params": [],
        "task_failure": {"A": "bogus"},
        "overrides": {},
    })
    assert bad.failure_action("A") == FailureAction.STOP


def test_plan_from_dict_tolerates_missing_fields():
    """旧存档缺字段时用默认值补齐，不得抛 KeyError 导致整个计划列表被清空。"""
    plan = TestPlan.from_dict({"name": "旧计划"})
    assert plan.name == "旧计划"
    assert plan.task_ids == []
    assert plan.notify_channel_ids == []
    assert plan.notify_modes == [NotificationMode.PLAN_END]
    assert plan.start_template and plan.plan_template and plan.task_template
    assert plan.id


def test_failure_policy_is_removed_for_last_and_single_task():
    """末任务和只有一个任务时不保留失败处理策略。"""
    last = TestPlan(
        task_ids=["A", "B"],
        task_failure={
            "A": FailureAction.CONTINUE,
            "B": FailureAction.CONTINUE,
        },
    )
    assert last.normalized_task_failure() == {"A": FailureAction.CONTINUE}
    assert "B" not in last.to_dict()["task_failure"]

    single = TestPlan(
        task_ids=["A"],
        task_failure={"A": FailureAction.CONTINUE},
    )
    assert single.normalized_task_failure() == {}
    assert single.to_dict()["task_failure"] == {}


def test_plan_round_trip():
    plan = _sample_plan()
    assert TestPlan.from_dict(plan.to_dict()) == plan
    assert plan.notify_channel_ids == ["channel-feishu"]


def test_notification_mode_and_templates_round_trip():
    """新通知模式与计划模板在存档中往返，并保留逐任务模板。"""
    plan = TestPlan(
        name="分段通知计划",
        task_ids=["A", "B"],
        notify_channel_ids=["飞书"],
        notify_modes=[
            NotificationMode.PLAN_START,
            NotificationMode.TASK_END,
            NotificationMode.PLAN_END,
        ],
        start_template="开始：{{ plan_name }}",
        plan_template="汇总：{{ plan_name }} {{ status_text }}",
        task_template="任务：{{ task_name }} {{ status_text }}",
    )

    clone = TestPlan.from_dict(plan.to_dict())

    assert clone == plan
    assert clone.notify_modes == [
        NotificationMode.PLAN_START,
        NotificationMode.TASK_END,
        NotificationMode.PLAN_END,
    ]
    assert clone.start_template == "开始：{{ plan_name }}"
    assert clone.plan_template == "汇总：{{ plan_name }} {{ status_text }}"
    assert clone.task_template == "任务：{{ task_name }} {{ status_text }}"


def test_plan_store_persists_across_reload(tmp_path, monkeypatch):
    def fresh():
        monkeypatch.setattr(
            plan_store,
            "_store",
            JsonListStore(tmp_path / "plans.json", TestPlan.from_dict),
        )

    fresh()
    plan = _sample_plan()
    plan_store.add_plan(plan)
    plan_store.update_plan(0, plan)

    # 模拟应用重启
    fresh()
    assert plan_store.get_plans() == [plan]

    plan_store.delete_plan(0)
    fresh()
    assert plan_store.get_plans() == []


def test_same_param_filled_once_and_shared():
    """同一计划内多个任务的同名参数合并为一条：只填一次，所有任务共享。"""
    t1 = Task(
        name="登录测试",
        params=[
            TaskParam(name="BASE_URL"),
            TaskParam(name="USER", value="admin"),
        ],
    )
    t2 = Task(
        name="支付测试",
        params=[
            TaskParam(name="BASE_URL"),
            TaskParam(name="ORDER"),
        ],
    )
    plan = TestPlan(name="P", task_ids=[t1.id, t2.id])
    params = plan_service.plan_params(plan, [t1, t2])
    names = [p.name for p in params]
    assert names.count("BASE_URL") == 1  # 同名只一条
    assert names == ["BASE_URL", "USER", "ORDER"]

    # 计划内填写的值覆盖任务默认值，对两个任务共享同一值
    plan.params = [TaskParam(name="BASE_URL", value="http://x")]
    shared = [p for p in plan_service.plan_params(plan, [t1, t2]) if p.name == "BASE_URL"]
    assert len(shared) == 1
    assert shared[0].value == "http://x"


def test_plan_only_includes_task_params():
    """计划的参数只来自任务：手工/未命名参数不纳入。"""
    plan = TestPlan(
        task_ids=[],
        params=[
            TaskParam(name="NEW", value="v"),
            TaskParam(),
        ],
    )
    assert plan_service.plan_params(plan, []) == []


def test_plan_tasks_follow_execution_order_and_reorder_helpers():
    """计划任务按 task_names 顺序排列，并可通过上下移或拖拽调整。"""
    a = Task(name="A")
    b = Task(name="B")
    c = Task(name="C")
    plan = TestPlan(task_ids=[c.id, a.id, b.id])

    assert [task.name for task in plan_service.plan_tasks(plan, [a, b, c])] == [
        "C",
        "A",
        "B",
    ]
    assert plan_service.move_task_by_offset(["A", "B", "C"], "B", -1) == [
        "B",
        "A",
        "C",
    ]
    assert plan_service.move_task_by_offset(["A", "B", "C"], "C", 1) == [
        "A",
        "B",
        "C",
    ]
    assert plan_service.move_task_to_target(["A", "B", "C"], "C", "A") == [
        "C",
        "A",
        "B",
    ]


def test_notification_templates_visible_only_with_selected_channels():
    """未配置渠道或计划未勾选渠道时，不显示通知模板配置。"""
    from models import NotificationChannel
    from views.plan_view import notification_templates_visible

    plan = TestPlan()
    assert not notification_templates_visible(plan, [])
    assert not notification_templates_visible(plan, [NotificationChannel(name="飞书")])

    feishu = NotificationChannel(name="飞书")
    plan.notify_channel_ids = [feishu.id]
    assert notification_templates_visible(
        plan,
        [feishu, NotificationChannel(name="企微")],
    )


def test_notify_mode_options_use_normal_text_weight():
    """通知模式下拉选项包含三种组合时机且文本不包含旧双模式文案。"""
    from views.plan_view import NOTIFY_MODE_OPTIONS

    assert [option.key for option in NOTIFY_MODE_OPTIONS] == [
        "plan_start",
        "task_end",
        "plan_end",
    ]


def test_template_help_lists_run_id_syntax_and_fixed_loop():
    """模板帮助弹窗应包含执行 ID、固定循环、算术和变量说明。"""
    from views.plan_view import NOTIFY_TEMPLATE_HELP

    assert "run_id" in NOTIFY_TEMPLATE_HELP
    assert "13 位毫秒时间戳" in NOTIFY_TEMPLATE_HELP
    assert "{% for i in [1, 2, 3]" in NOTIFY_TEMPLATE_HELP
    assert "+ - * / // %" in NOTIFY_TEMPLATE_HELP
    assert "default('默认值')" in NOTIFY_TEMPLATE_HELP
    assert "tasks[i].report_path" in NOTIFY_TEMPLATE_HELP


def test_plan_task_selector_keeps_available_tasks_visible():
    """任务选择面板必须保留固定高度和可滚动任务卡片，不因布局 collapse。"""
    from views.plan_view import _task_selection_ui

    draft = TestPlan()
    tasks = [Task(name="A", description="任务A"), Task(name="B", description="任务B")]
    cb = {
        "task_toggle": lambda e: None,
        "task_move": lambda name, offset: None,
        "task_drop": lambda source, target: None,
        "task_failure": lambda e: None,
    }
    layout = _task_selection_ui(draft, tasks, cb)

    assert layout.height == 300
    assert len(layout.controls) == 2
    assert all(panel.height == 300 for panel in layout.controls)

    available_panel = layout.controls[0]
    available_column = available_panel.content
    available_cards = available_column.controls[1]
    assert available_cards.height == 244
    assert len(available_cards.controls) == 2


def test_plan_value_overrides_task_default_and_keeps_kind():
    """形式（键值/开关）由任务定义，计划只覆盖填写的值。"""
    task = Task(
        name="T",
        params=[
            TaskParam(name="MODE", value="old"),
            TaskParam(name="--nofarm", source=ParamSource.OPTION, kind=ParamKind.FLAG, value="false"),
        ],
    )
    plan = TestPlan(
        task_ids=[task.id],
        params=[
            TaskParam(name="MODE", value="new"),
            TaskParam(name="--nofarm", source=ParamSource.OPTION, value="true"),
        ],
    )
    merged = {p.name: p for p in plan_service.plan_params(plan, [task])}
    assert merged["MODE"].value == "new"  # 值来自计划
    assert merged["--nofarm"].kind == ParamKind.FLAG  # 形式跟随任务
    assert merged["--nofarm"].value == "true"


def test_env_and_option_with_same_name_do_not_merge():
    """环境变量与 pytest 选项即使同名也是两条参数。"""
    task = Task(
        name="T",
        params=[
            TaskParam(name="X", value="env"),
            TaskParam(name="X", source=ParamSource.OPTION, value="opt"),
        ],
    )
    merged = plan_service.plan_params(TestPlan(task_ids=[task.id]), [task])
    assert [(p.source, p.value) for p in merged] == [
        (ParamSource.ENV, "env"),
        (ParamSource.OPTION, "opt"),
    ]


def test_task_run_params_precedence():
    """单任务覆盖 > 计划批量值 > 任务默认值；留空覆盖视为沿用批量值。"""
    a = Task(
        name="A",
        params=[
            TaskParam(name="BASE_URL", value="http://default"),
            TaskParam(name="--mode", source=ParamSource.OPTION, value="slow"),
        ],
    )
    b = Task(name="B", params=[TaskParam(name="BASE_URL", value="http://default")])
    plan = TestPlan(
        name="P",
        task_ids=[a.id, b.id],
        params=[TaskParam(name="BASE_URL", value="http://batch")],
        overrides={a.id: {"env:BASE_URL": "http://a"}},
    )
    run_a = {p.name: p.value for p in plan_service.task_run_params(plan, a, [a, b])}
    run_b = {p.name: p.value for p in plan_service.task_run_params(plan, b, [a, b])}
    assert run_a == {"BASE_URL": "http://a", "--mode": "slow"}
    assert run_b == {"BASE_URL": "http://batch"}  # B 没有覆盖，沿用批量值

    plan.overrides = {a.id: {"env:BASE_URL": ""}}  # 留空 = 沿用批量值
    assert plan_service.task_run_params(plan, a, [a, b])[0].value == "http://batch"

    # 覆盖随计划往返序列化保留
    plan.overrides = {a.id: {"env:BASE_URL": "http://a"}}
    assert TestPlan.from_dict(plan.to_dict()) == plan


def test_equal_defaults_are_shared_by_default():
    """所有任务默认值一致时默认共享：批量值预填该默认值，改一处全体生效。"""
    a = Task(name="A", params=[TaskParam(name="BASE_URL", value="http://x")])
    b = Task(name="B", params=[TaskParam(name="BASE_URL", value="http://x")])
    plan = TestPlan(task_ids=[a.id, b.id])

    rows = plan_service.plan_params(plan, [a, b])
    assert rows[0].value == "http://x"  # 预填共享默认值

    plan.params = [TaskParam(name="BASE_URL", value="http://batch")]
    for t in (a, b):
        values = {p.name: p.value for p in plan_service.task_run_params(plan, t, [a, b])}
        assert values["BASE_URL"] == "http://batch"


def test_differing_default_wins_over_batch_until_cleared():
    """默认值与其它任务不同的任务沿用自身默认值，不被批量值直接覆盖；
    其任务默认值留空后才沿用批量值。"""
    a = Task(name="A", params=[TaskParam(name="BASE_URL", value="http://x")])
    b = Task(name="B", params=[TaskParam(name="BASE_URL", value="http://x")])
    c = Task(name="C", params=[TaskParam(name="BASE_URL", value="http://test")])
    plan = TestPlan(
        name="P",
        task_ids=[a.id, b.id, c.id],
        params=[TaskParam(name="BASE_URL", value="http://batch")],
    )
    assert (
        plan_service.task_run_params(plan, a, [a, b, c])[0].value == "http://batch"
    )  # 默认值一致的任务共享批量值
    assert (
        plan_service.task_run_params(plan, c, [a, b, c])[0].value == "http://test"
    )  # 差异任务沿用自身默认值

    # 手动把差异任务的默认值留空 → 沿用批量值
    cleared = Task(name="C", params=[TaskParam(name="BASE_URL", value="")])
    values = plan_service.task_run_params(plan, cleared, [a, b, cleared])
    assert values[0].value == "http://batch"


def test_differing_defaults_not_prefilled_and_override_wins():
    """默认值不一致时批量值不预填（留空 = 各用默认值）；单任务覆盖仍最高。"""
    a = Task(name="A", params=[TaskParam(name="BASE_URL", value="http://x")])
    c = Task(name="C", params=[TaskParam(name="BASE_URL", value="http://test")])
    plan = TestPlan(task_ids=[a.id, c.id])

    rows = plan_service.plan_params(plan, [a, c])
    assert rows[0].value == ""  # 不预填批量值

    plan.overrides = {c.id: {"env:BASE_URL": "http://forced"}}
    values = {p.name: p.value for p in plan_service.task_run_params(plan, c, [a, c])}
    assert values["BASE_URL"] == "http://forced"

    # 两任务默认值互不相同时都不被批量值覆盖
    plan2 = TestPlan(
        name="P2",
        task_ids=[a.id, c.id],
        params=[TaskParam(name="BASE_URL", value="http://batch")],
    )
    assert plan_service.task_run_params(plan2, a, [a, c])[0].value == "http://x"
    assert plan_service.task_run_params(plan2, c, [a, c])[0].value == "http://test"
