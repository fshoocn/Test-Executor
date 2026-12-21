"""轻量消息模板引擎：Vue 风格 ``{{ }}`` 插值 + ``{% %}`` 控制块。

支持的语法（无需第三方依赖，表达式经 AST 白名单安全求值）::

    {{ 变量 }}                        插值：支持 a.b.c 链式取值、下标 a[0]
    {{ count | default(0) }}          过滤器：default / lower / upper / length
    {% if score >= 90 %} … {% elif score >= 60 %} … {% else %} … {% endif %}
    {% for t in tasks %} … {% endfor %}
    {% for t in tasks %} … {% empty %} … {% endfor %}   空列表分支

表达式支持：``== != > >= < <= in``、``and / or / not``、``+ - * // %``、
括号、字符串与数字字面量、``true/false/none``。for 循环内可用
``loop.index``（从 1 开始）、``loop.index0``、``loop.first``、``loop.last``。

未定义变量按 Vue 习惯渲染为空字符串并在 :func:`render` 的
``undefined`` 回调中通报（默认静默），不会中断渲染。
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable
from typing import Any

__all__ = ["TemplateError", "render"]


class TemplateError(ValueError):
    """模板语法或求值错误。"""


# ---------------- 词法：切成文本 / {{ 输出 }} / {% 控制 %} 片段 ----------------

_TOKEN_RE = re.compile(r"({{.*?}}|{%.*?%})", re.DOTALL)


def _tokenize(template: str) -> list[tuple[str, str]]:
    """把模板切成 (kind, text) 列表，kind ∈ {"text", "output", "block"}。"""
    tokens: list[tuple[str, str]] = []
    for part in _TOKEN_RE.split(template):
        if not part:
            continue
        if part.startswith("{{") and part.endswith("}}"):
            tokens.append(("output", part[2:-2].strip()))
        elif part.startswith("{%") and part.endswith("%}"):
            tokens.append(("block", part[2:-2].strip()))
        else:
            tokens.append(("text", part))
    return tokens


# ---------------- 语法树节点 ----------------


class _Node:
    def render(self, ctx: dict, out: list[str], undefined: Callable[[str], None]) -> None:
        raise NotImplementedError


class _Text(_Node):
    def __init__(self, text: str):
        self.text = text

    def render(self, ctx, out, undefined):
        out.append(self.text)


class _Output(_Node):
    def __init__(self, expr_src: str):
        self.expr_src = expr_src

    def render(self, ctx, out, undefined):
        value = _eval_expr(self.expr_src, ctx, undefined)
        out.append("" if value is None else str(value))


class _If(_Node):
    def __init__(self):
        # [(条件表达式 or None(=else), body)]
        self.branches: list[tuple[str | None, list[_Node]]] = []

    def render(self, ctx, out, undefined):
        for cond, body in self.branches:
            if cond is None or _truthy(_eval_expr(cond, ctx, undefined)):
                _render_nodes(body, ctx, out, undefined)
                return


class _For(_Node):
    def __init__(self, var: str, expr_src: str):
        self.var = var
        self.expr_src = expr_src
        self.body: list[_Node] = []
        self.empty: list[_Node] = []

    def render(self, ctx, out, undefined):
        iterable = _eval_expr(self.expr_src, ctx, undefined)
        items = _to_list(iterable)
        if not items:
            _render_nodes(self.empty, ctx, out, undefined)
            return
        last = len(items) - 1
        for i, item in enumerate(items):
            scope = dict(ctx)
            scope[self.var] = item
            scope["loop"] = {
                "index": i + 1,
                "index0": i,
                "first": i == 0,
                "last": i == last,
            }
            _render_nodes(self.body, scope, out, undefined)


def _render_nodes(nodes: list[_Node], ctx: dict, out: list[str], undefined) -> None:
    for node in nodes:
        node.render(ctx, out, undefined)


# ---------------- 解析：块标签递归下降 ----------------


def _parse(tokens: list[tuple[str, str]]) -> list[_Node]:
    nodes, rest = _parse_until(tokens, 0, stop=None)
    if rest != len(tokens):
        raise TemplateError(f"多余的结束标签: {tokens[rest][1]!r}")
    return nodes


def _parse_until(
    tokens: list[tuple[str, str]], pos: int, stop: set[str] | None
) -> tuple[list[_Node], int]:
    """解析到遇到 stop 中的块标签为止（该标签留给上层消费）。"""
    nodes: list[_Node] = []
    while pos < len(tokens):
        kind, text = tokens[pos]
        if kind == "text":
            nodes.append(_Text(text))
            pos += 1
            continue
        if kind == "output":
            if not text:
                raise TemplateError("空的 {{ }} 插值")
            nodes.append(_Output(text))
            pos += 1
            continue
        # kind == "block"
        keyword = text.split(None, 1)[0] if text else ""
        if stop and keyword in stop:
            return nodes, pos
        if keyword == "if":
            node, pos = _parse_if(tokens, pos)
            nodes.append(node)
        elif keyword == "for":
            node, pos = _parse_for(tokens, pos)
            nodes.append(node)
        else:
            raise TemplateError(f"未知或不配对的标签: {{% {text} %}}")
    if stop:
        raise TemplateError(f"缺少结束标签（需要其中之一: {sorted(stop)}）")
    return nodes, pos


def _parse_if(tokens: list[tuple[str, str]], pos: int) -> tuple[_If, int]:
    """``tokens[pos]`` 为 ``if <条件>``，解析到配对的 ``endif`` 为止。"""
    node = _If()
    parts = tokens[pos][1].split(None, 1)
    if len(parts) < 2 or not parts[1].strip():
        raise TemplateError("{% if %} 缺少条件表达式")
    cond_src = parts[1].strip()
    while True:
        body, pos = _parse_until(tokens, pos + 1, stop={"elif", "else", "endif"})
        node.branches.append((cond_src, body))
        if pos >= len(tokens):
            raise TemplateError("缺少 {% endif %}")
        stop_parts = tokens[pos][1].split(None, 1)
        keyword = stop_parts[0] if stop_parts else ""
        if keyword == "endif":
            return node, pos + 1  # 消费 endif
        if keyword == "elif":
            if len(stop_parts) < 2 or not stop_parts[1].strip():
                raise TemplateError("{% elif %} 缺少条件表达式")
            cond_src = stop_parts[1].strip()
            continue
        # keyword == "else"：else 后只允许 endif，且不再有分支条件
        body, pos = _parse_until(tokens, pos + 1, stop={"endif"})
        node.branches.append((None, body))
        return node, pos + 1  # 消费 endif


def _parse_for(tokens: list[tuple[str, str]], pos: int) -> tuple[_For, int]:
    _, text = tokens[pos]
    m = re.fullmatch(r"for\s+(\w+)\s+in\s+(.+)", text, re.DOTALL)
    if not m:
        raise TemplateError(f"for 语法应为 {{% for x in 表达式 %}}，实际: {{% {text} %}}")
    node = _For(m.group(1), m.group(2).strip())
    body, pos = _parse_until(tokens, pos + 1, stop={"empty", "endfor"})
    node.body = body
    if pos >= len(tokens):
        raise TemplateError("缺少 {% endfor %}")
    stop_parts = tokens[pos][1].split(None, 1)
    if stop_parts and stop_parts[0] == "empty":
        empty, pos = _parse_until(tokens, pos + 1, stop={"endfor"})
        node.empty = empty
        if pos >= len(tokens):
            raise TemplateError("缺少 {% endfor %}")
    return node, pos + 1  # 消费 endfor


# ---------------- 表达式：AST 白名单求值 ----------------


_ALLOWED_NODES = (
    ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.UAdd, ast.USub,
    ast.BinOp, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod,
    ast.Compare, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn,
    ast.IfExp, ast.Name, ast.Load, ast.Constant, ast.Attribute, ast.Subscript, ast.Slice,
    ast.List, ast.Tuple, ast.Dict,
)

_BIN_OPS = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
}

_CMP_OPS = {
    ast.Eq: lambda a, b: a == b,
    ast.NotEq: lambda a, b: a != b,
    ast.Lt: lambda a, b: a < b,
    ast.LtE: lambda a, b: a <= b,
    ast.Gt: lambda a, b: a > b,
    ast.GtE: lambda a, b: a >= b,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}

# 过滤器：管道左侧值作为第一参数
_FILTERS = {
    "default": lambda v, d="": d if v is None or v == "" else v,
    "lower": lambda v: "" if v is None else str(v).lower(),
    "upper": lambda v: "" if v is None else str(v).upper(),
    "length": lambda v: len(v) if v is not None else 0,
}


def _eval_expr(src: str, ctx: dict, undefined: Callable[[str], None]) -> Any:
    src = src.strip()
    # 过滤器管道：只在顶层拆分（模板过滤器不接受带 | 的嵌套，够用即可）
    parts = _split_filters(src)
    value = _eval_ast(parts[0], ctx, undefined)
    for filt in parts[1:]:
        m = re.fullmatch(r"(\w+)\s*(?:\((.*)\))?", filt.strip(), re.DOTALL)
        if not m:
            raise TemplateError(f"过滤器语法错误: {filt!r}")
        name, args_src = m.group(1), m.group(2)
        fn = _FILTERS.get(name)
        if fn is None:
            raise TemplateError(f"未知过滤器: {name!r}")
        args: list[Any] = []
        if args_src and args_src.strip():
            args.append(_eval_ast(args_src, ctx, undefined))
        try:
            value = fn(value, *args)
        except Exception as ex:
            raise TemplateError(f"过滤器 {name!r} 求值失败: {ex}") from ex
    return value


def _split_filters(src: str) -> list[str]:
    """按顶层 ``|`` 拆分过滤器管道（忽略字符串字面量与括号内的 |）。"""
    parts: list[str] = []
    depth = 0
    quote: str | None = None
    start = 0
    for i, ch in enumerate(src):
        if quote:
            if ch == quote and (i == 0 or src[i - 1] != "\\"):
                quote = None
        elif ch in ("'", '"'):
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "|" and depth == 0:
            parts.append(src[start:i])
            start = i + 1
    parts.append(src[start:])
    return parts


def _eval_ast(src: str, ctx: dict, undefined: Callable[[str], None]) -> Any:
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError as ex:
        raise TemplateError(f"表达式语法错误: {src!r}（{ex.msg}）") from ex
    return _eval_node(tree.body, ctx, undefined)


def _eval_node(node: ast.AST, ctx: dict, undefined: Callable[[str], None]) -> Any:
    if not isinstance(node, _ALLOWED_NODES):
        raise TemplateError(f"表达式中不允许的语法: {type(node).__name__}")
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        name = node.id
        if name in ("true", "True"):
            return True
        if name in ("false", "False"):
            return False
        if name in ("none", "None"):
            return None
        if name in ctx:
            return ctx[name]
        undefined(name)
        return None
    if isinstance(node, ast.Attribute):
        obj = _eval_node(node.value, ctx, undefined)
        return _get_member(obj, node.attr, undefined)
    if isinstance(node, ast.Subscript):
        obj = _eval_node(node.value, ctx, undefined)
        key = _eval_node(node.slice, ctx, undefined)
        try:
            return obj[key]
        except (KeyError, IndexError, TypeError) as ex:
            raise TemplateError(f"下标访问失败: {obj!r}[{key!r}]（{ex}）") from ex
    if isinstance(node, ast.UnaryOp):
        operand = _eval_node(node.operand, ctx, undefined)
        if isinstance(node.op, ast.Not):
            return not _truthy(operand)
        if isinstance(node.op, ast.USub):
            return -operand
        return +operand
    if isinstance(node, ast.BoolOp):
        # 短路求值
        if isinstance(node.op, ast.And):
            value: Any = True
            for sub in node.values:
                value = _eval_node(sub, ctx, undefined)
                if not _truthy(value):
                    return value
            return value
        value = False
        for sub in node.values:
            value = _eval_node(sub, ctx, undefined)
            if _truthy(value):
                return value
        return value
    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left, ctx, undefined)
        right = _eval_node(node.right, ctx, undefined)
        fn = _BIN_OPS.get(type(node.op))
        if fn is None:
            raise TemplateError(f"不支持的运算符: {type(node.op).__name__}")
        try:
            return fn(left, right)
        except Exception as ex:
            raise TemplateError(f"运算失败: {left!r} {type(node.op).__name__} {right!r}（{ex}）") from ex
    if isinstance(node, ast.Compare):
        left = _eval_node(node.left, ctx, undefined)
        for op, comparator in zip(node.ops, node.comparators, strict=True):
            right = _eval_node(comparator, ctx, undefined)
            fn = _CMP_OPS.get(type(op))
            if fn is None:
                raise TemplateError(f"不支持的比较符: {type(op).__name__}")
            try:
                if not fn(left, right):
                    return False
            except TypeError as ex:
                raise TemplateError(f"比较失败: {left!r} 与 {right!r}（{ex}）") from ex
            left = right
        return True
    if isinstance(node, ast.IfExp):
        cond = _eval_node(node.test, ctx, undefined)
        return _eval_node(node.body if _truthy(cond) else node.orelse, ctx, undefined)
    if isinstance(node, ast.List):
        return [_eval_node(e, ctx, undefined) for e in node.elts]
    if isinstance(node, ast.Tuple):
        return tuple(_eval_node(e, ctx, undefined) for e in node.elts)
    if isinstance(node, ast.Dict):
        return {
            _eval_node(k, ctx, undefined): _eval_node(v, ctx, undefined)
            for k, v in zip(node.keys, node.values, strict=True)
        }
    raise TemplateError(f"表达式中不允许的语法: {type(node).__name__}")


def _get_member(obj: Any, attr: str, undefined: Callable[[str], None]) -> Any:
    if obj is None:
        undefined(attr)
        return None
    if isinstance(obj, dict):
        if attr in obj:
            return obj[attr]
        undefined(attr)
        return None
    # 对象属性访问：下划线开头（__class__ 等私有/魔术属性）一律不暴露给模板
    if attr.startswith("_"):
        undefined(attr)
        return None
    if hasattr(obj, attr):
        return getattr(obj, attr)
    undefined(attr)
    return None


def _to_list(value: Any) -> list:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    if isinstance(value, (dict, set)):
        return list(value)
    if isinstance(value, (str, bytes)) or not hasattr(value, "__iter__"):
        raise TemplateError(f"for 循环目标不可迭代: {value!r}")
    return list(value)


def _truthy(value: Any) -> bool:
    return bool(value)


# ---------------- 对外入口 ----------------


def render(
    template: str,
    context: dict[str, Any],
    undefined: Callable[[str], None] | None = None,
) -> str:
    """渲染模板。

    :param template: 模板文本（``{{ }}`` 插值 + ``{% %}`` 控制块）。
    :param context: 变量表（嵌套 dict / 对象 / 列表均可取值）。
    :param undefined: 未定义变量回调（收到变量名），默认静默。
    :raises TemplateError: 模板语法或求值错误。
    """
    on_undefined = undefined or (lambda name: None)
    tokens = _tokenize(template)
    nodes = _parse(tokens)
    out: list[str] = []
    try:
        _render_nodes(nodes, dict(context), out, on_undefined)
    except RecursionError as ex:
        raise TemplateError("模板嵌套过深") from ex
    return "".join(out)
