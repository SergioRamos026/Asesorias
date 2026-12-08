"""Plantillas locales con enteros acotados y expresiones SymPy sin evaluar código Python."""

import ast
import itertools
import math
import random
import re
import string

import sympy

FUNCTIONS = {
    "abs": sympy.Abs,
    "sqrt": sympy.sqrt,
    "sin": sympy.sin,
    "cos": sympy.cos,
    "tan": sympy.tan,
    "exp": sympy.exp,
    "log": sympy.log,
}
CONSTANTS = {"pi": sympy.pi, "E": sympy.E}
VARIABLES = {name: sympy.Symbol(name, real=True) for name in ("x", "y", "z", "t", "u", "v")}
RANGE_LINE = re.compile(r"([a-zA-Z][a-zA-Z_0-9]{0,23})\s*=\s*(-?\d{1,4})\s*\.\.\s*(-?\d{1,4})")


def parse_parameters(source):
    """Return variable ranges from lines such as ``a=-5..5``."""
    ranges = {}
    lines = [line.strip() for line in source.splitlines() if line.strip()]
    if len(lines) > 6:
        raise ValueError("La plantilla admite hasta seis parámetros.")
    for line in lines:
        match = RANGE_LINE.fullmatch(line)
        if not match:
            raise ValueError("Escribe cada parámetro en una línea con el formato a=-5..5.")
        name, lower, upper = match.groups()
        if name in ranges or name in FUNCTIONS or name in CONSTANTS:
            raise ValueError(f"El nombre de parámetro {name} está repetido o reservado.")
        lower, upper = int(lower), int(upper)
        if lower > upper or upper - lower > 1000:
            raise ValueError(f"Revisa el intervalo de {name}. Se admiten hasta 1001 valores por parámetro.")
        ranges[name] = range(lower, upper + 1)
    return ranges


def _parse(expression):
    expression = expression.strip().replace("^", "**")
    if not expression or len(expression) > 240:
        raise ValueError("Escribe una expresión de hasta 240 caracteres.")
    try:
        parsed = ast.parse(expression, mode="eval")
    except (SyntaxError, RecursionError) as error:
        raise ValueError("La expresión tiene un formato no compatible.") from error
    if len(tuple(ast.walk(parsed))) > 55:
        raise ValueError("Reduce la complejidad de la expresión.")
    return parsed.body


def _operation(node, left, right):
    if isinstance(node, ast.Add):
        return left + right
    if isinstance(node, ast.Sub):
        return left - right
    if isinstance(node, ast.Mult):
        return left * right
    if isinstance(node, ast.Div):
        if right == 0:
            raise ArithmeticError("Denominador cero.")
        return left / right
    if isinstance(node, ast.Mod) and left.is_Integer and right.is_Integer and right != 0:
        return sympy.Mod(left, right)
    if isinstance(node, ast.Pow) and right.is_Rational and abs(right) <= 12 and right.q <= 12:
        if left.is_Rational and (int(left.p).bit_length() + int(left.q).bit_length()) * max(abs(right), 1) > 1000:
            raise ArithmeticError("Potencia demasiado grande.")
        return left ** right
    raise ValueError("Solo se admiten +, -, *, /, % entre enteros y potencias racionales acotadas.")


def _evaluate(node, variables):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        if math.isfinite(node.value) and abs(node.value) <= 1_000_000:
            return sympy.Rational(str(node.value))
        raise ValueError("Utiliza números comprendidos entre −1 000 000 y 1 000 000.")
    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        if node.id in CONSTANTS:
            return CONSTANTS[node.id]
        raise ValueError(f"Variable desconocida: {node.id}.")
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _evaluate(node.operand, variables)
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp):
        return _operation(node.op, _evaluate(node.left, variables), _evaluate(node.right, variables))
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id in FUNCTIONS and len(node.args) == 1 and not node.keywords):
        value = _evaluate(node.args[0], variables)
        if value.is_number and node.func.id in ("sin", "cos", "tan", "exp") and abs(value) > 100:
            raise ArithmeticError("El argumento de la función supera el intervalo permitido.")
        return FUNCTIONS[node.func.id](value)
    raise ValueError("Usa aritmética, paréntesis y las funciones abs, sqrt, sin, cos, tan, exp y log.")


def _check_constraint(node, values):
    if isinstance(node, ast.BoolOp):
        results = (_check_constraint(value, values) for value in node.values)
        return all(results) if isinstance(node.op, ast.And) else any(results)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return not _check_constraint(node.operand, values)
    if not isinstance(node, ast.Compare):
        raise ValueError("Utiliza comparaciones como a!=0, a<b o 1<=b<=9.")
    operations = {
        ast.Eq: sympy.Eq, ast.NotEq: sympy.Ne, ast.Lt: sympy.Lt,
        ast.LtE: sympy.Le, ast.Gt: sympy.Gt, ast.GtE: sympy.Ge,
    }
    left = _evaluate(node.left, values)
    for op, right_node in zip(node.ops, node.comparators):
        if type(op) not in operations:
            raise ValueError("Utiliza comparaciones ==, !=, <, <=, > o >=.")
        right = _evaluate(right_node, values)
        try:
            if not bool(operations[type(op)](left, right)):
                return False
        except TypeError as error:
            raise ValueError("La restricción debe comparar valores reales de parámetros.") from error
        left = right
    return True


def _fill(pattern, values):
    try:
        fields = tuple(string.Formatter().parse(pattern))
    except ValueError as error:
        raise ValueError("Revisa las llaves del enunciado o del procedimiento.") from error
    parts = []
    for literal, field, spec, conversion in fields:
        parts.append(literal)
        if field is not None:
            if field not in values or spec or conversion:
                raise ValueError("Usa llaves con el nombre de un parámetro, por ejemplo {a}.")
            parts.append(str(values[field]))
    return "".join(parts)


def _candidates(ranges, rng):
    keys = tuple(ranges)
    options = tuple(ranges.values())
    if math.prod(map(len, options)) <= 900:
        combinations = list(itertools.product(*options))
        rng.shuffle(combinations)
        for combination in combinations:
            yield dict(zip(keys, combination))
    else:
        for _ in range(900):
            yield {key: rng.choice(ranges[key]) for key in keys}


def generate_problem(statement_pattern, answer_expression, parameters, constraints="", procedure="", rng=None):
    """Sample a valid instance with a finite symbolic or real answer."""
    answer_node = _parse(answer_expression)
    predicate = _parse(constraints) if constraints.strip() else None
    sample_values = dict.fromkeys(parameters, 0)
    _fill(statement_pattern, sample_values)
    _fill(procedure, sample_values)
    for params in _candidates(parameters, rng or random.Random()):
        values = {name: sympy.Integer(value) for name, value in params.items()}
        try:
            if predicate is not None and not _check_constraint(predicate, values):
                continue
            answer = _evaluate(answer_node, VARIABLES | values)
        except (ArithmeticError, TypeError):
            continue
        if answer.has(sympy.nan, sympy.oo, -sympy.oo, sympy.zoo) or answer.is_real is False:
            continue
        return {
            "statement": _fill(statement_pattern, params),
            "answer": str(answer),
            "procedure": _fill(procedure, params),
        }
    raise ValueError("No se encontró una combinación con respuesta real y finita. Revisa los intervalos y restricciones.")


def validate_template(statement_pattern, answer_expression, parameters, constraints="", procedure=""):
    generate_problem(statement_pattern, answer_expression, parameters, constraints, procedure, random.Random(0))


def equivalent_answer(candidate, expected):
    """Return whether two supported expressions agree or None for manual review."""
    try:
        candidate_value = _evaluate(_parse(candidate), VARIABLES)
        expected_value = _evaluate(_parse(expected), VARIABLES)
        difference = candidate_value - expected_value
        if difference.has(sympy.nan, sympy.oo, -sympy.oo, sympy.zoo) or difference.is_real is False:
            return None
        return sympy.simplify(difference) == 0
    except (ValueError, ArithmeticError, TypeError):
        return None
