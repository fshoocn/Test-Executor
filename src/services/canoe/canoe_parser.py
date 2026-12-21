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
from services.common import app_log

logger = app_log.get_logger(__name__)

OPEN_TIMEOUT_S = 60  # 冷启动 CANoe + 大型工程加载的上限
OPEN_GRACE_S = 15  # open 返回假值后的短加载宽限
QUIT_TIMEOUT_S = 30  # quit 等待上限（统一超时；原 runner/parser 两处不一致，已合并为一处）
EXIT_WAIT_S = 30  # quit 后等待 CANoe 进程真正退出的上限

# _attach_loaded_configuration 的探测结果
ATTACH_LOADED = "loaded"  # 已附着且目标工程已加载（可只读读取）
ATTACH_NONE = "none"  # 没有正在运行的 CANoe，可由本程序打开
ATTACH_BUSY = "busy"  # 已附着但目标工程未加载（用户正使用其它工程）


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


def quit_canoe(canoe, slog=None) -> None:
    """退出 CANoe、关闭工程并释放 COM 口（容错，不影响解析结果）。

    解析/执行收尾统一用它关闭 CANoe：py_canoe 的 quit 会先清除修改标志
    （不保存），因此**工程文件不会被写回**。仅 ``close()`` 断开 COM 会话
    不会关闭工程，CANoe 进程会一直占用 COM 口，所以必须 ``quit()``。
    旧版 py_canoe 的 ``quit()`` 不接受 timeout 参数，回退裸调用；
    退出失败时至少断开 COM 会话。

    quit 的 COM 调用返回≠进程退出：CANoe 进程可能滞后数秒才真正退出，
    这期间下一个任务（如 pytest 自带的 CANoe）Open 会报 com_error。
    因此退出后继续 :func:`wait_canoe_exit` 等进程真正退出再返回。
    """
    application = getattr(canoe, "application", None)
    try:
        try:
            canoe.quit(timeout=QUIT_TIMEOUT_S)
        except TypeError:
            canoe.quit()  # 旧版 quit() 不接受 timeout 参数
    except Exception as ex:
        logger.warning("CANoe 退出失败，改为断开 COM 会话（%s: %s）", type(ex).__name__, ex, exc_info=True)
        if slog:
            slog(f"（容错）quit 失败，改为断开 COM 会话: {type(ex).__name__}: {ex}")
        _try(lambda: application.close(), what="断开 COM 会话 application.close")  # 退出失败：至少断开 COM 会话
    _wait_and_report(slog)


def _wait_and_report(slog=None) -> None:
    """等待 CANoe 进程真正退出并记录结果（quit 成功/失败路径都要等）。"""
    if wait_canoe_exit():
        logger.info("CANoe 进程已退出，COM 控制权已释放")
        return
    logger.warning("CANoe 进程未在 %s 秒内退出，后续 CANoe 控制可能受影响", EXIT_WAIT_S)
    if slog:
        slog(f"!! CANoe 进程未在 {EXIT_WAIT_S} 秒内退出，后续任务的 CANoe 控制可能受影响")


def wait_canoe_exit(timeout: float | None = None) -> bool:
    """等待 CANoe 进程真正退出（COM 控制权/许可证完全释放）。

    ``quit()`` 成功只代表 COM Quit 调用完成，CANoe 进程仍可能滞后
    几秒才退出；不等进程消失就交棒给下一个任务（如 pytest 自带的
    CANoe 去 Open 配置）会因 COM 冲突报错。返回是否确认已退出。
    """
    if timeout is None:
        timeout = EXIT_WAIT_S  # 运行时取值（便于测试覆盖）
    deadline = time.monotonic() + timeout
    while True:
        if not _canoe_process_running():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.5)


def detach_canoe(canoe) -> None:
    """仅断开 COM 会话（不退出 CANoe、不关闭工程、不丢弃任何修改）。

    只用于“不应对 CANoe 会话做任何事”的场景：执行前的空闲探测、
    用户正使用其它工程时的解析中止。
    """
    application = getattr(canoe, "application", None)
    if application is not None:
        _try(lambda: application.close(), what="断开 COM 会话 application.close")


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


def _attach_loaded_configuration(canoe, cfg_path: Path) -> str:
    """探测正在运行的 CANoe 与目标工程的关系，返回 :data:`ATTACH_LOADED` /
    :data:`ATTACH_NONE` / :data:`ATTACH_BUSY`。

    仅做只读探测；正使用其它工程的 CANoe（ATTACH_BUSY）绝不能被
    ``open()`` 抢占（会替换掉用户打开的工程）。
    """
    try:
        if not canoe.attach_to_active_application():
            logger.info("未发现已运行的 CANoe 应用，改为打开工程")
            return ATTACH_NONE
    except Exception:
        logger.warning("附着 CANoe 异常，改为打开工程", exc_info=True)
        return ATTACH_NONE
    if _wait_configuration_loaded(canoe, cfg_path, 1):
        return ATTACH_LOADED
    logger.info("已附着到 CANoe，但目标工程未加载（用户正使用其它工程）")
    return ATTACH_BUSY


def _canoe_running() -> bool:
    """CANoe 是否已在运行（只探测，绝不启动新实例）。

    py_canoe 的 ``attach_to_active_application()`` 底层是 COM 激活，
    没有 CANoe 时会**直接拉起一个**（还会自动恢复上次的工程），不能拿它
    当“是否在运行”的判据。这里先查运行对象表（GetActiveObject，未运行
    时干净地报错、不启动任何东西），再兜底扫描进程名；任一为真即视为
    用户已开着 CANoe。
    """
    try:
        import win32com.client

        win32com.client.GetActiveObject("CANoe.Application")
        return True
    except Exception:
        pass
    return _canoe_process_running()


def _canoe_process_running() -> bool:
    """按进程名兜底探测 CANoe（canoe*），探测失败按未运行处理。"""
    try:
        import win32api
        import win32process

        for pid in win32process.EnumProcesses():
            try:
                handle = win32api.OpenProcess(0x0410, False, pid)  # QUERY_INFORMATION | VM_READ
                try:
                    exe_path = win32process.GetModuleFileNameEx(handle, 0)
                finally:
                    win32api.CloseHandle(handle)
            except Exception:
                continue  # 无权限/已退出的进程
            if Path(exe_path).name.lower().startswith("canoe"):
                return True
    except Exception:
        logger.exception("检测 CANoe 进程失败，按未运行处理")
    return False


def parse_canoe_cfg(cfg_path: Path | str) -> Script:
    """打开 CANoe 工程解析测试模块与用例，返回 Script 实体。

    CANoe 已在运行（按 :func:`_canoe_running` 探测，绝不因探测启动
    CANoe）且已加载目标工程时，附着做**只读**读取；CANoe 未运行时
    以正常 GUI 模式（``visible=True``）自行打开工程并启用 COM 事件
    等待 Open 完成。只读取测试配置树中的静态数据，不启动 measurement、
    不执行测试。

    **解析完成后（无论成败）关闭 CANoe**，附着到的实例也一并退出——
    不残留被打开的工程。全程**不修改工程文件**：打开时
    ``auto_save=False``，退出前清除修改标志但从不保存，.cfg 不会被写回。

    唯一例外：正在运行的 CANoe 若未加载目标工程（用户正使用其它
    工程），**不会**用 open() 抢占（那会替换掉用户打开的工程），
    也不会关闭用户的会话，只断开 COM 并抛 :class:`RuntimeError`
    提示用户先关闭 CANoe 或先在 CANoe 中打开目标工程。

    工程未加载完成时**不读取**测试树（半加载数据残缺且不可信）：``open()``
    超时后再等 :data:`OPEN_GRACE_S` 秒宽限确认就绪，仍未就绪则抛
    RuntimeError，绝不返回错误的用例数据。
    """
    cfg_path = Path(cfg_path)
    if cfg_path.suffix.lower() != ".cfg":
        raise ValueError(f"请选择 CANoe 工程的 .cfg 文件：{cfg_path}")

    logger.info("开始解析 CANoe 工程：%s", cfg_path)
    running_before = _canoe_running()  # 创建 COM 会话前探测：绝不因探测而启动 CANoe
    logger.info("CANoe 运行状态：%s", "已在运行" if running_before else "未运行")
    try:
        canoe = create_canoe_session()
    except ImportError as ex:
        logger.error("加载 py_canoe 失败：%s", ex)
        raise RuntimeError("加载 py_canoe 失败（依赖 pywin32），请在本机执行 uv sync --locked 或 pip install pywin32") from ex

    busy = False  # 用户正使用其它工程：中止且绝不关闭其会话
    try:
        if running_before:
            state = _attach_loaded_configuration(canoe, cfg_path)
            if state == ATTACH_LOADED:
                logger.info("已附着到已加载的目标工程，直接读取测试树")
                return _build_script(cfg_path, canoe.application)
            busy = True
            raise RuntimeError(
                "检测到 CANoe 正在运行且未加载目标工程。为避免替换用户打开的工程，"
                "已中止解析。请先关闭 CANoe，或在 CANoe 中打开该工程后重试。"
            )

        # 没有 CANoe 在运行：本程序自行打开工程（读取完成后退出，不写回工程文件）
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
        if busy:
            logger.info("用户正使用其它工程：保持 CANoe 运行，仅断开 COM 会话")
            detach_canoe(canoe)
        else:
            # 解析结束关闭 CANoe（附着的实例也退出）：不残留被打开的工程；
            # 全程不写回 .cfg（open 用 auto_save=False，quit 清修改标志但从不保存）
            logger.info("解析收尾：关闭 CANoe（不写回工程文件）")
            quit_canoe(canoe)
