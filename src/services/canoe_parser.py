"""CANoe 测试工程解析。

通过 py_canoe 打开 ``.cfg`` 工程，读取测试环境/测试模块/测试用例信息，
生成 :class:`Script` 实体（与 pytest 解析结果同构，可被脚本页展示、
任务页筛选用例）。

数据来源容错合并：TestModules 集合与 ``env.items``（官方包装）任一有
测试数据即可（部分工程未配置 TestModules，读不到属正常）；全部为空时
抛出 :class:`NoTestDataError`。

除了一处兼容垫片（:func:`_resolve_to_test_module`，因 py_canoe 在
CANoe 18.5 上把 Items 项包装为缺少 Sequence 接口的 ITestSetupItem），
其余读取全部通过 py_canoe 现成接口完成。

注意：解析是**纯静态读取**——打开工程后直接读取测试配置树，
不启动 measurement、不执行任何测试（工程不会“跑起来”）。
"""

from __future__ import annotations

from pathlib import Path

from models import CaseSet, Script, SingleCase


class NoTestDataError(RuntimeError):
    """工程中未读取到任何测试数据。"""


def _try(fn, default=None):
    try:
        return fn()
    except Exception:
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
        return None

    def call():
        import win32com.client.gencache

        raw = session._resolve_handle(proxy._handle)
        tlib = win32com.client.gencache.EnsureModule(
            "{7F31DEB0-5BCC-11D3-8562-00105A3E017B}", 0, 1, 76  # CANoe 类型库
        )
        typed = tlib.ITSTestModule7.ITSTestModule7(raw._oleobj_)  # Ex 接口
        return fn(typed)

    return _try(lambda: session.invoke(call))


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


def _module_cases(module) -> list[tuple[str, str, list]]:
    """读取测试模块的用例树节点 ``[(名字, 描述, [子节点])]``。

    优先使用 py_canoe 的 ``TestModule.get_all_test_cases()``（扁平结果，
    无子节点）；CANoe 18.5 等类型库缺 Sequence 接口时，先探测
    ``module.sequence`` 是否可用——不可用就跳过官方入口直接走兼容垫片，
    避免触发 py_canoe 内部的报错日志（其 get_all_test_cases 吞异常后
    只剩 ERROR 噪音）。保留测试组层级的嵌套结果也来自垫片。
    模块没有配置用例数据属正常，返回空列表。
    """
    if _try(lambda: module.sequence) is not None:
        cases = _try(lambda: module.get_all_test_cases()) or {}
        if cases:
            return [
                (str(name), str(_try(lambda c=case: c.title) or ""), [])
                for name, case in cases.items()
            ]
    return _compat_fetch_cases(module)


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
        description = str(_try(lambda: module.full_name) or "")
        module_set = CaseSet(title=name, description=description)
        _append_case_nodes(module_set, _module_cases(module))
        if not module_set.cases:
            # 模块未暴露用例时，以模块本身作为一条可选执行项
            module_set.cases.append(SingleCase(name=name, description=description))
        sets[name] = module_set

    def add_items(items) -> None:
        """TestSetupItems：item() 官方包装出 TestModule / TestSetupFolder。"""
        for wrapped in _try(lambda: items.item()) or []:
            if hasattr(wrapped, "get_all_test_cases"):
                add_module(_try(lambda w=wrapped: w.name), wrapped)
            elif hasattr(wrapped, "items"):
                add_items(wrapped.items)  # TestSetupFolder：递归其中的模块

    # 来源1：TestModules 集合（官方递归）
    for name, module in (_try(lambda: env.get_all_test_modules()) or {}).items():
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
    environments = _try(lambda: app.configuration.get_test_environments()) or {}
    seen: set[str] = set()
    for env in environments.values():
        for module_set in _env_case_sets(env):
            if module_set.title in seen:
                continue
            seen.add(module_set.title)
            script.cases.append(module_set)

    if not any(set_.cases for set_ in script.cases):
        raise NoTestDataError("该工程中未读取到任何数据")
    return script


def parse_canoe_cfg(cfg_path: Path | str) -> Script:
    """打开 CANoe 工程解析测试模块与用例，返回 Script 实体。

    以无 GUI（``visible=False``）、无 COM 事件（``enable_events=False``）
    的服务器模式打开工程，加快读取速度；只读取测试配置树中的静态数据，
    不启动 measurement、不执行测试；解析完成后关闭 CANoe。
    """
    cfg_path = Path(cfg_path)
    if cfg_path.suffix.lower() != ".cfg":
        raise ValueError(f"请选择 CANoe 工程的 .cfg 文件：{cfg_path}")

    try:
        from py_canoe.core.application import Application
    except ImportError as ex:
        raise RuntimeError("缺少 py_canoe 库，请先执行：pip install py-canoe") from ex

    app = Application(enable_events=False)  # 无 COM 事件，轮询方式更稳更快
    try:
        try:
            app.open(
                str(cfg_path),
                visible=False,  # 无 GUI 方式打开，加快读取速度
                auto_save=False,
                prompt_user=False,
                timeout=30,  # 库默认仅 5s，冷启动/首次生成 COM 类型库不够用
            )
        except Exception as ex:
            raise RuntimeError(
                f"打开 CANoe 工程失败（需要 Windows 且已安装 Vector CANoe >= 11）：{ex}"
            ) from ex
        # 无 license 等场景下工程可能未完全就绪（open 超时返回 False），
        # 但测试配置树往往已可读取——不以 open 返回值判失败，读不到数据才提示
        return _build_script(cfg_path, app)
    finally:
        try:
            # enable_events=False 时没有事件汇，OnQuit 回调不会置位 QUIT，
            # quit() 会白等到超时（py_canoe 缺陷）——先置位跳过无效等待
            app.application_events.QUIT = True
        except Exception:
            pass
        try:
            app.quit(timeout=5)  # 置位成功则立即返回；置位失败最多等 5s
        except Exception:
            pass
