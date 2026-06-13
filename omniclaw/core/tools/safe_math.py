"""Bounded AST evaluator for calculator expressions."""

import ast
import math
import operator
from numbers import Real

_MAX_EXPRESSION_LENGTH = 256
_MAX_AST_NODES = 64
_MAX_INTEGER_BITS = 4096
_MAX_ABS_EXPONENT = 1000

_BINARY_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPERATORS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


class SafeMathError(ValueError):
    pass


def _validate_number(value: object) -> Real:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SafeMathError("只允许整数和浮点数。")
    if isinstance(value, int) and value.bit_length() > _MAX_INTEGER_BITS:
        raise SafeMathError("整数结果超过安全大小限制。")
    if isinstance(value, float) and not math.isfinite(value):
        raise SafeMathError("浮点结果不是有限数值。")
    return value


def _evaluate_node(node: ast.AST) -> Real:
    if isinstance(node, ast.Expression):
        return _evaluate_node(node.body)

    if isinstance(node, ast.Constant):
        return _validate_number(node.value)

    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPERATORS:
        operand = _evaluate_node(node.operand)
        return _validate_number(_UNARY_OPERATORS[type(node.op)](operand))

    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPERATORS:
        left = _evaluate_node(node.left)
        right = _evaluate_node(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > _MAX_ABS_EXPONENT:
            raise SafeMathError("指数超过安全限制。")
        result = _BINARY_OPERATORS[type(node.op)](left, right)
        return _validate_number(result)

    raise SafeMathError("表达式包含不允许的语法。")


def evaluate_math_expression(expression: str) -> Real:
    if not isinstance(expression, str) or not expression.strip():
        raise SafeMathError("表达式不能为空。")
    if len(expression) > _MAX_EXPRESSION_LENGTH:
        raise SafeMathError("表达式长度超过安全限制。")

    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as error:
        raise SafeMathError("表达式语法错误。") from error

    if sum(1 for _ in ast.walk(tree)) > _MAX_AST_NODES:
        raise SafeMathError("表达式过于复杂。")

    try:
        return _evaluate_node(tree)
    except (ArithmeticError, OverflowError) as error:
        raise SafeMathError(str(error)) from error
