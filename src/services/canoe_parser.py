"""CANoe 测试工程解析。

通过 py_canoe 打开 ``.cfg`` 工程，读取测试环境/测试模块/测试用例信息，
生成 :class:`Script` 实体（与 pytest 解析结果同构，可被脚本页展示、
任务页筛选用例）。

数据来源容错合并：TestModules 集合与 ``env.items``（官方包装）任一有
测试数据即可（部分工程未配置 TestModules，读不到属正常）；全部为空时
抛出 :class:`NoTestDataError`。

用例按测试组树读取（"测试模块 → 测试组 → 测试用例"，与 CANoe 测试配置
树一致）；另有一处兼容垫片（:func:`_compat_fetch_cases`，因 py_canoe 在
CANoe 18.5 上把 Items 项包装为缺少 Sequence 接口的 ITestSetupItem）。

注意：解析是**纯静态读取**——打开工程后直接读取测试配置树，
不启动 measurement、不执行任何测试（工程不会“跑起来”）。
"""

from __future__ import annotations

import time
from pathlib import Path

from models import CaseSet, Script, SingleCase
from models.case import count_cases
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


def run_with_typed_module(module, fn):
    """兼容入口：在 py_canoe 会话线程内以强类型 ITSTestModule7 对象执行
    ``fn(typed)`` 并返回其结果，失败返回 None。

    py_canoe 包装的 ITestSetupItem 缺 Sequence/SequenceEx 等接口（上游缺口），
    这里把底层对象转型后交给 ``fn``；执行/结果读取均可用。
    """
    proxy = getattr(module, "com_object", None)
    session = getattr(proxy, "_session", None)
    if session is None:
        logger.info("强类型读取：模块 %s 没有 COM 会话，跳过", getattr(module, "name", "?"))
        return None

    def call():
        import win32com
        import win32com.client.gencache

        logger.info("强类型读取：gen_py 目录 %s", getattr(win32com, "__gen_path__", "?"))
        raw = session._resolve_handle(proxy._handle)
        tlib = win32com.client.gencache.EnsureModule(
            "{7F31DEB0-5BCC-11D3-8562-00105A3E017B}", 0, 1, 76  # CANoe 类型库
        )
        typed = tlib.ITSTestModule7.ITSTestModule7(raw._oleobj_)  # Ex 接口
        return fn(typed)

    try:
        return session.invoke(call)
    except Exception as ex:
        logger.warning("强类型读取失败（%s: %s）", type(ex).__name__, ex, exc_info=True)
        return None


def _compat_fetch_cases(module) -> list[tuple[str, str, list]]:
    """兼容垫片：返回嵌套 ``[(名字, 标题, [子节点])]``（组含子节点、用例为空）。

    背景：CANoe 18.5 的 ``env.items`` 项被 py_canoe 包装成 ITestSetupItem
    （类型库中仅 Application/Enabled/Name/Parent），py_canoe 所有取用例的
    入口（``get_all_test_cases`` / ``get_all_test_case_verdicts`` /
    ``get_test_module_result``）都会因缺少 Sequence 接口而失败。这里经
    :func:`run_with_typed_module` 拿到强类型对象后递归测试组直读用例。
    上游修复后本函数可删除。

    说明：ITestSequenceItemEx 无 Title 属性，标题可能为空（名字本身已带
    用例编码）。
    """

    def walk_seq(seq) -> list:
        nodes: list = []
        for item in seq:
            name = str(_try(lambda i=item: i.Name) or "")
            if not name:
                continue
            title = str(_try(lambda i=item: i.Title) or "")
            nested = _try(lambda i=item: i.SequenceEx) or _try(
                lambda i=item: i.Sequence
            )
            children = walk_seq(nested) if nested is not None else []
            nodes.append((name, title, children))
        return nodes

    def collect(typed) -> list:
        return walk_seq(typed.SequenceEx)

    return run_with_typed_module(module, collect) or []


def _sequence_tree_cases(module, cast=None) -> list[tuple[str, str, list]]:
    """按测试组树读取用例节点 ``[(名字, 描述, [子节点])]``（保留组层级）。

    py_canoe 的 ``get_all_test_cases()`` 收集时会把测试组拍平；这里直接遍历
    模块 ``Sequence``（与 py_canoe 内部同源的 ITestGroup / ITestCase 接口），
    测试组递归保留层级，结果与 CANoe 测试配置树一致；untilend 等流程控制
    项不属于用例，自动跳过。CANoe 18.5 等类型库缺 Sequence 接口时探测失败
    返回空列表，交给后续来源。

    ``cast`` 为依赖注入的接口转型函数（测试用），默认用 win32com CastTo。
    """
    if cast is None:

        def cast(item, interface):
            import win32com.client

            return win32com.client.CastTo(item, interface)

    def walk(seq) -> list:
        nodes: list = []
        for item in seq:
            group = _try(lambda i=item: cast(i, "ITestGroup"))
            if group is not None:
                group_sequence = _try(lambda g=group: g.Sequence)
                sequence_count = _try(lambda s=group_sequence: s.Count)
                if isinstance(sequence_count, int):
                    children = walk(group_sequence) if sequence_count else []
                    if children:
                        title = str(_try(lambda g=group: g.Title) or "")
                        name = str(_try(lambda g=group: g.Name) or title)
                        nodes.append((name, title, children))
                    continue
            case = _try(lambda i=item: cast(i, "ITestCase"))
            if case is None:
                continue
            name = str(_try(lambda c=case: c.Name) or "")
            title = str(_try(lambda c=case: c.Title) or "")
            if name or title:
                nodes.append((name or title, title, []))
        return nodes

    seq = _try(lambda: module.sequence)
    if seq is None:
        seq = _try(lambda: module.com_object.Sequence)
    if seq is None:
        logger.info("测试树：模块 %s 无 Sequence 接口", getattr(module, "name", "?"))
        return []
    try:
        nodes = walk(seq)
    except Exception as ex:
        logger.warning("测试树遍历失败（%s: %s）", type(ex).__name__, ex, exc_info=True)
        return []
    if not nodes:
        logger.info("测试树：模块 %s 的 Sequence 中未找到用例节点", getattr(module, "name", "?"))
    return nodes


def _flat_cases(module) -> list[tuple[str, str, list]]:
    """py_canoe 扁平接口 ``get_all_test_cases()`` 读取用例（测试组被拍平）。

    CANoe 18.5 等类型库缺 Sequence 接口时该入口必失败且必刷 ERROR 日志，
    先探测 ``module.sequence`` 可用再调用，避免噪音。
    """
    if _try(lambda: module.sequence) is None:
        return []
    cases = _try(lambda: module.get_all_test_cases(), what="读取 get_all_test_cases") or {}
    return [
        (str(name), str(_try(lambda c=case: c.title) or ""), [])
        for name, case in cases.items()
    ]


def _module_cases(module) -> list[tuple[str, str, list]]:
    """读取测试模块的用例树节点 ``[(名字, 描述, [子节点])]``。

    依次尝试三种来源，任一有数据即返回：

    1. :func:`_sequence_tree_cases`——测试组树（保留组层级）；
    2. :func:`_compat_fetch_cases`——兼容垫片（缺 Sequence 接口时经强类型
       对象读取，同样保留组层级）；
    3. :func:`_flat_cases`——py_canoe 扁平接口（组被拍平，仅兜底）。

    模块没有配置用例数据属正常，返回空列表。
    """
    for fetch in (_sequence_tree_cases, _compat_fetch_cases, _flat_cases):
        nodes = fetch(module)
        if nodes:
            logger.info("模块 %s 用例来源：%s（%d 个节点）", getattr(module, "name", "?"), fetch.__name__, len(nodes))
            return nodes
    logger.info("模块 %s：三种来源均未读取到用例", getattr(module, "name", "?"))
    return []


def _append_case_nodes(target: CaseSet, nodes) -> None:
    """把 ``[(名字, 描述, [子节点])]`` 递归转成 CaseSet/SingleCase 挂到 target 下。"""
    for name, description, children in nodes:
        if children:
            group = CaseSet(title=name, description=description)
            _append_case_nodes(group, children)
            target.cases.append(group)
        else:
            target.cases.append(SingleCase(name=name, description=description))


def _env_case_sets(env) -> list[CaseSet]:
    """从一个测试环境收集测试模块（多来源容错合并，按名字去重）。

    全部通过 py_canoe 现成接口读取：

    - 来源1：``env.get_all_test_modules()``（官方递归，含文件夹内模块）；
    - 来源2：``env.items.item()``（官方 TestSetupItems，自动包装成
      TestModule / TestSetupFolder；文件夹经 ``folder.items`` 递归）。

    部分工程未配置 TestModules 集合（来源1 读不到属正常），任一来源有数据即可。
    """
    sets: dict[str, CaseSet] = {}

    def add_module(name, module) -> None:
        name = str(name or _try(lambda: module.name) or "")
        if not name or name in sets:
            return
        description = str(
            _try(lambda: module.full_name)
            or _try(lambda: module.com_object.FullName)
            or ""
        )
        module_set = CaseSet(title=name, description=description)
        _append_case_nodes(module_set, _module_cases(module))
        sets[name] = module_set

    def add_items(items) -> None:
        """TestSetupItems：item() 官方包装出 TestModule / TestSetupFolder。"""
        for wrapped in _try(lambda: items.item(), what="读取 env.items.item()") or []:
            if hasattr(wrapped, "get_all_test_cases"):
                add_module(_try(lambda w=wrapped: w.name), wrapped)
            elif hasattr(wrapped, "items"):
                add_items(wrapped.items)  # TestSetupFolder：递归其中的模块

    # 来源1：TestModules 集合（官方递归）
    for name, module in (_try(lambda: env.get_all_test_modules(), what="读取 get_all_test_modules") or {}).items():
        add_module(str(name), module)

    # 来源2：测试环境的 Items（官方包装，逐项判型）
    if hasattr(env, "items"):
        add_items(env.items)

    return list(sets.values())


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
    environments = _try(
        lambda: app.configuration.get_test_environments(),
        what="读取测试环境 get_test_environments",
    ) or {}
    logger.info("CANoe 工程 %s：测试环境 %d 个", cfg_path.name, len(environments))
    seen: set[str] = set()
    for env in environments.values():
        for module_set in _env_case_sets(env):
            if module_set.title in seen:
                continue
            seen.add(module_set.title)
            script.cases.append(module_set)
            logger.info("测试模块 %s：%d 条用例", module_set.title, count_cases(module_set.cases))

    if not any(set_.cases for set_ in script.cases):
        logger.warning("CANoe 工程 %s 未读取到任何测试模块/用例（环境 %d 个）", cfg_path.name, len(environments))
        raise NoTestDataError("该工程中未读取到任何数据")
    logger.info("CANoe 工程 %s 解析完成：%d 个测试模块，共 %d 条用例",
                cfg_path.name, len(script.cases), count_cases(script.cases))
    return script


def _wait_configuration_loaded(app, cfg_path: Path, timeout: float) -> bool:
    """轮询目标配置的 Configuration.FullName，而不是 Application.FullName。"""
    target = str(cfg_path.resolve()).lower()
    deadline = time.monotonic() + timeout
    while True:
        application = getattr(app, "application", app)
        loaded = _try(
            lambda: application.configuration.full_name
        )
        if str(loaded or "").lower() == target:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.2)


_gen_py_cleaned = False


def _quit_canoe(canoe) -> None:
    """解析完成后退出 CANoe、关闭工程并释放 COM 口（容错，不影响解析结果）。

    打开与附着两种会话都必须真正 ``quit()``：仅 ``close()`` 断开 COM 会话
    不会关闭工程，CANoe 进程会一直占用 COM 口。旧版 py_canoe 的 ``quit()``
    不接受 timeout 参数，回退裸调用；退出失败时至少断开 COM 会话。
    """
    application = getattr(canoe, "application", None)
    try:
        try:
            canoe.quit(timeout=QUIT_TIMEOUT_S)
        except TypeError:
            canoe.quit()  # 旧版 quit() 不接受 timeout 参数
        return
    except Exception as ex:
        logger.warning("CANoe 退出失败，改为断开 COM 会话（%s: %s）", type(ex).__name__, ex)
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


def parse_canoe_cfg(cfg_path: Path | str) -> Script:
    """打开 CANoe 工程解析测试模块与用例，返回 Script 实体。

    优先附着到已加载目标工程；否则以正常 GUI 模式（``visible=True``）
    打开工程并启用 COM 事件等待 Open 完成；只读取测试配置树中的静态数据，
    不启动 measurement、不执行测试。

    解析完成后（无论成功失败）统一 :func:`_quit_canoe` 退出 CANoe 并关闭
    工程，释放 COM 口；仅断开 COM 会话不关工程会让 CANoe 一直占用 COM 口。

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
        logger.error("缺少 py_canoe 库：%s", ex)
        raise RuntimeError("缺少 py_canoe 库，请先执行：pip install py-canoe") from ex

    application = None
    try:
        try:
            if canoe.attach_to_active_application():
                application = canoe.application
                if _wait_configuration_loaded(canoe, cfg_path, 1):
                    logger.info("已附着到已加载的目标工程，直接读取测试树")
                    return _build_script(cfg_path, application)
                logger.info("已附着到 CANoe，但目标工程未加载，改为打开工程")
            else:
                logger.info("未发现已运行的 CANoe 应用，改为打开工程")
        except NoTestDataError as ex:
            logger.warning("附着的工程未读取到用例，改为打开工程重试：%s", ex)
        except (AttributeError, TypeError) as ex:
            logger.info("附着 CANoe 失败（%s: %s），改为打开工程", type(ex).__name__, ex)
        except Exception as ex:
            logger.info("附着 CANoe 异常（%s: %s），改为打开工程", type(ex).__name__, ex)

        try:
            opened = canoe.open(
                str(cfg_path),
                visible=True,  # 不用无头模式：与手动打开行为一致
                auto_save=False,
                prompt_user=False,
                timeout=OPEN_TIMEOUT_S,
            )
        except Exception as ex:
            logger.error("打开 CANoe 工程失败（%s: %s）：%s", type(ex).__name__, ex, cfg_path)
            raise RuntimeError(
                f"打开 CANoe 工程失败（需要 Windows 且已安装 Vector CANoe >= 11）：{ex}"
            ) from ex
        application = canoe.application
        logger.info("打开工程返回 %s，等待配置加载（超时 %ss，宽限 %ss）", opened, OPEN_TIMEOUT_S, OPEN_GRACE_S)
        if not opened and not _wait_configuration_loaded(canoe, cfg_path, OPEN_GRACE_S):
            logger.error("打开 CANoe 工程超时，目标配置未加载完成：%s", cfg_path)
            raise RuntimeError(
                f"打开 CANoe 工程超时（{OPEN_TIMEOUT_S + OPEN_GRACE_S} 秒内未加载完成），"
                f"为避免读到残缺的用例数据已中止解析：{cfg_path}"
            )
        if not _wait_configuration_loaded(canoe, cfg_path, OPEN_GRACE_S):
            logger.error("CANoe 已打开，但目标配置仍未就绪：%s", cfg_path)
            raise RuntimeError(
                f"CANoe 已打开，但目标配置未就绪：{cfg_path}"
            )
        return _build_script(cfg_path, application)
    finally:
        # 成功/失败都退出 CANoe 并关闭工程，避免一直占用 COM 口
        _quit_canoe(canoe)
