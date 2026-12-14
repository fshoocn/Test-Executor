"""运行取消控制：UI 与执行线程共享的全局取消标志。

测试页“停止执行”按钮调用 :func:`request_cancel`；执行线程
（plan_runner / 任务执行器）通过 :func:`is_cancelled` 轮询并在安全点
终止当前任务、跳过剩余任务。

取消是**全局单例**语义，只作用于当前唯一运行——这与执行器的并发约束
一致：进程级单实例（services.single_instance）+ 服务层互斥
（plan_runner 的 _start_lock，同一时刻只允许一个运行中的测试任务）。
若将来允许多个运行并行，本模块需改为按运行实例持有 Event。
"""

from __future__ import annotations

import threading

_event = threading.Event()


def reset() -> None:
    """清除取消标志（每次新的计划运行开始时调用）。"""
    _event.clear()


def request_cancel() -> None:
    """请求取消当前正在执行的计划。"""
    _event.set()


def is_cancelled() -> bool:
    """当前计划是否已被请求取消。"""
    return _event.is_set()
