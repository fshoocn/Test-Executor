"""通知服务测试：模板上下文、渠道分发、飞书 Webhook 发送（mock 网络）。"""

import json

import pytest

from models import NotificationChannel, PlanRun, RunStatus, TaskResult
from services.notify import notifiers, notify_service, notify_store


def _sample_run() -> PlanRun:
    return PlanRun(
        run_id="1734177206123",
        plan_name="冒烟计划",
        started_at="2026-12-09 10:00:00",
        finished_at="2026-12-09 10:05:00",
        status=RunStatus.FAILED,
        tasks=[
            TaskResult(name="T1", status=RunStatus.PASSED, total=5, passed=5, failed=0, duration=10.0),
            TaskResult(name="T2", status=RunStatus.FAILED, total=4, passed=2, failed=2, duration=20.0,
                       message="失败明细: c1(FAIL), c2(FAIL)",
                       log_file="D:\\SmokeTest\\data\\task_artifacts\\pytest_T2\\output.log",
                       failed_case_names=["c1", "c2"]),
        ],
    )


def test_build_context_contains_result_time_and_fail_count():
    ctx = notify_service.build_context(_sample_run())
    assert ctx["run_id"] == "1734177206123"
    assert ctx["notify_type"] == "summary"
    assert ctx["plan_name"] == "冒烟计划"
    assert ctx["status"] == "failed"
    assert ctx["status_text"] == "失败"
    assert ctx["started_at"] == "2026-12-09 10:00:00"
    assert ctx["total"] == 9
    assert ctx["passed"] == 7
    assert ctx["failed"] == 2  # 具体失败用例数量
    assert ctx["failed_tasks"] == 1
    assert ctx["task_count"] == 2
    assert ctx["completed_tasks"] == 2
    assert ctx["progress"] == "2/2"
    assert ctx["top_failed_case_names"] == ["T2 / c1", "T2 / c2"]
    assert ctx["tasks"][1]["name"] == "T2"
    assert ctx["tasks"][1]["failed"] == 2


def test_skip_case_is_separate_from_failed_and_total_pass_rate():
    """跳过用例不计失败；成功率按通过/(通过+失败)，总通过率按通过/总数。"""
    run = PlanRun(
        run_id="1734177206123",
        plan_name="冒烟计划",
        started_at="2026-12-09 10:00:00",
        finished_at="2026-12-09 10:05:00",
        status=RunStatus.PASSED,
        tasks=[
            TaskResult(
                name="T1",
                status=RunStatus.PASSED,
                total=4,
                passed=3,
                failed=0,
                skipped=1,
                duration=10.0,
            )
        ],
    )
    ctx = notify_service.build_context(run)

    assert ctx["passed"] == 3
    assert ctx["failed"] == 0
    assert ctx["skipped"] == 1
    assert ctx["total"] == 4
    assert ctx["executed_total"] == 3


def test_render_template_with_condition_and_loop():
    tpl = (
        "结果:{{ status_text }} 失败用例:{{ failed }}"
        "{% for t in tasks %}{% if t.failed > 0 %} | {{ t.name }}->{{ t.failed }}{% endif %}{% endfor %}"
    )
    out = notify_service.render_template(tpl, notify_service.build_context(_sample_run()))
    assert out == "结果:失败 失败用例:2 | T2->2"


def test_build_task_context_contains_task_level_result():
    run = _sample_run()
    ctx = notify_service.build_task_context(run, run.tasks[1])
    assert ctx["notify_type"] == "task"
    assert ctx["run_id"] == "1734177206123"
    assert ctx["task_name"] == "T2"
    assert ctx["status"] == "failed"
    assert ctx["status_text"] == "失败"
    assert ctx["total"] == 4
    assert ctx["passed"] == 2
    assert ctx["failed"] == 2
    assert ctx["message"] == "失败明细: c1(FAIL), c2(FAIL)"
    assert ctx["completed_tasks"] == 2
    assert ctx["progress"] == "2/2"
    assert ctx["first_failed_case_names"] == ["c1", "c2"]
    assert "log_file" not in ctx
    assert ctx["run_log_file"] == ""


def test_build_start_context_contains_plan_start_fields():
    ctx = notify_service.build_start_context(
        PlanRun(
            run_id="1734177206123",
            plan_name="冒烟计划",
            started_at="2026-12-09 10:00:00",
            status=RunStatus.RUNNING,
            tasks=[
                TaskResult(name="T1", status=RunStatus.PENDING),
                TaskResult(name="T2", status=RunStatus.PENDING),
            ],
        )
    )

    assert ctx["notify_type"] == "start"
    assert ctx["run_id"] == "1734177206123"
    assert ctx["status"] == "running"
    assert ctx["status_text"] == "开始执行"
    assert ctx["task_count"] == 2
    assert [task["name"] for task in ctx["tasks"]] == ["T1", "T2"]


def test_notify_run_dispatches_to_selected_channels(monkeypatch):
    sent = []

    class FakeNotifier:
        def send(self, channel, text):
            sent.append((channel.name, text))

    channels = [
        NotificationChannel(name="飞书1", enabled=True),
        NotificationChannel(name="未勾选的", enabled=True),
        NotificationChannel(name="停用的", enabled=False),
    ]
    monkeypatch.setattr(notify_store, "get_channels", lambda: channels)
    monkeypatch.setattr(notifiers, "create_notifier", lambda ch: FakeNotifier())

    logs = []
    # 计划勾选「飞书1」「停用的」：只发「飞书1」
    count = notify_service.notify_run(
        _sample_run(),
        [channels[0].id, channels[2].id],
        template="结果 {{ status_text }}",
        log=logs.append,
    )

    assert count == 1
    assert sent and sent[0][0] == "飞书1"
    assert sent[0][1] == "结果 失败"
    assert any("发送成功" in line for line in logs)


def test_notify_run_uses_plan_summary_template(monkeypatch):
    sent = []

    class FakeNotifier:
        def send(self, channel, text):
            sent.append(text)

    channels = [NotificationChannel(name="飞书", enabled=True)]
    monkeypatch.setattr(notify_store, "get_channels", lambda: channels)
    monkeypatch.setattr(notifiers, "create_notifier", lambda ch: FakeNotifier())

    count = notify_service.notify_run(
        _sample_run(),
        [channels[0].id],
        template="汇总：{{ plan_name }} / {{ status_text }} / {{ run_id }}",
        log=lambda line: None,
    )

    assert count == 1
    assert sent == ["汇总：冒烟计划 / 失败 / 1734177206123"]


def test_notify_start_uses_plan_start_template(monkeypatch):
    sent = []

    class FakeNotifier:
        def send(self, channel, text):
            sent.append(text)

    channels = [NotificationChannel(name="飞书", enabled=True)]
    monkeypatch.setattr(notify_store, "get_channels", lambda: channels)
    monkeypatch.setattr(notifiers, "create_notifier", lambda ch: FakeNotifier())
    run = PlanRun(
        run_id="1734177206123",
        plan_name="冒烟计划",
        started_at="2026-12-09 10:00:00",
        status=RunStatus.RUNNING,
        tasks=[TaskResult(name="T1", status=RunStatus.PENDING)],
    )

    count = notify_service.notify_start(
        run,
        channel_ids=[channels[0].id],
        template="开始：{{ plan_name }} / {{ run_id }} / {{ task_count }}",
        log=lambda line: None,
    )

    assert count == 1
    assert sent == ["开始：冒烟计划 / 1734177206123 / 1"]


def test_notify_task_uses_plan_task_template(monkeypatch):
    sent = []

    class FakeNotifier:
        def send(self, channel, text):
            sent.append(text)

    channels = [NotificationChannel(name="飞书", enabled=True)]
    monkeypatch.setattr(notify_store, "get_channels", lambda: channels)
    monkeypatch.setattr(notifiers, "create_notifier", lambda ch: FakeNotifier())
    run = _sample_run()

    count = notify_service.notify_task(
        run,
        run.tasks[1],
        channel_ids=[channels[0].id],
        template="任务：{{ task_name }} / {{ status_text }} / {{ failed }} / {{ run_id }}",
        log=lambda line: None,
    )

    assert count == 1
    assert sent == ["任务：T2 / 失败 / 2 / 1734177206123"]


def test_notify_run_skips_when_no_channel_selected(monkeypatch):
    def explode(ch):
        raise AssertionError("不应创建 notifier")

    monkeypatch.setattr(notifiers, "create_notifier", explode)
    logs = []
    assert notify_service.notify_run(
        _sample_run(), [], template="", log=logs.append
    ) == 0
    assert notify_service.notify_run(
        _sample_run(), None, template="", log=logs.append
    ) == 0
    assert any("未勾选" in line for line in logs)


def test_notify_run_deduplicates_channel_ids(monkeypatch):
    """同一渠道 id 重复勾选时只发送一次。"""
    sent = []

    class FakeNotifier:
        def send(self, channel, text):
            sent.append(channel.name)

    channels = [NotificationChannel(name="飞书", enabled=True)]
    monkeypatch.setattr(notify_store, "get_channels", lambda: channels)
    monkeypatch.setattr(notifiers, "create_notifier", lambda ch: FakeNotifier())

    count = notify_service.notify_run(
        _sample_run(),
        [channels[0].id, channels[0].id],
        template="汇总",
        log=lambda line: None,
    )
    assert count == 1
    assert sent == ["飞书"]


def test_notify_run_reports_missing_channel(monkeypatch):
    monkeypatch.setattr(notify_store, "get_channels", lambda: [])
    logs = []
    assert notify_service.notify_run(
        _sample_run(),
        ["不存在的渠道"],
        template="汇总",
        log=logs.append,
    ) == 0
    assert any("不存在" in line for line in logs)


def test_notify_run_tolerates_channel_failure(monkeypatch):
    class BoomNotifier:
        def send(self, channel, text):
            raise notifiers.NotifyError("webhook 已失效")

    class OkNotifier:
        def send(self, channel, text):
            pass

    channels = [
        NotificationChannel(name="坏渠道", enabled=True),
        NotificationChannel(name="好渠道", enabled=True),
    ]
    monkeypatch.setattr(notify_store, "get_channels", lambda: channels)

    def fake_create(channel):
        return BoomNotifier() if channel.name == "坏渠道" else OkNotifier()

    monkeypatch.setattr(notifiers, "create_notifier", fake_create)
    logs = []
    count = notify_service.notify_run(
        _sample_run(),
        [channels[0].id, channels[1].id],
        template="通知模板",
        log=logs.append,
    )

    assert count == 1  # 坏渠道失败不影响好渠道
    assert any("坏渠道" in line and "失败" in line for line in logs)


def test_notify_run_reports_template_error(monkeypatch):
    channels = [NotificationChannel(name="模板坏", enabled=True)]
    monkeypatch.setattr(notify_store, "get_channels", lambda: channels)
    logs = []
    assert notify_service.notify_run(
        _sample_run(),
        ["模板坏"],
        template="{% if %}",
        log=logs.append,
    ) == 0
    assert any("模板坏" in line for line in logs)


def test_feishu_webhook_sends_text_message(monkeypatch):
    """飞书渠道应按 text 消息格式 POST 渲染后的模板文本。"""
    captured = {}

    class FakeResponse:
        def read(self):
            return json.dumps({"code": 0, "msg": "success"}).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(request, timeout=None):
        captured["url"] = request.full_url
        captured["body"] = json.loads(request.data.decode("utf-8"))
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    channel = NotificationChannel(
        name="飞书", webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/abc",
    )
    notifier = notifiers.create_notifier(channel)
    ctx = {"passed": 7}
    from services.common.template_engine import render
    notifier.send(channel, render("通过 {{ passed }}", ctx))

    assert captured["url"].endswith("/hook/abc")
    assert captured["body"]["msg_type"] == "text"
    assert captured["body"]["content"]["text"] == "通过 7"


def test_feishu_webhook_error_response_raises(monkeypatch):
    class FakeResponse:
        def read(self):
            return json.dumps({"code": 19024, "msg": "Key Words Not Found"}).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: FakeResponse())
    channel = NotificationChannel(webhook_url="https://open.feishu.cn/hook/x")
    with pytest.raises(notifiers.NotifyError):
        notifiers.create_notifier(channel).send(channel, "hi")


def test_feishu_webhook_invalid_url_raises():
    channel = NotificationChannel(webhook_url="")
    with pytest.raises(notifiers.NotifyError):
        notifiers.create_notifier(channel).send(channel, "hi")


def test_unknown_channel_type_raises():
    channel = NotificationChannel(channel_type="dingtalk")
    with pytest.raises(notifiers.NotifyError):
        notifiers.create_notifier(channel)


def test_channel_round_trip():
    channel = NotificationChannel(name="A", webhook_url="https://x", enabled=False)
    clone = NotificationChannel.from_dict(channel.to_dict())
    assert clone == channel
