"""CANoe 测试工程解析。

通过 py_canoe 打开 ``.cfg`` 工程，读取测试环境/测试模块/测试用例信息，
生成 :class:`Script` 实体（与 pytest 解析结果同构，可被脚本页展示、
任务页筛选用例）。

测试模块树通过 py_canoe 的 ``env.get_test_module_tree()`` 读取（文件夹递归展开，
"测试模块 → 测试组 → 测试用例"，与 CANoe 测试配置树一致）；没有任何测试数据时
抛出 :class:`NoTestDataError`。所有读取只通过 py_canoe 的公开接口，不指定 CANoe 版本。

注意：解析是**纯静态读取**——打开工程后直接读取测试配置树，
不启动 measurement、不执行任何测试（工程不会“跑起来”）。
"""

from __future__ import annotations

import time
from pathlib import Path

from models import CaseSet, Script, SingleCase
from models.case import Case, count_cases
from services import app_log

logger = app_log.get_logger(__name__)

OPEN_TIMEOUT_S = 60  # 冷启动 CANoe + 大型工程加载的上限
OPEN_GRACE_S = 15  # open 返回假值后的短加载宽限
QUIT_TIMEOUT_S = 5  # quit 等待上限（预置退出标志后正常立即返回，失败最多再等 5s）


class NoTestDataError(RuntimeError):
    """工程中未读取到任何测试数据。"""


def _try(fn, default=None, what: str | None = None):
    """调用 fn，失败返回 default。传入 what 时失败会记录异常堆栈（用于关键调用，
    探测性调用不传，避免正常的接口探测刷屏）。"""
    try:
        return fn()
    except Exception:
        if what:
            logger.exception("%s 失败", what)
        return default


def _case_nodes(nodes) -> list[Case]:
    """把测试组/测试用例节点转成 Case 列表：测试组保留层级，空组不生成。

    节点类型按 py_canoe ``TestTreeNodeKind`` 的名字判断，不在模块顶层导入 py_canoe
    （未安装时应由 :func:`parse_canoe_cfg` 给出提示，而不是导入失败）。
    """
    cases: list[Case] = []
    for node in nodes:
        kind = node.kind.name
        if kind == "GROUP":
            children = _case_nodes(node.children)
            if children:
                cases.append(CaseSet(title=node.name, cases=children))
        elif kind == "CASE":
            cases.append(SingleCase(name=node.name, description=node.ident))
        else:
            logger.info("跳过非用例节点 %s（%s）", node.name, kind)
    return cases


def _env_module_sets(env) -> list[CaseSet]:
    """读取测试环境的测试模块树：文件夹递归展开，每个测试模块生成一个 CaseSet。

    没有用例的测试模块不生成 CaseSet。读取失败记录完整堆栈后原样抛出。
    """
    try:
        nodes = env.get_test_module_tree()
    except Exception:
        logger.exception("读取测试模块树 get_test_module_tree 失败")
        raise

    module_sets: list[CaseSet] = []

    def collect(tree_nodes) -> None:
        for node in tree_nodes:
            kind = node.kind.name
            if kind == "FOLDER":
                collect(node.children)
            elif kind == "MODULE":
                cases = _case_nodes(node.children)
                logger.info("测试模块 %s：%d 条用例", node.name, count_cases(cases))
                if cases:
                    module_sets.append(CaseSet(title=node.name, cases=cases))
            else:
                logger.info("跳过顶层非模块节点 %s（%s）", node.name, kind)

    collect(nodes)
    return module_sets


def _build_script(cfg_path: Path, app) -> Script:
    """从已打开的 CANoe 应用对象读取测试模块/用例并生成 Script（纯映射逻辑）。

    层级与 pytest 对齐：测试模块（≈ 单个 py 文件）→ 测试组 → 测试用例，
    不保留测试环境层；模块名重复时按名字去重。没有任何测试数据时抛出
    :class:`NoTestDataError`。
    """
    script = Script(
        name=cfg_path.stem,
        description="CANoe 测试工程",
        path=cfg_path,
    )
    version = _try(
        lambda: app.version.get_canoe_version_info(),
        what="读取 CANoe 版本信息 application.version.get_canoe_version_info",
    )
    if version:
        logger.info("CANoe 版本信息：%s", version)
    environments = _try(
        lambda: app.configuration.get_test_environments(),
        what="读取测试环境 get_test_environments",
    ) or {}
    logger.info("CANoe 工程 %s：测试环境 %d 个", cfg_path.name, len(environments))
    seen: set[str] = set()
    for env in environments.values():
        for module_set in _env_module_sets(env):
            if module_set.title in seen:
                logger.info("测试模块 %s 在多个测试环境中重复出现，已去重", module_set.title)
                continue
            seen.add(module_set.title)
            script.cases.append(module_set)

    if not script.cases:
        logger.warning("CANoe 工程 %s 未读取到任何测试模块/用例（环境 %d 个）", cfg_path.name, len(environments))
        raise NoTestDataError("该工程中未读取到任何数据")
    logger.info("CANoe 工程 %s 解析完成：%d 个测试模块，共 %d 条用例",
                cfg_path.name, len(script.cases), count_cases(script.cases))
    return script


def _configuration_full_name(application) -> str:
    """轮询探测用：配置尚未就绪时属于正常情况，不记录日志。"""
    return _try(lambda: application.configuration.full_name) or ""


def _wait_configuration_loaded(app, cfg_path: Path, timeout: float) -> bool:
    """轮询目标配置的 Configuration.FullName，而不是 Application.FullName。"""
    target = str(cfg_path.resolve()).lower()
    deadline = time.monotonic() + timeout
    application = getattr(app, "application", app)
    while True:
        if _configuration_full_name(application).lower() == target:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.2)


_gen_py_cleaned = False


def _quit_canoe(canoe) -> None:
    """退出 CANoe、关闭工程并释放 COM 口（容错，不影响解析结果）。

    仅 ``close()`` 断开 COM 会话不会关闭工程，CANoe 进程会一直占用 COM 口，
    所以必须 ``quit()``。旧版 py_canoe 的 ``quit()`` 不接受 timeout 参数，
    回退裸调用；退出失败时至少断开 COM 会话。
    """
    application = getattr(canoe, "application", None)
    try:
        try:
            canoe.quit(timeout=QUIT_TIMEOUT_S)
        except TypeError:
            canoe.quit()  # 旧版 quit() 不接受 timeout 参数
        return
    except Exception as ex:
        logger.warning("CANoe 退出失败，改为断开 COM 会话（%s: %s）", type(ex).__name__, ex, exc_info=True)
    _try(lambda: application.close(), what="断开 COM 会话 application.close")  # 退出失败：至少断开 COM 会话


def create_canoe_session(py_canoe_log_dir: str = ""):
    """创建 py_canoe 会话。gen_py 缓存只在进程内首次创建时清理：
    同进程后续会话再次清理会让已加载的 COM 包装类失效（Sequence 项变为 None，用例枚举为空）。
    """
    global _gen_py_cleaned
    from py_canoe import CANoe

    kwargs = {"clean_gen_py_cache": not _gen_py_cleaned}
    _gen_py_cleaned = True
    if py_canoe_log_dir:
        kwargs["py_canoe_log_dir"] = py_canoe_log_dir
    try:
        return CANoe(**kwargs)
    except TypeError:
        # py-canoe 旧版本没有 clean_gen_py_cache 参数：保持兼容。
        kwargs.pop("clean_gen_py_cache")
        return CANoe(**kwargs)


def _attach_loaded_configuration(canoe, cfg_path: Path) -> bool:
    """尝试附着到已运行且已加载目标工程的 CANoe，返回是否可直接读取。"""
    try:
        if not canoe.attach_to_active_application():
            logger.info("未发现已运行的 CANoe 应用，改为打开工程")
            return False
    except Exception:
        logger.warning("附着 CANoe 异常，改为打开工程", exc_info=True)
        return False
    if _wait_configuration_loaded(canoe, cfg_path, 1):
        return True
    logger.info("已附着到 CANoe，但目标工程未加载，改为打开工程")
    return False


def parse_canoe_cfg(cfg_path: Path | str) -> Script:
    """打开 CANoe 工程解析测试模块与用例，返回 Script 实体。

    优先附着到已加载目标工程；否则以正常 GUI 模式（``visible=True``）
    打开工程并启用 COM 事件等待 Open 完成；只读取测试配置树中的静态数据，
    不启动 measurement、不执行测试。

    解析完成后（无论成功失败）退出 CANoe 并释放 COM 口，不论 CANoe 是本程序打开的
    还是附着到用户已运行的实例：只断开 COM 会话时 CANoe 仍占用 COM 口，后续任务无法获取控制权。

    工程未加载完成时**不读取**测试树（半加载数据残缺且不可信）：``open()``
    超时后再等 :data:`OPEN_GRACE_S` 秒宽限确认就绪，仍未就绪则抛
    RuntimeError，绝不返回错误的用例数据。
    """
    cfg_path = Path(cfg_path)
    if cfg_path.suffix.lower() != ".cfg":
        raise ValueError(f"请选择 CANoe 工程的 .cfg 文件：{cfg_path}")

    logger.info("开始解析 CANoe 工程：%s", cfg_path)
    try:
        canoe = create_canoe_session()
    except ImportError as ex:
        logger.error("加载 py_canoe 失败：%s", ex)
        raise RuntimeError("加载 py_canoe 失败（依赖 pywin32），请在本机执行 uv sync --locked 或 pip install pywin32") from ex

    try:
        if _attach_loaded_configuration(canoe, cfg_path):
            logger.info("已附着到已加载的目标工程，直接读取测试树")
            return _build_script(cfg_path, canoe.application)

        try:
            opened = canoe.open(
                str(cfg_path),
                visible=True,  # 不用无头模式：与手动打开行为一致
                auto_save=False,
                prompt_user=False,
                timeout=OPEN_TIMEOUT_S,
            )
        except Exception as ex:
            logger.exception("打开 CANoe 工程失败：%s", cfg_path)
            raise RuntimeError(
                f"打开 CANoe 工程失败（需要 Windows 且已安装 Vector CANoe >= 11）：{ex}"
            ) from ex
        logger.info("打开工程返回 %s，等待配置加载（超时 %ss，宽限 %ss）", opened, OPEN_TIMEOUT_S, OPEN_GRACE_S)
        if not _wait_configuration_loaded(canoe, cfg_path, OPEN_GRACE_S):
            if opened:
                logger.error("CANoe 已打开，但目标配置仍未就绪：%s", cfg_path)
                raise RuntimeError(f"CANoe 已打开，但目标配置未就绪：{cfg_path}")
            logger.error("打开 CANoe 工程超时，目标配置未加载完成：%s", cfg_path)
            raise RuntimeError(
                f"打开 CANoe 工程超时（{OPEN_TIMEOUT_S + OPEN_GRACE_S} 秒内未加载完成），"
                f"为避免读到残缺的用例数据已中止解析：{cfg_path}"
            )
        return _build_script(cfg_path, canoe.application)
    finally:
        _quit_canoe(canoe)
