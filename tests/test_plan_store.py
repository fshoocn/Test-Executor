"""测试计划实体、持久化与环境变量合并的测试。"""

from dataclasses import replace

import flet_shadcn_ui as shad

from models import (
    CaseGate,
    CasePassRule,
    FailureAction,
    NotificationMode,
    ParamKind,
    ParamSource,
    Task,
    TaskParam,
    TestPlan,
)
from services.common.json_store import JsonListStore
from services.plans import plan_service, plan_store


def _sample_plan() -> TestPlan:
    return TestPlan(
        name="测试计划",
        description="这是一个测试计划",
        task_ids=["task-login", "task-pay"],
        notify_channel_ids=["channel-feishu"],
        params=[
            TaskParam(name="BASE_URL", value="http://127.0.0.1"),
            TaskParam(name="--nofarm", source=ParamSource.OPTION, kind=ParamKind.FLAG, value="true"),
        ],
        task_failure={"task-login": FailureAction.CONTINUE},
    )


def test_per_task_failure_action():
    """失败处理按任务独立设置；未设置默认继续。"""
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


def test_unconfigured_middle_task_defaults_to_continue():
    """新加入计划的中间任务未手动配置时默认失败不影响后续任务。"""
    plan = TestPlan(task_ids=["A", "B", "C"])
    assert plan.failure_action("A") == FailureAction.CONTINUE
    assert plan.failure_action("B") == FailureAction.CONTINUE
    assert plan.failure_action("C") == FailureAction.STOP
    assert plan.normalized_task_failure() == {}


def test_invalid_failure_action_falls_back_to_continue():
    """非法失败处理值回退为新默认：不影响后续任务。"""
    plan = TestPlan.from_dict({
        "name": "P",
        "task_ids": ["A", "B"],
        "task_failure": {"A": "bogus"},
    })
    assert plan.failure_action("A") == FailureAction.CONTINUE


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


def test_case_gate_policy_round_trip_and_normalization():
    """指定用例判定策略随计划往返，且只保留中间任务且策略为按用例判定的配置。"""
    plan = TestPlan(
        task_ids=["A", "B", "C"],
        task_failure={"A": FailureAction.CASES, "B": FailureAction.STOP},
        task_case_gate={
            "A": CaseGate(
                case_keys=["t.py/test_a", "t.py/test_b", "t.py/test_a"],
                rule=CasePassRule.ANY,
            ),
            "B": CaseGate(case_keys=["t.py/test_c"]),
            "C": CaseGate(case_keys=["t.py/test_d"]),
            "ghost": CaseGate(case_keys=["t.py/test_e"]),
        },
    )

    clone = TestPlan.from_dict(plan.to_dict())

    assert clone.case_gate("A") == CaseGate(
        case_keys=["t.py/test_a", "t.py/test_b"],
        rule=CasePassRule.ANY,
    )
    assert clone.case_gate("B") is None
    assert clone.case_gate("C") is None  # 末任务不保留策略
    assert set(clone.task_case_gate) == {"A"}
    assert clone.task_failure == {"A": FailureAction.CASES, "B": FailureAction.STOP}
    assert TestPlan.from_dict(clone.to_dict()) == clone

    bad = TestPlan.from_dict({
        "name": "P",
        "task_ids": ["A", "B"],
        "task_failure": {"A": "cases"},
        "task_case_gate": {"A": {"case_keys": ["t.py/test_a"], "rule": "bogus"}},
    })
    assert bad.case_gate("A") == CaseGate(
        case_keys=["t.py/test_a"],
        rule=CasePassRule.ALL,
    )


def test_drop_task_removes_case_gate():
    plan = TestPlan(
        task_ids=["A", "B", "C"],
        task_failure={"A": FailureAction.CASES},
        task_case_gate={"A": CaseGate(case_keys=["t.py/test_a"])},
    )

    assert plan.drop_task("A")
    assert plan.task_case_gate == {}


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
    """同一计划内多个任务的同名参数合并为一条批量值：只填一次，所有任务共享。"""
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
    params = plan_service.batch_params(plan, [t1, t2])
    names = [p.name for p in params]
    assert names.count("BASE_URL") == 1  # 同名只一条
    assert names == ["BASE_URL", "USER", "ORDER"]  # 默认值一致/均未设置 → 默认共享

    # 批量值填写后对两个任务共享同一值（留空则沿用各任务默认值）
    plan.params = [TaskParam(name="BASE_URL", value="http://x")]
    shared = [p for p in plan_service.batch_params(plan, [t1, t2]) if p.name == "BASE_URL"]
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
    assert plan_service.batch_params(plan, []) == []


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


def test_same_task_can_be_added_multiple_times_with_distinct_entry_ids():
    """同一任务可多次加入计划：task_ids 保留重复项，每次执行有独立实例 id。"""
    task = Task(name="A", params=[TaskParam(name="URL", value="http://default")])
    plan = TestPlan(task_ids=[task.id, task.id])

    assert plan.task_ids == [task.id, task.id]
    assert len(plan.task_entry_ids) == 2
    assert len(set(plan.task_entry_ids)) == 2
    assert [t.name for t in plan_service.plan_tasks(plan, [task])] == ["A", "A"]
    assert TestPlan.from_dict(plan.to_dict()) == plan


def test_entry_add_remove_and_reorder_with_duplicate_tasks():
    """按执行实例增删与排序：重复任务的各次执行可独立移动/移除。"""
    a = Task(name="A")
    b = Task(name="B")
    plan = TestPlan()
    plan, a1 = plan_service.add_task_entry(plan, a.id)
    plan, b1 = plan_service.add_task_entry(plan, b.id)
    plan, a2 = plan_service.add_task_entry(plan, a.id)

    assert plan.task_ids == [a.id, b.id, a.id]
    assert plan.task_entry_ids == [a1, b1, a2]

    # 拖拽排序针对具体执行实例：把第二次 A 拖到第一次 A 的位置
    ordered = plan_service.move_task_to_target(plan.task_entry_ids, a2, a1)
    reordered = plan_service.reorder_task_entries(plan, ordered)
    assert reordered.task_ids == [a.id, a.id, b.id]
    assert reordered.task_entry_ids == [a2, a1, b1]

    # 上移/下移同样针对执行实例，不会误移动同任务的另一个执行项
    assert plan_service.move_task_by_offset(plan.task_entry_ids, a2, -1) == [
        a1,
        a2,
        b1,
    ]

    # 移除其中一次执行不影响同任务的另一次执行及其单独设置
    with_overrides = replace(
        plan,
        overrides={a1: {"env:URL": "http://1"}, a2: {"env:URL": "http://2"}},
    )
    removed = plan_service.remove_task_entry(with_overrides, a2)
    assert removed.task_ids == [a.id, b.id]
    assert removed.task_entry_ids == [a1, b1]
    assert removed.overrides == {a1: {"env:URL": "http://1"}}


def test_same_task_occurrences_use_independent_run_params():
    """同一任务多次执行时可分别指定不同的参数值。"""
    task = Task(
        name="A",
        params=[
            TaskParam(name="URL", value="http://default"),
            TaskParam(name="USER", value="admin"),
        ],
    )
    plan = TestPlan(
        task_ids=[task.id, task.id],
        params=[TaskParam(name="USER", value="shared")],
    )
    first, second = plan.task_entry_ids
    plan.overrides = {
        first: {"env:URL": "http://first"},
        second: {"env:URL": "http://second"},
    }

    first_params = {
        p.name: p.value for p in plan_service.task_run_params(plan, task, first)
    }
    second_params = {
        p.name: p.value for p in plan_service.task_run_params(plan, task, second)
    }
    assert first_params == {"URL": "http://first", "USER": "shared"}
    assert second_params == {"URL": "http://second", "USER": "shared"}
    # 不指定执行实例时使用该任务在计划中的第一次执行
    assert {
        p.name: p.value for p in plan_service.task_run_params(plan, task)
    }["URL"] == "http://first"


def test_duplicate_task_drop_removes_all_occurrences_and_settings():
    """删除任务时清理该任务的全部执行项及其参数覆盖/失败处理。"""
    a = Task(name="A")
    b = Task(name="B")
    c = Task(name="C")
    plan = TestPlan(task_ids=[a.id, b.id, a.id, c.id])
    a1, b1, a2, c1 = plan.task_entry_ids
    plan = replace(
        plan,
        task_failure={a1: FailureAction.CONTINUE, a2: FailureAction.CONTINUE},
        overrides={
            a1: {"env:X": "1"},
            a2: {"env:X": "2"},
        },
    )

    assert plan.drop_task(a.id)
    assert plan.task_ids == [b.id, c.id]
    assert plan.task_entry_ids == [b1, c1]
    assert plan.task_failure == {}
    assert plan.overrides == {}


def test_duplicate_task_not_counted_twice_in_default_summary():
    """默认值摘要按任务去重，同一任务多次添加不重复列出。"""
    a = Task(name="A", params=[TaskParam(name="URL", value="http://a")])
    b = Task(name="B", params=[TaskParam(name="URL", value="http://b")])
    plan = TestPlan(task_ids=[a.id, b.id, a.id])
    summary = plan_service.default_summary(
        plan_service.plan_tasks(plan, [a, b]), ("env", "URL")
    )
    assert summary.count("A=") == 1
    assert summary.count("B=") == 1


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

    disabled = NotificationChannel(name="停用飞书", enabled=False)
    plan.notify_channel_ids = [disabled.id]
    assert not notification_templates_visible(plan, [disabled])


def test_notify_mode_options_use_normal_text_weight():
    """通知模式下拉选项包含三种组合时机且文本不包含旧双模式文案。"""
    from views.plan_view import NOTIFY_MODE_OPTIONS

    assert [option.value for option in NOTIFY_MODE_OPTIONS] == [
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
    """任务选择面板使用可拖拽分栏，两个列表随容器拉伸并可滚动。"""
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

    assert isinstance(layout, shad.ResizablePanelGroup)
    assert layout.height == 300
    assert len(layout.panels) == 2
    assert [panel.default_size for panel in layout.panels] == [0.5, 0.5]
    assert all(
        panel.min_size == 0.2 and panel.max_size == 0.8
        for panel in layout.panels
    )

    available_panel = layout.panels[0].content
    assert isinstance(available_panel, shad.Card)
    assert available_panel.height == 300
    available_column = available_panel.content
    available_cards = available_column.controls[1]
    assert available_cards.expand is True
    assert available_cards.height is None
    assert len(available_cards.controls) == 2

    selected_panel = layout.panels[1].content
    assert isinstance(selected_panel, shad.Card)
    assert selected_panel.height == 300
    selected_cards = selected_panel.content.controls[1]
    assert selected_cards.expand is True
    assert selected_cards.height is None

    # 容器高度变化时，两个列表框同步跟随
    taller = _task_selection_ui(draft, tasks, cb, height=420)
    assert taller.height == 420
    assert all(panel.content.height == 420 for panel in taller.panels)


def test_plan_value_overrides_task_default_and_keeps_kind():
    """形式（键值/开关）由任务定义，批量值行只保存填写的值。"""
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
    merged = {p.name: p for p in plan_service.batch_params(plan, [task])}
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
    merged = plan_service.batch_params(TestPlan(task_ids=[task.id]), [task])
    assert [(p.source, p.name, p.value) for p in merged] == [
        (ParamSource.ENV, "X", "env"),
        (ParamSource.OPTION, "X", "opt"),
    ]  # 两条参数互不合并；值相同（仅一个任务）→ 预填共享值


def test_task_run_params_precedence():
    """单任务覆盖 > 计划批量值（留空沿用默认值） > 任务默认值。"""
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
    run_a = {p.name: p.value for p in plan_service.task_run_params(plan, a)}
    run_b = {p.name: p.value for p in plan_service.task_run_params(plan, b)}
    assert run_a == {"BASE_URL": "http://a", "--mode": "slow"}
    assert run_b == {"BASE_URL": "http://batch"}  # B 没有覆盖，沿用批量值

    plan.overrides = {a.id: {"env:BASE_URL": ""}}  # 留空 = 沿用批量值
    assert plan_service.task_run_params(plan, a)[0].value == "http://batch"

    # 覆盖随计划往返序列化保留
    plan.overrides = {a.id: {"env:BASE_URL": "http://a"}}
    assert TestPlan.from_dict(plan.to_dict()) == plan


def test_batch_membership_defaults_and_manual_changes():
    """批量值成员：默认值一致（含均为空）的参数默认共享，不一致的不共享；
    移出批量值 = 由各任务单独设置（默认即任务默认值）且不会被自动加回；
    加入批量值则清除各任务的单独设置与移除标记。"""
    a = Task(
        name="A",
        params=[
            TaskParam(name="BASE_URL", value="http://x"),
            TaskParam(name="USER", value="admin"),
        ],
    )
    b = Task(
        name="B",
        params=[
            TaskParam(name="BASE_URL", value="http://x"),
            TaskParam(name="USER", value="guest"),
        ],
    )
    plan_task_list = [a, b]
    plan = TestPlan(task_ids=[a.id, b.id])

    rows = plan_service.batch_params(plan, plan_task_list)
    assert [p.name for p in rows] == ["BASE_URL"]  # USER 不一致 → 默认单独设置

    # 移出批量值：记录移除标记，不改写已有覆盖
    plan = replace(plan, params=rows)
    removed = plan_service.remove_batch_param(plan, ("env", "BASE_URL"))
    assert removed.params == []
    assert removed.removed_param_ids == ["env:BASE_URL"]
    assert removed.overrides == {}

    # 重新打开：不会被自动加回批量值
    assert plan_service.batch_params(removed, plan_task_list) == []

    # 加入批量值：清除各任务的单独设置与移除标记
    removed_with_override = replace(
        removed, overrides={a.id: {"env:BASE_URL": "http://forced"}}
    )
    back = plan_service.add_batch_param(
        removed_with_override, ("env", "BASE_URL"), plan_task_list
    )
    assert [p.name for p in back.params] == ["BASE_URL"]
    assert back.removed_param_ids == []
    assert all("env:BASE_URL" not in vals for vals in back.overrides.values())

    # 往返序列化保留移除标记
    assert TestPlan.from_dict(removed.to_dict()) == removed


def test_removed_param_with_empty_default_stays_removed():
    """默认值为空的参数移出批量值后，保存丢弃空覆盖也不会被自动加回。"""
    a = Task(name="A", params=[TaskParam(name="OPT", value="")])
    b = Task(name="B", params=[TaskParam(name="OPT", value="")])
    plan = TestPlan(task_ids=[a.id, b.id])
    plan.params = plan_service.batch_params(plan, [a, b])
    plan = plan_service.remove_batch_param(plan, ("env", "OPT"))

    # 模拟 on_save：丢弃空值覆盖（旧实现会因此丢失“已移除”信息）
    saved = replace(
        plan,
        overrides={
            t: {k: v for k, v in vals.items() if v != ""}
            for t, vals in plan.overrides.items()
        },
    )
    assert plan_service.batch_params(saved, [a, b]) == []


def test_empty_and_nonempty_defaults_are_not_shared():
    """空值与有值不一致：不得当作“一致”自动共享（否则空值任务会被强行改值）。"""
    a = Task(name="A", params=[TaskParam(name="URL", value="http://a")])
    b = Task(name="B", params=[TaskParam(name="URL", value="")])
    plan = TestPlan(task_ids=[a.id, b.id])

    assert plan_service.batch_params(plan, [a, b]) == []
    assert plan_service.task_run_params(plan, b)[0].value == ""

    # 开关：空值（未设）与 true 同样不一致
    c = Task(
        name="C",
        params=[TaskParam(name="--nofarm", source=ParamSource.OPTION, kind=ParamKind.FLAG, value="true")],
    )
    d = Task(
        name="D",
        params=[TaskParam(name="--nofarm", source=ParamSource.OPTION, kind=ParamKind.FLAG, value="")],
    )
    assert plan_service.batch_params(TestPlan(task_ids=[c.id, d.id]), [c, d]) == []


def test_cleared_batch_value_is_kept_blank():
    """用户把批量值清空（留空沿用任务默认值）后，重新打开保持留空，不被重新预填。"""
    a = Task(name="A", params=[TaskParam(name="URL", value="http://x")])
    b = Task(name="B", params=[TaskParam(name="URL", value="http://x")])
    plan = TestPlan(task_ids=[a.id, b.id], params=[TaskParam(name="URL", value="")])

    rows = plan_service.batch_params(plan, [a, b])
    assert [(p.name, p.value) for p in rows] == [("URL", "")]
    assert plan_service.task_run_params(plan, a)[0].value == "http://x"


def test_remove_batch_preserves_existing_task_overrides():
    """移出批量值时保留各任务已有的单任务覆盖，不重置为默认值。"""
    a = Task(name="A", params=[TaskParam(name="URL", value="http://x")])
    b = Task(name="B", params=[TaskParam(name="URL", value="http://x")])
    plan = TestPlan(
        task_ids=[a.id, b.id],
        params=[TaskParam(name="URL", value="http://shared")],
        overrides={a.id: {"env:URL": "http://a"}},
    )

    removed = plan_service.remove_batch_param(plan, ("env", "URL"))
    assert removed.overrides[a.id]["env:URL"] == "http://a"
    assert plan_service.task_run_params(removed, a)[0].value == "http://a"
    assert plan_service.task_run_params(removed, b)[0].value == "http://x"


def test_task_selection_change_updates_batch_params():
    """勾选任务变化时批量值跟随更新：自动共享的参数在默认值变得不一致后
    自动退出批量值（改为各任务单独设置），显式改过的值保持不变。"""
    a = Task(
        name="A",
        params=[TaskParam(name="BASE", value="http://x"), TaskParam(name="MODE", value="fast")],
    )
    b = Task(
        name="B",
        params=[TaskParam(name="BASE", value="http://x"), TaskParam(name="MODE", value="slow")],
    )

    # 初始只有 A：BASE/MODE 都是自动共享并预填
    plan = TestPlan(task_ids=[a.id])
    plan.params = plan_service.batch_params(plan, [a])
    assert [p.name for p in plan.params] == ["BASE", "MODE"]

    # 勾选 B 后：MODE 默认值不一致 → 自动退出批量值；BASE 仍共享
    after = replace(plan, task_ids=[a.id, b.id])
    rows = plan_service.batch_params(after, [a, b], [a])
    assert [p.name for p in rows] == ["BASE"]

    # 用户显式填写过的值不因任务变化被丢弃
    pinned = replace(after, params=[TaskParam(name="MODE", value="turbo")])
    rows = plan_service.batch_params(pinned, [a, b], [a])
    assert {p.name: p.value for p in rows}["MODE"] == "turbo"

    # 再取消 B：默认值恢复一致 → MODE 自动回到批量值
    back = replace(plan, task_ids=[a.id])
    rows = plan_service.batch_params(back, [a], [a, b])
    assert {p.name: p.value for p in rows}["MODE"] == "fast"


def test_task_run_params_membership_precedence():
    """不在批量值中的参数直接使用任务默认值（单任务区默认填入该值）；
    批量值留空沿用各自默认值；单任务覆盖始终最高。"""
    a = Task(
        name="A",
        params=[
            TaskParam(name="BASE_URL", value="http://x"),
            TaskParam(name="MODE", value="fast"),
        ],
    )
    b = Task(
        name="B",
        params=[
            TaskParam(name="BASE_URL", value="http://y"),
            TaskParam(name="MODE", value="fast"),
        ],
    )
    plan = TestPlan(
        name="P",
        task_ids=[a.id, b.id],
        params=[TaskParam(name="BASE_URL", value="http://batch")],  # MODE 不在批量值
    )
    assert plan_service.task_run_params(plan, a)[0].value == "http://batch"
    assert {p.name: p.value for p in plan_service.task_run_params(plan, a)}["MODE"] == "fast"

    # 单任务覆盖最高
    plan.overrides = {a.id: {"env:BASE_URL": "http://forced"}}
    assert plan_service.task_run_params(plan, a)[0].value == "http://forced"

    # 批量值留空 → 沿用各自默认值（差异任务不被覆盖）
    plan.params = [TaskParam(name="BASE_URL", value="")]
    plan.overrides = {}
    assert plan_service.task_run_params(plan, a)[0].value == "http://x"
    assert plan_service.task_run_params(plan, b)[0].value == "http://y"


def test_shared_default_is_prefilled_in_batch():
    """所有任务某参数值一致时（含开关），批量值行直接预填该值；不一致的
    不进入批量值；均未设置的留空（开关不勾选）。"""
    def task(name, model="fast", nofarm="true", opt=""):
        return Task(
            name=name,
            params=[
                TaskParam(name="BASE_URL", value="http://x"),
                TaskParam(name="MODE", value=model),
                TaskParam(name="OPT", value=opt),
                TaskParam(name="--nofarm", source=ParamSource.OPTION, kind=ParamKind.FLAG, value=nofarm),
            ],
        )

    a, b = task("A", model="fast"), task("B", model="slow")
    rows = {p.name: p.value for p in plan_service.batch_params(TestPlan(task_ids=[]), [a, b])}
    assert rows == {
        "BASE_URL": "http://x",  # 一致值 → 预填
        "OPT": "",  # 均未设置 → 留空
        "--nofarm": "true",  # 开关一致 true → 勾选
    }  # MODE 不一致 → 不进入批量值

    # 开关共同 false → 不勾选
    c, d = task("C", nofarm="false"), task("D", nofarm="false")
    rows = {p.name: p.value for p in plan_service.batch_params(TestPlan(task_ids=[]), [c, d])}
    assert rows["--nofarm"] == "false"


def test_batch_flag_is_explicit_two_state():
    """开关在批量值中为显式两态：自动加入时取任务默认（缺省不勾选），
    移出批量值后回到各任务默认值。"""
    a = Task(
        name="A",
        params=[TaskParam(name="--nofarm", source=ParamSource.OPTION, kind=ParamKind.FLAG, value="true")],
    )
    b = Task(
        name="B",
        params=[TaskParam(name="--nofarm", source=ParamSource.OPTION, kind=ParamKind.FLAG, value="true")],
    )
    unset = Task(
        name="U",
        params=[TaskParam(name="--vba", source=ParamSource.OPTION, kind=ParamKind.FLAG)],
    )
    tasks = [a, b, unset]

    rows = {p.name: p for p in plan_service.batch_params(TestPlan(task_ids=[]), tasks)}
    assert rows["--nofarm"].value == "true"  # 跟随任务默认
    assert rows["--vba"].value == "false"  # 未设置 → 不勾选

    # 不勾选即批量值为 false（显式共享），不是“留空”
    plan = TestPlan(
        task_ids=[a.id, b.id],
        params=[TaskParam(name="--nofarm", source=ParamSource.OPTION, value="false")],
    )
    assert plan_service.task_run_params(plan, a)[0].value == "false"

    # 移出批量值 → 各任务回到自身默认值
    demoted = plan_service.remove_batch_param(plan, ("option", "--nofarm"))
    assert plan_service.task_run_params(demoted, a)[0].value == "true"
    assert plan_service.task_run_params(demoted, b)[0].value == "true"
