"""模板引擎测试：{{}} 插值、{% if %}/{% for %} 语法、错误处理。"""

import pytest

from services.common.template_engine import TemplateError, render


def test_plain_text_untouched():
    assert render("hello 通知", {}) == "hello 通知"


def test_interpolation_injects_values():
    context = {
        "plan_name": "冒烟计划",
        "passed": 10,
        "failed": 2,
        "total": 12,
        "status_text": "失败",
        "started_at": "2026-12-09 10:00:00",
    }
    out = render(
        "【{{ status_text }}】{{ plan_name }}：通过 {{ passed }}/失败 {{ failed }}/共 {{ total }}，{{ started_at }}",
        context,
    )
    assert out == "【失败】冒烟计划：通过 10/失败 2/共 12，2026-12-09 10:00:00"


def test_nested_attribute_and_index_access():
    context = {"task": {"name": "任务A", "cases": ["c1", "c2"]}}
    assert render("{{ task.name }}/{{ task.cases[1] }}", context) == "任务A/c2"


def test_private_object_attributes_are_not_exposed():
    """对象私有/魔术属性（__class__ 等）不得暴露给模板；dict 数据键不受影响。"""
    class Obj:
        __test__ = False
        secret = "ok"
        _hidden = "no"

    assert render("{{ o.secret }}", {"o": Obj()}) == "ok"
    assert render("{{ o.__class__ }}", {"o": Obj()}) == ""
    assert render("{{ o._hidden }}", {"o": Obj()}) == ""
    assert render("{{ d._k }}", {"d": {"_k": "v"}}) == "v"


def test_undefined_variable_renders_empty():
    assert render("[{{ missing }}]", {}) == "[]"


def test_if_elif_else():
    tpl = "{% if failed > 0 %}有失败{% elif passed > 0 %}全通过{% else %}无用例{% endif %}"
    assert render(tpl, {"failed": 2, "passed": 10}) == "有失败"
    assert render(tpl, {"failed": 0, "passed": 10}) == "全通过"
    assert render(tpl, {"failed": 0, "passed": 0}) == "无用例"


def test_if_with_comparison_and_logic():
    tpl = "{% if status == 'passed' and duration < 60 %}快{% endif %}"
    assert render(tpl, {"status": "passed", "duration": 30}) == "快"
    assert render(tpl, {"status": "failed", "duration": 30}) == ""
    assert render(tpl, {"status": "passed", "duration": 90}) == ""


def test_for_loop_with_loop_var():
    tpl = "{% for t in tasks %}{{ loop.index }}.{{ t.name }}({{ t.failed }}){% if not loop.last %}, {% endif %}{% endfor %}"
    context = {
        "tasks": [
            {"name": "A", "failed": 0},
            {"name": "B", "failed": 2},
            {"name": "C", "failed": 1},
        ]
    }
    assert render(tpl, context) == "1.A(0), 2.B(2), 3.C(1)"


def test_for_empty_branch():
    tpl = "{% for t in tasks %}{{ t.name }}{% empty %}没有任务{% endfor %}"
    assert render(tpl, {"tasks": []}) == "没有任务"
    assert render(tpl, {"tasks": [{"name": "A"}]}) == "A"


def test_fixed_count_for_loop_and_loop_variables():
    """支持固定字面量列表循环，并提供 loop 序号变量。"""
    tpl = "{% for i in [1, 2, 3] %}{{ loop.index }}={{ i }}{% if not loop.last %},{% endif %}{% endfor %}"
    assert render(tpl, {}) == "1=1,2=2,3=3"


def test_nested_for_in_if():
    tpl = (
        "{% if failed > 0 %}"
        "{% for t in tasks %}{% if t.failed > 0 %}❌ {{ t.name }}：失败 {{ t.failed }} 条{% endif %}{% endfor %}"
        "{% else %}全部通过{% endif %}"
    )
    context = {
        "failed": 3,
        "tasks": [
            {"name": "A", "failed": 0},
            {"name": "B", "failed": 3},
        ],
    }
    assert render(tpl, context) == "❌ B：失败 3 条"
    assert render(tpl, {"failed": 0, "tasks": []}) == "全部通过"


def test_filters():
    assert render("{{ name | default('匿名') }}", {}) == "匿名"
    assert render("{{ name | upper }}", {"name": "ok"}) == "OK"
    assert render("{{ tasks | length }}", {"tasks": [1, 2, 3]}) == "3"


def test_math_and_membership():
    assert render("{{ passed + failed }}", {"passed": 6, "failed": 2}) == "8"
    tpl = "{% if 'login' in tags %}登录相关{% endif %}"
    assert render(tpl, {"tags": ["login", "smoke"]}) == "登录相关"


def test_syntax_error_raises():
    with pytest.raises(TemplateError):
        render("{% if %}x{% endif %}", {})
    with pytest.raises(TemplateError):
        render("{% for t in tasks %}x", {"tasks": []})  # 缺 endfor
    with pytest.raises(TemplateError):
        render("{% unknown %}x{% endunknown %}", {})
    with pytest.raises(TemplateError):
        render("{{ 1 + }}", {})


def test_default_template_renders():
    """models 里的默认模板必须能用示例变量渲染通过。"""
    from models import DEFAULT_PLAN_TEMPLATE
    from services.notify import notify_service

    out = render(DEFAULT_PLAN_TEMPLATE, notify_service.sample_context())
    assert "测试计划结束" in out
    assert "冒烟任务B" in out
    assert "通过率" in out


def test_start_and_task_default_templates_render():
    """开始模板和任务模板必须包含计划、进度、统计和日志关键信息。"""
    from models import DEFAULT_START_TEMPLATE, DEFAULT_TASK_TEMPLATE
    from services.notify import notify_service

    start_out = render(DEFAULT_START_TEMPLATE, notify_service.sample_start_context())
    assert "测试计划开始" in start_out
    assert "计划名称：示例计划" in start_out
    assert "任务数量：2" in start_out

    task_out = render(DEFAULT_TASK_TEMPLATE, notify_service.sample_task_context())
    assert "测试任务完成" in task_out
    assert "执行进度：" in task_out
    assert "用例统计：" in task_out
    assert "失败用例（前5条）" in task_out
