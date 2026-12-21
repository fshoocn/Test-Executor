"""通用 JSON 列表存档的测试：持久化、损坏自恢复、索引边界。"""

import pytest

from models import Task
from services.common.json_store import JsonListStore


def _fresh(tmp_path, name="items.json"):
    return JsonListStore(tmp_path / name, Task.from_dict)


def test_add_update_delete_round_trip(tmp_path):
    store = _fresh(tmp_path)
    store.add(Task(name="A"))
    store.add(Task(name="B"))
    assert [t.name for t in store.list()] == ["A", "B"]

    store.update(0, Task(name="A2"))
    assert [t.name for t in store.list()] == ["A2", "B"]

    store.delete(1)
    assert [t.name for t in store.list()] == ["A2"]
    # 磁盘上持久化，新实例可恢复
    assert [t.name for t in _fresh(tmp_path).list()] == ["A2"]


def test_corrupt_store_recovers_to_empty_list(tmp_path):
    """存档损坏不阻塞启动：从空列表开始，之后仍可正常保存。"""
    file = tmp_path / "items.json"
    file.write_text("{ not json !!", encoding="utf-8")

    store = JsonListStore(file, Task.from_dict)
    assert store.list() == []

    store.add(Task(name="A"))  # 损坏恢复后仍可写
    assert [t.name for t in JsonListStore(file, Task.from_dict).list()] == ["A"]


def test_list_returns_copy(tmp_path):
    store = _fresh(tmp_path)
    store.add(Task(name="A"))
    items = store.list()
    items.clear()
    assert [t.name for t in store.list()] == ["A"]


def test_update_delete_out_of_range_raises(tmp_path):
    store = _fresh(tmp_path)
    store.add(Task(name="A"))
    with pytest.raises(IndexError):
        store.update(5, Task(name="X"))
    with pytest.raises(IndexError):
        store.delete(5)
    with pytest.raises(IndexError):
        store.get(3)


def test_save_is_atomic_and_leaves_no_tmp(tmp_path):
    """原子写入：保存后不残留 .tmp 临时文件，存档内容完整。"""
    store = _fresh(tmp_path)
    store.add(Task(name="A"))
    assert not (tmp_path / "items.json.tmp").exists()
    assert [t.name for t in _fresh(tmp_path).list()] == ["A"]
