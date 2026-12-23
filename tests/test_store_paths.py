"""存储路径锚定测试：所有 json 存档统一落在 paths.DATA_DIR 下。

打包（flet pack）后数据目录锚定 exe 旁；各存储模块不得各自硬编码
路径，否则打包运行时数据会散落到临时解包目录（onefile）而丢失。
"""

from services.common import paths, python_runtime, ui_store
from services.notify import notify_store
from services.plans import plan_store
from services.run import run_store
from services.scripts import script_store
from services.tasks import task_store


def test_all_stores_anchored_to_paths_data_dir():
    for module in (
        task_store,
        plan_store,
        script_store,
        notify_store,
        run_store,
    ):
        assert module.DATA_DIR == paths.DATA_DIR, module.__name__
        assert module.STORE_FILE.parent == paths.DATA_DIR, module.__name__
    assert python_runtime.SETTINGS_FILE.parent == paths.DATA_DIR
    assert ui_store.STORE_FILE.parent == paths.DATA_DIR


def test_data_dir_anchored_to_src_root():
    """DATA_DIR 必须锚定 src 根目录（含 models 包），防止模块移动后锚点漂移。"""
    assert paths.DATA_DIR.name == "data"
    assert (paths.DATA_DIR.parent / "models").is_dir()
    assert (paths.DATA_DIR.parent / "main.py").is_file()
