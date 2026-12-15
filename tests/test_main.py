"""应用冒烟测试：入口可导入、全部页面可渲染（无头，不需要运行时环境）。"""

import views


def test_views_render():
    from flet.components.component import Renderer

    for name in ("TestView", "PlanView", "TaskView", "ScriptView", "NotifyView"):
        cls = getattr(views, name)
        component = Renderer().render(lambda cls=cls: cls())
        component._before_update_safe()


def test_app_imports():
    import main

    assert main.NAV_ITEMS  # 导航配置存在
