"""Compile typed operations into grounded rules, independently of any observations."""

from collections import Counter
from dataclasses import dataclass, replace
from datetime import date
from functools import lru_cache
from typing import Callable, Mapping

from ..discovery import Projection
from ..theory import Field, Moment, Principle, hypotheses
from .contracts import Gap, Rule, Value, frozen, name


class RuleLimit(ValueError):
    """A bounded composition cannot certify a complete set of expressions."""


@dataclass(frozen=True)
class Operator:
    """A pure operator promises input-only, deterministic, side-effect-free callbacks."""
    key: str
    inputs: tuple[tuple[str, str], ...]
    output: tuple[str, str]
    question: str
    principle: Principle
    derive: Callable[[tuple[Value, ...]], Value | None]
    verify: Callable[[tuple[Value, ...], Value], bool | None]
    applies: Callable[[tuple[Value, ...]], bool] = lambda _: True
    pure: bool = False

    def __post_init__(self):
        name(self.key)
        name(self.question)
        if not self.inputs or not isinstance(self.principle, Principle):
            raise ValueError("运算需要输入及原理")
        for item in (*self.inputs, self.output):
            if not isinstance(item, tuple) or len(item) != 2:
                raise ValueError("需要明确的角色和单位")
            name(item[0])
            name(item[1])
        if not all(callable(f) for f in (self.derive, self.verify, self.applies)):
            raise ValueError("运算需要可执行的推导和核查方法")
        if type(self.pure) is not bool:
            raise TypeError("pure 必须为布尔值")

    def bind(self, keys, *, scope=None):
        label = f"{self.key}({','.join(keys)})"
        role, unit = self.output

        def arguments(values):
            return tuple(values[k] for k in keys)

        return Rule(label, keys, label, self.question, self.principle,
                    lambda v: self.derive(arguments(v)),
                    lambda v, y: self.verify(arguments(v), y),
                    lambda v: self.applies(arguments(v)), expression=label, operator=self.key,
                    field=Field(unit, role, scope) if scope is not None else None)


def _validate(fields, operators, depth, max_rules):
    if type(depth) is not int or depth < 0 or type(max_rules) is not int or max_rules < 0:
        raise ValueError("组合深度和规则上限必须为非负整数")
    if not all(isinstance(f, Field) for f in fields.values()):
        raise ValueError("字段必须说明角色、单位和所属对象")
    if not all(isinstance(op, Operator) for op in operators):
        raise ValueError("未登记的运算")
    if len({op.key for op in operators}) != len(operators):
        raise ValueError("运算名称重复")
    principles = {}
    for op in operators:
        p = op.principle
        if principles.setdefault(p.key, p) != p:
            raise ValueError("同名原理必须有相同的依据和条件")
    for k in (*fields, *(op.key for op in operators)):
        if any(c in name(k) for c in "(),"):
            raise ValueError("原始字段与运算名不能包含组合表达式分隔符")


@dataclass(frozen=True)
class Domain:
    """Retain even the signatures which could not yet be bound to observations."""
    fields: Mapping[str, Field]
    operators: tuple[Operator, ...]
    targets: Mapping[str, Field]
    reserve: tuple[Operator, ...]
    depth: int
    max_rules: int

    def __post_init__(self):
        object.__setattr__(self, "fields", frozen(self.fields))
        object.__setattr__(self, "targets", frozen(self.targets))
        object.__setattr__(self, "operators", tuple(self.operators))
        object.__setattr__(self, "reserve", tuple(self.reserve))
        _validate({**self.fields, **self.targets}, self.operators + self.reserve,
                  self.depth, self.max_rules)


def _bindings(slots):
    """Within one scope, identical types share a pool and other pools are disjoint."""
    pools = tuple(tuple(s) for s in slots)
    if any(len(pool) < needed for pool, needed in Counter(pools).items()):
        return
    chosen = {}

    def visit(i):
        if i == len(pools):
            yield tuple(chosen)
            return
        for key in pools[i]:
            if key not in chosen:
                chosen[key] = None
                yield from visit(i+1)
                del chosen[key]

    yield from visit(0)


def compose(fields, operators, *, depth=2, max_rules=256):
    """Create new dimensions by composition. Values and labels are never inspected."""
    available, operators = dict(fields), tuple(operators)
    _validate(available, operators, depth, max_rules)
    rules = []
    fresh = set(available)
    for _ in range(depth):
        by_scope, extra = {}, {}
        for key, item in available.items():
            by_type = by_scope.setdefault(item.scope, {})
            by_type.setdefault((item.role, item.unit), []).append(key)
        for op in operators:
            for scope, by_type in by_scope.items():
                for keys in _bindings(by_type.get(slot, ()) for slot in op.inputs):
                    if not fresh.intersection(keys):
                        continue
                    if len(rules) >= max_rules:
                        raise RuleLimit("组合数量超过上限，请缩小领域或降低组合深度")
                    rule = op.bind(keys, scope=scope)
                    extra[rule.output] = rule.field
                    rules.append(rule)
        if not extra:
            break
        available.update(extra)
        fresh = set(extra)
    return tuple(rules)


def synthesize(fields, operators, targets, *, depth=3, max_rules=256):
    """Work backwards from requested output types, then bind grounded expressions.

    Raw keys are valid operands, never implicit answers to a new named goal.
    Only expressions on complete derivations survive in the returned graph.
    """
    fields, operators, targets = dict(fields), tuple(operators), dict(targets)
    if not targets or fields.keys() & targets.keys():
        raise ValueError("目标名须与原始维度名分开")
    _validate({**fields, **targets}, operators, depth, max_rules)
    if any("=" in goal for goal in targets):
        raise ValueError("目标名不能包含规则分隔符 =")
    raw, producers, expressions = {}, {}, {}
    for k, field in fields.items():
        raw.setdefault(field, []).append(k)
    for op in operators:
        producers.setdefault(op.output, []).append(op)

    @lru_cache(None)
    def build(field, remaining):
        options = list(raw.get(field, ()))
        methods = producers.get((field.role, field.unit), ())
        issues = []
        if not methods or not remaining:
            reason = "depth" if methods else "missing_field"
            return tuple(options), ((field, reason),)
        for op in methods:
            slots = []
            for role, unit in op.inputs:
                choices, blocked = build(Field(unit, role, field.scope), remaining-1)
                slots.append(choices)
                if not choices:
                    issues.extend(blocked)
            if not all(slots):
                continue
            bound = False
            for keys in _bindings(slots):
                bound = True
                rule = op.bind(keys, scope=field.scope)
                expressions.setdefault(rule.key, rule)
                if len(expressions) > max_rules:
                    raise RuleLimit("目标推导超过规则上限，请降低深度或缩小运算范围")
                options.append(rule.key)
            if not bound:
                issues.append((field, "distinct_inputs"))
        return tuple(options), tuple(dict.fromkeys(issues))

    rules, gaps = {}, []

    def include(keys):
        for key in keys:
            if key in expressions and key not in rules:
                include(expressions[key].inputs)
                rules[key] = expressions[key]

    for goal, field in targets.items():
        choices, issues = build(field, depth)
        producers_for_goal = [expressions[k] for k in choices if k in expressions]
        if not producers_for_goal:
            if (field.role, field.unit) not in producers:
                issues = ((field, "no_operator"),)
            gaps.extend(Gap(goal, f, reason) for f, reason in issues)
        for rule in producers_for_goal:
            include(rule.inputs)
            key = f"{goal}={rule.key}"
            rules[key] = replace(rule, key=key, output=goal)
            if len(rules) > max_rules:
                raise RuleLimit("展开后的规则超过上限")
    return tuple(rules.values()), tuple(gaps)


def _bind_hypothesis(h, verify):
    # Moment intermediates are explicit premises, never hidden field reads.
    if h.op == "cut" and isinstance(h.left, Moment):
        inputs = (h.left.load, h.left.arm)
        output = str(h.left)
        expression = Projection("cut", h.left, threshold=0)
    else:
        inputs = (str(h.left), str(h.right))
        output = f"{h.op}({','.join(inputs)})"
        threshold = 0 if h.op in ("ratio", "work", "circularity", "difference") else None
        expression = Projection(h.op, *inputs, threshold=threshold)

    def derive(values):
        if h.op == "before":
            try:
                values = {k: date.fromisoformat(v) for k, v in values.items()}
            except (TypeError, ValueError):
                return None
        return expression.measure(values)

    return Rule(output, inputs, output, f"按已登记的条件，{output} 的结果是什么？",
                h.principle, derive, lambda values, result: verify(h, values, result))


def schema_rules(schema, verify):
    """Reuse the existing Schema grammar without fitting or requiring labelled rows."""
    if not callable(verify):
        raise ValueError("需要提供领域核查函数")
    return tuple(_bind_hypothesis(h, verify) for h in hypotheses(schema)
                 if h.right or isinstance(h.left, Moment))
