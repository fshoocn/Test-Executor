"""UI 偏好存档测试：对话框尺寸记忆（``data/ui.json``）。"""

from services.common import ui_store


def test_dialog_size_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(ui_store, "STORE_FILE", tmp_path / "ui.json")
    assert ui_store.get_dialog_size("x") is None

    ui_store.set_dialog_size("x", 860, 520)
    assert ui_store.get_dialog_size("x") == (860, 520)

    ui_store.set_dialog_size("y", 400, 300)
    assert ui_store.get_dialog_size("x") == (860, 520)  # 其它键互不影响
    assert ui_store.get_dialog_size("y") == (400, 300)


def test_dialog_size_tolerates_corrupt_archive(tmp_path, monkeypatch):
    monkeypatch.setattr(ui_store, "STORE_FILE", tmp_path / "ui.json")
    (tmp_path / "ui.json").write_text("{broken", encoding="utf-8")

    assert ui_store.get_dialog_size("x") is None
    ui_store.set_dialog_size("x", 640, 480)  # 损坏存档从空重建
    assert ui_store.get_dialog_size("x") == (640, 480)
