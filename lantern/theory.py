"""Bind documented observations to applicable principles before looking at labels."""

from collections.abc import Mapping
from dataclasses import dataclass, field as default_field
from types import MappingProxyType


def _required(*values):
    if any(not isinstance(v, str) or not v.strip() for v in values):
        raise ValueError("需要非空的理论、适用条件、可检验预期与可追溯的依据")


@dataclass(frozen=True)
class Field:
    unit: str
    role: str
    scope: str  # same part, same event, or same body, interval and coordinate frame

    def __post_init__(self):
        _required(self.unit, self.role, self.scope)


@dataclass(frozen=True)
class Principle:
    key: str
    discipline: str
    premise: str
    condition: str
    prediction: str
    refutation: str
    source: str

    def __post_init__(self):
        _required(self.key, self.discipline, self.premise, self.condition,
                  self.prediction, self.refutation, self.source)


@dataclass(frozen=True)
class Schema(Mapping):
    """The field descriptions are reviewed inputs, not inferred from column names."""
    goal: str
    evidence: str
    fields: Mapping[str, Field]
    links: Mapping[str, str] = default_field(default_factory=dict)

    def __post_init__(self):
        _required(self.goal, self.evidence)
        for name, field in self.fields.items():
            _required(name)
            if not isinstance(field, Field):
                raise ValueError("字段应说明单位、角色和适用对象")
        known = {"observed", "moment", "order", *(r.principle.key for r in _RULES)}
        for key, reason in self.links.items():
            if key not in known:
                raise ValueError(f"尚未登记的理论 {key}")
            _required(reason)
        object.__setattr__(self, "fields", MappingProxyType(dict(self.fields)))
        object.__setattr__(self, "links", MappingProxyType(dict(self.links)))

    def __getitem__(self, name):
        return self.fields[name].unit

    def __iter__(self):
        return iter(self.fields)

    def __len__(self):
        return len(self.fields)

    def without(self, *names):
        return Schema(self.goal, self.evidence,
                      {k: v for k, v in self.fields.items() if k not in names}, self.links)


@dataclass(frozen=True)
class Moment:
    """A reusable relative torque magnitude for a perpendicular load."""
    load: str
    arm: str

    def __str__(self):
        return f"（{self.load} × {self.arm}）"


@dataclass(frozen=True)
class Hypothesis:
    op: str
    left: str | Moment
    right: str | Moment
    scope: str
    goal: str
    evidence: str
    rationale: str
    principle: Principle

    @property
    def key(self):
        return self.op, self.left, self.right

    @property
    def depth(self):
        return int(bool(self.right)) + int(isinstance(self.left, Moment))


MORPHOMETRY = "https://doi.org/10.1007/s00427-016-0539-2"
MECHANICS = "https://openstax.org/books/university-physics-volume-1/pages/7-1-work"
SHAPE = Principle(
    "shape", "相似几何与形态测量",
    "同一结构纵向和横向测量同时放大 k 倍，二者之比不变。",
    "同一部位，取向明确，长度单位一致且为正。异速生长时仍可能依赖个体大小。",
    "同时等比放大不改变形状指标。若类别的相对形状不同，比值可能分开原先混淆的样本。",
    "等比缩放改变比值时检查测量。独立样本误判未减少时不支持该任务的增益猜想。",
    MORPHOMETRY)
CIRCULARITY = Principle(
    "outline", "平面几何与图像测量",
    "同一平面轮廓放大 k 倍，面积变为 k² 倍，周长变为 k 倍。用圆归一化得到 4πA/P²。",
    "同一闭合轮廓，正面积和正周长，面积单位是长度单位的平方。",
    "圆的指标为 1，等比缩放不改变指标。若类别的轮廓紧致程度不同，可能减少误判。",
    "超过几何上界时复查口径。若独立样本误判未减少，不支持其分类增益。",
    "https://imagej.net/ij/docs/menus/analyze.html")
DEADLINE = Principle(
    "deadline", "时间顺序与约定的闭区间",
    "对照同一事件的发生日与含当天的上界。含当天来自情境约定。",
    "同一事项、同一日历，明示截止日当天有效。这里只检验上界。",
    "在其他条件相同时，跨过截止日会改变是否满足期限的判断。",
    "若同一约定允许越期或排除当天，应撤回或修订上界假设。",
    "https://www.w3.org/TR/owl-time/")
WORK = Principle(
    "work", "经典力学",
    "一维恒力做功是有向力分量与作用点有向位移的乘积，单位为焦耳。",
    "同一物体、同一过程和坐标轴，恒力以 N 计，位移以 m 计。",
    "只翻转一个非零分量时功变号，同时翻转两者时功不变。",
    "若有向量不共轴或力随程变化，不能使用这个简式。符合前提仍与独立测量冲突时需复核。",
    MECHANICS)
ORIENTATION = Principle(
    "orientation", "经典力学与坐标变换",
    "反选同一坐标轴的正方向，所有有向分量同时变号。标量的取值应当不变。",
    "同一物体、过程与一维坐标轴上的两个非零分量，目标与坐标正向的选取无关。",
    "检验把同时变号的方向组合归为一类后，能否在只有一次提问时减少误判。",
    "若重选正向改变目标，撤回对称性前提。若分类未改善，方向分组对该任务的增益未获支持。",
    "https://openstax.org/books/university-physics-volume-1/pages/2-4-products-of-vectors")
MOMENT = Principle(
    "moment", "经典力学与力矩",
    "在同一侧，垂直载荷大小乘以力臂得到力矩大小。用相同的单位刻度，可比较相对力矩。",
    "同一根水平杠杆、同侧载荷和力臂。两侧分别采用相同的正整数重量格、距离格。",
    "同侧重量加倍、力臂减半时力矩大小相同。检验单侧力矩能否帮助预测倾向。",
    "若刻度比例不同、存在额外力矩或力臂取错，应重新建模。",
    "https://openstax.org/books/university-physics-volume-1/pages/10-6-torque")
ORDER = Principle(
    "order", "比较测量与转动平衡",
    "同种同尺度的量可以比较大小。静止的理想杠杆绕支点的合力矩为零。",
    "同一过程、左右相反两侧、相同测量角色和刻度。仅在两侧力矩方向相反且无其他力矩时检验平衡条件。",
    "左右互换应反转大小顺序，相等关系不变。比较原始量或力矩的哪种顺序更能分开结果。",
    "若反转左右后结果不符合预期，或留出集混淆未减少，需检查适用条件和预测价值。",
    "https://openstax.org/books/university-physics-volume-1/pages/12-1-conditions-for-static-equilibrium")


def direction_class(signs):
    """Canonicalize an entire sign vector under a shared coordinate reversal."""
    signs = tuple(signs)
    if not signs or any(s not in (-1, 1) for s in signs):
        raise ValueError("需要非零方向，符号取 +1 或 −1")
    return max(signs, tuple(-s for s in signs))


@dataclass(frozen=True)
class Binding:
    principle: Principle
    op: str
    left_role: str
    right_role: str
    units: tuple[tuple[str, str], ...]


_LENGTHS = tuple((u, u) for u in ("length", "mm", "cm", "m"))
_RULES = (
    Binding(SHAPE, "ratio", "longitudinal", "transverse", _LENGTHS),
    Binding(CIRCULARITY, "circularity", "outline_area", "outline_perimeter",
            (("area", "length"), ("mm²", "mm"), ("cm²", "cm"), ("m²", "m"))),
    Binding(DEADLINE, "before", "event", "inclusive_end", (("date", "date"),)),
    Binding(WORK, "work", "constant_force_x", "displacement_x", (("N", "m"),)),
    Binding(ORIENTATION, "orientation", "constant_force_x", "displacement_x", (("N", "m"),)),
)

_LEVER = {side + "_" + kind: {unit}
          for side in ("left", "right")
          for kind, unit in (("load", "weight_step"), ("arm", "length_step"))}

# Direct measurements eligible for threshold fitting. Unsupported roles, IDs,
# outputs and contextual metadata do not get a default test.
_DIRECT = {
    **_LEVER,
    "longitudinal": {"mm", "cm", "m", "length"},
    "transverse": {"mm", "cm", "m", "length"},
    "outline_area": {"area", "mm²", "cm²", "m²"},
    "outline_perimeter": {"length", "mm", "cm", "m"},
    "size": {"length", "mm", "cm", "m", "g", "kg"},
    "shape_index": {"coefficient"},
    "constant_force_x": {"N"},
    "displacement_x": {"m"},
    "observed_number": None,
    "observed_category": {"category"},
}


def _direct(schema, name, field):
    physics = field.role in {"constant_force_x", "displacement_x"}
    documented = field.role.startswith("observed_") or field.role in _LEVER
    return Principle(
        "observed", "直接观测对照" if documented else ("经典力学" if physics else "形态测量"),
        f"材料将{field.scope}的{name}记作可事先观测的量。可独立检验它的区分能力。",
        f"仅使用决策前取得的{name}，测量口径为 {field.unit}。",
        f"检验只按{name}划分时能否减少{schema.goal}的误判。",
        "若换一批材料后误判未减少，数据不支持这项增益。",
        schema.evidence if documented else (MECHANICS if physics else MORPHOMETRY))


def _lever_forms(schema, max_depth):
    # Construct magnitudes independently on each side. A magnitude remains
    # available to subsequent relations even if its own threshold was useless.
    slots = {}
    for name, f in schema.fields.items():
        if f.role in _LEVER and f.unit in _LEVER[f.role]:
            slots.setdefault(f.scope, {}).setdefault(f.role, []).append(name)
    for scope, parts in slots.items():
        def bind(op, left, right, principle):
            return Hypothesis(op, left, right, scope, schema.goal, schema.evidence,
                              schema.links[principle.key], principle)

        kinds = ["load", "arm"]
        if "moment" in schema.links:
            for side in ("left", "right"):
                moments = [Moment(load, arm) for load in parts.get(side + "_load", ())
                           for arm in parts.get(side + "_arm", ())]
                parts[side + "_moment"] = moments
                for m in moments:
                    yield bind("cut", m, "", MOMENT)
            if max_depth is None or max_depth >= 2:
                kinds.append("moment")
        if "order" in schema.links:
            for kind in kinds:
                for left in parts.get("left_" + kind, ()):
                    for right in parts.get("right_" + kind, ()):
                        yield bind("order", left, right, ORDER)


def hypotheses(schema, *, relations=True, max_depth=None):
    """Generate semantically bound forms, without rows, labels or fitted thresholds."""
    if not isinstance(schema, Schema):
        raise ValueError("自动发现需要 Schema，先给出任务、事实来源和各字段的语义角色")
    if max_depth is not None and (type(max_depth) is not int or max_depth < 0):
        raise ValueError("关系层数上限应为非负整数")
    out = []
    for name, field in schema.fields.items():
        if "observed" not in schema.links or field.role not in _DIRECT:
            continue
        units = _DIRECT[field.role]
        if units is not None and field.unit not in units:
            continue
        op = "is" if field.role == "observed_category" else "cut"
        out.append(Hypothesis(op, name, "", field.scope, schema.goal, schema.evidence,
                              schema.links["observed"], _direct(schema, name, field)))
    if relations and (max_depth is None or max_depth >= 1):
        for rule in _RULES:
            if rule.principle.key not in schema.links:
                continue
            for a, x in schema.fields.items():
                if x.role != rule.left_role:
                    continue
                for b, y in schema.fields.items():
                    if (y.role == rule.right_role and x.scope == y.scope
                            and (x.unit, y.unit) in rule.units):
                        out.append(Hypothesis(rule.op, a, b, x.scope, schema.goal, schema.evidence,
                                              schema.links[rule.principle.key], rule.principle))
        out.extend(_lever_forms(schema, max_depth))
    return tuple(out)
