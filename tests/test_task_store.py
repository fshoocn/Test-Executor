"""任务实体序列化与持久化的测试。"""

from models import EnvParam, ParamKind, Task
from services import task_store
from services.json_store import JsonListStore


def _sample_task() -> Task:
    return Task(
        name="登录冒烟",
        description="登录相关用例",
        script_name="smoke",
        script_path="tests/smoke",
        case_keys=["test_a.py/test_one", "test_a.py/TestCls/test_two"],
        params=[
            EnvParam(name="BASE_URL", kind=ParamKind.CONSTANT, value="http://127.0.0.1"),
            EnvParam(name="USER_NAME", kind=ParamKind.VARIABLE),
        ],
    )


def test_task_round_trip():
    task = _sample_task()
    assert Task.from_dict(task.to_dict()) == task


def test_task_store_persists_across_reload(tmp_path, monkeypatch):
    def fresh():
        monkeypatch.setattr(
            task_store,
            "_store",
            JsonListStore(tmp_path / "tasks.json", Task.from_dict),
        )

    fresh()
    task_store.add_task(_sample_task())
    task_store.update_task(0, _sample_task())
    assert [t.name for t in task_store.get_tasks()] == ["登录冒烟"]

    # 模拟应用重启：全新实例应从磁盘恢复
    fresh()
    assert task_store.get_tasks() == [_sample_task()]

    task_store.delete_task(0)
    fresh()
    assert task_store.get_tasks() == []
