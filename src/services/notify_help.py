"""通知模板帮助文本（与 notify_service 的上下文构建保持同步）。"""

from __future__ import annotations

NOTIFY_TEMPLATE_HELP = """\
通知模板语法：
{{ 变量名 }}：插入变量值
{{ 变量名 | default('默认值') }}：变量为空时使用默认值
{{ 变量名 | lower }}：转小写
{{ 变量名 | upper }}：转大写
{{ 列表变量 | length }}：取列表或集合长度
{% if 条件 %}...{% else %}...{% endif %}：条件判断
{% if 条件 %}...{% elif 条件 %}...{% else %}...{% endif %}：多分支判断
{% for t in tasks %}...{% endfor %}：循环任务
{% for t in tasks %}...{% empty %}没有任务{% endfor %}：空列表分支
{% for i in [1, 2, 3, 4, 5] %}...{% endfor %}：固定次数循环
循环变量：{{ loop.index }}（从1）、{{ loop.index0 }}（从0）、{{ loop.first }}、{{ loop.last }}

表达式语法：
比较：== != > >= < <=
逻辑：and / or / not
成员：in / not in
算术：+ - * / // %（加、减、乘、除、整除、取余）
括号：{{ (passed + failed) * 2 }}
三元表达式：{{ '通过' if failed == 0 else '失败' }}
下标与属性：{{ tasks[0].name }}、{{ task['name'] }}
字面量：字符串、数字、true、false、none、[列表]、(元组)、{'键': '值'}

不支持：
不支持 range(...)、函数调用、自定义方法调用、赋值语句、while 循环
不支持以下划线开头的私有或魔术属性
不支持函数调用表达式；过滤器是唯一可用管道语法

汇总模板（计划结束）可用变量：
run_id：本次计划执行的唯一 13 位毫秒时间戳，可用作通知去重或区分批次
notify_type = summary
status / status_text：计划状态（passed / failed / stopped / skipped / 中文）
plan_name：计划名称
started_at：计划开始时间
finished_at：计划结束时间
duration：计划总耗时（秒）
total / passed / failed / skipped：用例总数、通过数、失败数、跳过数
executed_total：实际执行用例数（通过 + 失败）
模板计算成功率：{{ ((passed * 100) // (passed + failed)) if (passed + failed) > 0 else 0 }}%
模板计算总用例通过率：{{ ((passed * 100) // total) if total > 0 else 0 }}%
passed_tasks / failed_tasks：通过任务数、失败任务数
stopped_tasks / skipped_tasks：停止任务数、跳过任务数
task_count / total_tasks：任务总数
completed_tasks / remaining_tasks：已完成任务数、剩余任务数
progress / progress_text：执行进度（如 "4/5"）
progress_percent / progress_percent_text：执行进度百分比
failed_case_count：失败用例总数
failed_case_names：失败用例名列表
top_failed_case_names：前10条失败用例名（用于汇总模板）
top_failed_case_details：前10条失败明细（含 task_name/name/display_name）
failed_case_details：全部失败明细（含 task_name/name/display_name）
log_file：运行日志文件路径
html_report_paths / test_report_paths：用户测试报告路径列表
tasks：任务列表，循环变量 t 可用
  t.name / t.status / t.status_text
  t.total / t.passed / t.failed
  t.executed_total / t.skipped
  t.duration / t.message
  t.report_path / t.log_dir
  t.failed_case_names / t.first_failed_case_names
  下标写法：tasks[i].name / tasks[i].report_path / tasks[i].log_dir

测试开始模板（测试开始前）可用变量：
run_id：本次计划执行的唯一 13 位毫秒时间戳
notify_type = start
status / status_text：开始状态（running / 开始执行）
plan_name：计划名称
started_at：测试开始时间
finished_at：开始通知时为空
duration：开始阶段为 0
task_count：待执行任务数量
total_tasks / completed_tasks / remaining_tasks
progress / progress_text / progress_percent / progress_percent_text
task_names：任务名称列表
total / passed / failed：开始阶段均为 0
tasks：待执行任务列表，循环变量 t 可用
  t.name / t.status / t.status_text
  t.total / t.passed / t.failed / t.duration / t.message

逐任务模板（任务结束）可用变量：
run_id：本次计划执行的唯一 13 位毫秒时间戳，可用作通知去重或区分批次
notify_type = task
task_name / name：当前任务名
status / status_text：任务状态
plan_name：所属计划名称
started_at：计划开始时间
finished_at：任务通知时间
duration：当前任务耗时（秒）
total / passed / failed / skipped：当前任务用例统计（跳过不计实际执行通过率分母）
executed_total：实际执行用例数（通过 + 失败）
模板计算成功率：{{ ((passed * 100) // (passed + failed)) if (passed + failed) > 0 else 0 }}%
模板计算总用例通过率：{{ ((passed * 100) // total) if total > 0 else 0 }}%
task_count / total_tasks：计划任务总数
completed_tasks / remaining_tasks：已完成任务数、剩余任务数
progress / progress_text：执行进度（如 "3/5"）
progress_percent / progress_percent_text：执行进度百分比
task_number：当前任务序号（从1开始）
message：任务执行说明
report_path / log_dir：任务报告和任务产物目录
html_report_path / test_report_path：用户 HTML 测试报告路径
run_log_file：计划运行日志文件
failed_case_names：本任务全部失败用例名
first_failed_case_names：本任务前5条失败用例名
failed_case_count：本任务失败用例数量
task：当前任务对象（含 name/status/status_text/total/passed/failed/duration/message/report_path/log_dir）
tasks：仅包含当前任务的任务列表

示例：
汇总：{{ plan_name }} [{{ run_id }}]：{{ status_text }}，通过 {{ passed }} 条
汇总失败名：{% for case in top_failed_case_details %}{{ case.task_name }}/{{ case.name }}{% endfor %}
逐任务：任务 {{ task_name }} [{{ run_id }}]：{{ status_text }}，失败 {{ failed }} 条
逐任务前5失败：{% for name in first_failed_case_names %}{{ loop.index }}. {{ name }}{% endfor %}
固定循环：{% for i in [1, 2, 3] %}第 {{ i }} 项{% endfor %}
失败任务：{% for t in tasks %}{% if t.failed > 0 %}{{ t.name }}失败{{ t.failed }}条{% endif %}{% endfor %}"""
