"""测试页实时刷新订阅生命周期测试。"""

from flet.components.component import Renderer

from views import test_view


def test_test_view_subscribes_on_mount_and_unsubscribes_on_cleanup(monkeypatch):
    effects = []
    subscribed = []
    unsubscribed = []

    monkeypatch.setattr(
        test_view.ft,
        "use_effect",
        lambda setup, dependencies=None, cleanup=None: effects.append(
            (setup, dependencies, cleanup)
        ),
    )
    monkeypatch.setattr(test_view.run_store, "subscribe", subscribed.append)
    monkeypatch.setattr(
        test_view.run_store,
        "unsubscribe",
        lambda callback: unsubscribed.append(callback),
    )
    monkeypatch.setattr(test_view.run_store, "get_current", lambda: None)

    component = Renderer().render(lambda: test_view.TestView())
    component._before_update_safe()

    assert len(effects) == 1
    setup, dependencies, cleanup = effects[0]
    assert dependencies == []
    assert cleanup is None
    assert subscribed == []  # 订阅必须发生在挂载 effect 中，而不是渲染期间

    cleanup_fn = setup()
    assert len(subscribed) == 1
    assert callable(cleanup_fn)
    cleanup_fn()
    assert unsubscribed == [subscribed[0]]
