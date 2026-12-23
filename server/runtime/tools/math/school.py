"""Bounded arithmetic tools for middle and high school mathematics."""

from fractions import Fraction
from math import comb, hypot, isqrt, lcm, radians, sin
from operator import ge, gt, le, lt
from statistics import mean, median, pvariance
from typing import Annotated, Literal

from langchain_core.tools import tool
from pydantic import Field


SmallInteger = Annotated[int, Field(strict=True, ge=-10**9, le=10**9)]
DataPoint = Annotated[float, Field(ge=-10**9, le=10**9, allow_inf_nan=False)]
PositiveInteger = Annotated[int, Field(strict=True, ge=1, le=10**9)]
Count = Annotated[int, Field(strict=True, ge=0, le=1000)]
Relation = Literal["<", "<=", ">", ">="]
_ALL_REAL = ["(-∞, +∞)"]


def _real_quadratic_roots(a: int, b: int, discriminant: int) -> list[str]:
    if discriminant < 0:
        return []
    root = isqrt(discriminant)
    if root * root == discriminant:
        return [str(value) for value in sorted({
            Fraction(-b - root, 2 * a), Fraction(-b + root, 2 * a),
        })]
    if a < 0:
        a, b = -a, -b
    return [f"({-b} - √{discriminant})/{2*a}", f"({-b} + √{discriminant})/{2*a}"]


@tool
def calculate_fractions(
    a: SmallInteger, b: SmallInteger, c: SmallInteger, d: SmallInteger,
    operation: Literal["add", "subtract", "multiply", "divide"],
) -> dict:
    """精确计算分数 a/b 与 c/d 的加、减、乘、除。返回最简分数，加减法另返回通分步骤。"""
    if b == 0 or d == 0 or (operation == "divide" and c == 0):
        return {"error": "分母和除数必须非零。"}
    left, right = Fraction(a, b), Fraction(c, d)
    if operation in ("add", "subtract"):
        denominator = lcm(left.denominator, right.denominator)
        result = left + right if operation == "add" else left - right
        return {
            "common_denominator": denominator,
            "converted_numerators": [int(left * denominator), int(right * denominator)],
            "result": str(result),
        }
    result = left * right if operation == "multiply" else left / right
    return {"result": str(result)}


@tool
def solve_school_polynomial(a: SmallInteger, b: SmallInteger, c: SmallInteger) -> dict:
    """在实数范围解 ax²+bx+c=0。系数为整数，解一次方程时 a=0。二次函数另返回判别式和顶点。"""
    if a == 0:
        if b == 0:
            return {"status": "all_real_numbers" if c == 0 else "no_real_solution"}
        return {"solutions": [str(Fraction(-c, b))]}
    delta = b*b - 4*a*c
    report = {
        "discriminant": delta,
        "vertex": [str(Fraction(-b, 2*a)), str(Fraction(-delta, 4*a))],
    }
    return {**report, "solutions": _real_quadratic_roots(a, b, delta)}


@tool
def solve_school_inequality(a: SmallInteger, b: SmallInteger, c: SmallInteger, relation: Relation) -> dict:
    """解实数范围的一元一次或二次不等式 ax²+bx+c 与 0 的比较。一次不等式令 a=0。返回区间并集。"""
    strict = relation in ("<", ">")
    positive = relation in (">", ">=")
    left = "(" if strict else "["
    right = ")" if strict else "]"
    if a == b == 0:
        compare = {"<": lt, "<=": le, ">": gt, ">=": ge}[relation]
        intervals = _ALL_REAL if compare(c, 0) else []
        return {"intervals": intervals}

    if a == 0:
        root = str(Fraction(-c, b))
        interval = f"{left}{root}, +∞)" if (b > 0) == positive else f"(-∞, {root}{right}"
        return {"intervals": [interval]}

    delta = b * b - 4 * a * c
    outside = (a > 0) == positive
    roots = _real_quadratic_roots(a, b, delta)
    if not roots:
        intervals = _ALL_REAL if outside else []
    elif len(roots) == 1:
        root = roots[0]
        if outside:
            intervals = [f"(-∞, {root})", f"({root}, +∞)"] if strict else _ALL_REAL
        else:
            intervals = [] if strict else [f"[{root}, {root}]"]
    else:
        lower, upper = roots
        intervals = [f"(-∞, {lower}{right}", f"{left}{upper}, +∞)"] if outside else [f"{left}{lower}, {upper}{right}"]
    return {"discriminant": delta, "intervals": intervals}


@tool
def analyze_coordinate_geometry(
    ax: SmallInteger, ay: SmallInteger, bx: SmallInteger, by: SmallInteger,
    cx: SmallInteger | None = None, cy: SmallInteger | None = None,
) -> dict:
    """给出平面上两点的距离平方、近似距离、中点、斜率和直线方程。提供第三点时也给出三角形面积与共线判断。"""
    if (cx is None) != (cy is None):
        return {"error": "第三个点需要同时提供横纵坐标。"}
    dx, dy = bx - ax, by - ay
    line = None
    if dx == 0 and dy:
        line = {"a": 1, "b": 0, "c": -ax}
    elif dx:
        slope = Fraction(dy, dx)
        line = {"a": slope.numerator, "b": -slope.denominator, "c": slope.denominator * ay - slope.numerator * ax}
    report = {
        "distance_squared": dx*dx + dy*dy,
        "distance_approx": hypot(dx, dy),
        "midpoint": [str(Fraction(ax + bx, 2)), str(Fraction(ay + by, 2))],
        "slope": str(Fraction(dy, dx)) if dx else None,
        "line_ax_plus_by_plus_c_equals_zero": line,
    }
    if cx is not None and cy is not None:
        twice_area = abs(dx * (cy - ay) - dy * (cx - ax))
        report.update(triangle_area=str(Fraction(twice_area, 2)), collinear=twice_area == 0)
    return report


@tool
def analyze_triangle_sides(a: DataPoint, b: DataPoint, c: DataPoint) -> dict:
    """按三条边判断能否组成三角形，给出周长、角型、边型和海伦公式的面积。边长可为小数。"""
    short, middle, long = sorted(Fraction(str(value)) for value in (a, b, c))
    if short <= 0 or short + middle <= long:
        return {"valid": False, "reason": "边长须大于零，且两条较短边的和须大于最长边。"}
    perimeter = short + middle + long
    half = perimeter / 2
    area_squared = half * (half - short) * (half - middle) * (half - long)
    difference = short**2 + middle**2 - long**2
    distinct = len({short, middle, long})
    return {
        "valid": True,
        "side_type": ("等边", "等腰", "不等边")[distinct - 1],
        "angle_type": "直角" if difference == 0 else ("锐角" if difference > 0 else "钝角"),
        "perimeter": str(perimeter),
        "area_squared": str(area_squared),
        "area_approx": float(area_squared) ** 0.5,
    }


_SPECIAL_TRIG = {
    0: ("0", "1", "0"),
    30: ("1/2", "√3/2", "√3/3"),
    45: ("√2/2", "√2/2", "1"),
    60: ("√3/2", "1/2", "√3"),
    90: ("1", "0", None),
}


def _signed_value(value: str | None, negative: bool) -> str | None:
    return "-" + value if negative and value is not None and value != "0" else value


@tool
def evaluate_school_trig(
    numerator: SmallInteger, denominator: PositiveInteger = 1,
    unit: Literal["degrees", "pi_radians"] = "degrees",
) -> dict:
    """给出角的正弦、余弦、正切。unit=degrees 算角度，pi_radians 算 (分子/分母)π 弧度。特殊角返回精确值。"""
    degrees = Fraction(numerator, denominator) * (180 if unit == "pi_radians" else 1)
    angle = degrees % 360
    reference = min(angle % 180, 180 - angle % 180)
    special = _SPECIAL_TRIG.get(reference)
    if special is not None:
        sine, cosine, tangent = special
        sin_negative = angle > 180
        cos_negative = 90 < angle < 270
        return {
            "degrees": str(degrees), "exact": True,
            "sin": _signed_value(sine, sin_negative),
            "cos": _signed_value(cosine, cos_negative),
            "tan": _signed_value(tangent, sin_negative != cos_negative),
        }
    # Evaluate at the reference angle to avoid cancellation near quadrant axes.
    abs_sin = sin(radians(float(reference)))
    abs_cos = sin(radians(float(90 - reference)))
    signed_sin = -abs_sin if angle > 180 else abs_sin
    signed_cos = -abs_cos if 90 < angle < 270 else abs_cos
    return {
        "degrees": str(degrees), "exact": False,
        "sin": signed_sin, "cos": signed_cos, "tan": signed_sin / signed_cos,
    }


@tool
def calculate_school_sequence(
    kind: Literal["arithmetic", "geometric"], first: SmallInteger, step: SmallInteger,
    n: Annotated[int, Field(strict=True, ge=1, le=200)],
    first_denominator: PositiveInteger = 1, step_denominator: PositiveInteger = 1,
) -> dict:
    """计算等差或等比数列的第 n 项、前 n 项和。first 是首项，step 是公差或公比，均可用分母参数给出分数。"""
    initial = Fraction(first, first_denominator)
    increment = Fraction(step, step_denominator)
    if kind == "arithmetic":
        term = initial + (n - 1) * increment
        total = n * (initial + term) / 2
    else:
        term = initial * increment**(n - 1)
        total = n * initial if increment == 1 else initial * (1 - increment**n) / (1 - increment)
    return {"n": n, "nth_term": str(term), "partial_sum": str(total)}


@tool
def calculate_draw_probability(
    total: Count, marked: Count, drawn: Count, marked_drawn: Count,
) -> dict:
    """计算不放回等可能抽取中恰好抽到指定数量目标物品的概率。参数依次是总数、目标总数、抽取数、抽中目标数。"""
    if marked > total or drawn > total:
        return {"error": "目标总数和抽取数均不能超过总数。"}
    ordinary_drawn = drawn - marked_drawn
    outcomes = comb(total, drawn)
    favorable = 0
    if marked_drawn <= marked and 0 <= ordinary_drawn <= total - marked:
        favorable = comb(marked, marked_drawn) * comb(total - marked, ordinary_drawn)
    return {"favorable": favorable, "outcomes": outcomes, "probability": str(Fraction(favorable, outcomes))}


@tool
def calculate_binomial_probability(
    trials: Annotated[int, Field(strict=True, ge=0, le=200)], successes: Count,
    numerator: Count, denominator: Annotated[int, Field(strict=True, ge=1, le=1000)],
) -> dict:
    """计算独立重复试验恰好成功指定次数的概率。每次成功概率由分子 numerator 和分母 denominator 给出。"""
    if numerator > denominator:
        return {"error": "单次成功概率应在 0 到 1 之间。"}
    if successes > trials:
        return {"combinations": 0, "probability": "0"}
    probability = Fraction(numerator, denominator)
    choices = comb(trials, successes)
    result = choices * probability**successes * (1 - probability)**(trials - successes)
    return {"combinations": choices, "probability": str(result)}


@tool
def analyze_school_function(a: SmallInteger, b: SmallInteger, c: SmallInteger) -> dict:
    """分析实数域上 f(x)=ax²+bx+c 的导数、值域、单调区间、零点和最值。一次或常函数令 a=0。"""
    report: dict = {
        "domain": _ALL_REAL,
        "y_intercept": c,
        "derivative": {"x_coefficient": 2 * a, "constant": b},
    }
    if a == 0:
        if b == 0:
            return {
                **report, "range": [f"[{c}, {c}]"], "constant": c,
                "zeros": _ALL_REAL if c == 0 else [],
            }
        direction = "increasing" if b > 0 else "decreasing"
        return {**report, "range": _ALL_REAL, "zeros": [str(Fraction(-c, b))], direction: _ALL_REAL}
    delta = b * b - 4 * a * c
    axis = Fraction(-b, 2 * a)
    extreme = Fraction(-delta, 4 * a)
    left, right = [f"(-∞, {axis}]"], [f"[{axis}, +∞)"]
    return {
        **report,
        "zeros": _real_quadratic_roots(a, b, delta),
        "symmetry_axis_x": str(axis),
        "vertex": [str(axis), str(extreme)],
        "minimum" if a > 0 else "maximum": str(extreme),
        "range": [f"[{extreme}, +∞)" if a > 0 else f"(-∞, {extreme}]"],
        "increasing": right if a > 0 else left,
        "decreasing": left if a > 0 else right,
    }


@tool
def summarize_school_data(values: Annotated[list[DataPoint], Field(min_length=1, max_length=200)]) -> dict:
    """计算一组数据的平均数、中位数、极差及总体方差（除以数据个数 n）。"""
    return {
        "count": len(values),
        "mean": mean(values),
        "median": median(values),
        "range": max(values) - min(values),
        "population_variance": pvariance(values),
    }


SCHOOL_MATH_TOOLS = (
    calculate_fractions,
    solve_school_polynomial,
    solve_school_inequality,
    analyze_coordinate_geometry,
    analyze_triangle_sides,
    evaluate_school_trig,
    calculate_school_sequence,
    calculate_draw_probability,
    calculate_binomial_probability,
    summarize_school_data,
    analyze_school_function,
)
