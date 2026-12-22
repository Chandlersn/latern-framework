"""Inspect structural gaps without running any reader, model or domain callback."""

from collections import Counter, deque
from itertools import combinations, product
from math import prod

from ...core import Axis
from ...theory import Field
from ..bindings import RuleLimit, synthesize
from ..contracts import (DimensionHypothesis, DimensionRequest, Finding, Limits, Reflection,
                        Result, Step, name)
from ..routes import routes_for


_EXPLORE = {"missing_field", "distinct_inputs", "no_operator", "depth",
            "single_path", "shared_inputs", "blocked"}
_STOP = {"outside", "conflict", "read_limit", "check_limit", "round_limit",
         "capacity", "search_limit", "route_limit"}


class _RouteLimit(Exception):
    pass


def _proofs(routes, confirm, limit):
    """Field disjointness is necessary, never sufficient, for source confirmation."""
    if not confirm:
        for route in routes:
            yield (route,)
        return
    for i, (left, right) in enumerate(combinations(routes, 2)):
        if i >= limit:
            raise _RouteLimit
        if set(left.observations).isdisjoint(right.observations):
            yield left, right


def _diagnose(plan, goal, audit, limit):
    paths = audit.paths if audit else ()
    blocked = tuple(dict.fromkeys(k for p in paths for k in p.blocked))
    missing = tuple(dict.fromkeys(k for p in paths if p.status == "unavailable" for k in p.missing))
    gaps = tuple(g for g in plan.gaps if g.goal == goal)
    denied = set(blocked)
    routes = [r for r in plan.routes if r.goal == goal and denied.isdisjoint(r.rules)]
    shared = tuple(k for k in routes[0].observations
                   if all(k in r.observations for r in routes[1:])) if routes else ()

    if gaps:
        reason = gaps[0].reason
    elif audit and audit.status == "awaiting_confirmation":
        reason = audit.status
    elif not routes:
        reason = "blocked" if blocked else "no_operator"
    elif audit and audit.status == "unsupported":
        reason = "needs_evidence" if missing else "not_proposed"
    elif not next(_proofs(routes, True, limit), None):
        # An ordinary answer can be valid but still depend on one observation.
        reason = "single_path" if len(routes) == 1 else "shared_inputs"
    elif not audit:
        reason = "covered"
    elif missing and not audit.disjoint:
        reason = "needs_evidence"
    elif goal in plan.task.confirm and not audit.disjoint:
        reason = "needs_sources"
    elif audit.status == "shared_sources":
        reason = "shared_sources"
    else:
        reason = "resolved"
    return Finding(goal, reason, gaps, missing, shared, blocked)


def _requests(domain, targets):
    """Find leaf roles required by the registered grammar, respecting scope and depth."""
    producers = {}
    for op in domain.operators + domain.reserve:
        producers.setdefault(op.output, []).append(op)
    required = Counter()
    queue = deque((field, domain.depth) for field in targets.values())
    visited = set()
    while queue:
        field, remaining = queue.popleft()
        if not remaining or field in visited:
            continue
        visited.add(field)
        for op in producers.get((field.role, field.unit), ()):
            for (role, unit), count in Counter(op.inputs).items():
                child = Field(unit, role, field.scope)
                if (role, unit) in producers:
                    queue.append((child, remaining-1))
                elif child not in domain.targets.values():
                    required[child] = max(required[child], count)

    # Do not manufacture a second source by renaming an existing observation.
    existing = Counter(domain.fields.values())
    requests = {}
    index = 0
    for field, count in required.items():
        for ordinal in range(existing[field]+1, count+1):
            index += 1
            while f"ask_{index}" in domain.fields or f"ask_{index}" in domain.targets:
                index += 1
            key = f"ask_{index}"
            suffix = f"（第 {ordinal} 项）" if count > 1 else ""
            question = f"在 {field.scope} 中，{field.role}{suffix} 的观测值是多少（单位为 {field.unit}）？"
            requests[key] = DimensionRequest(key, field, question, ordinal)
    return requests


def _required_slots(steps, fields, ordinal):
    """Only a step that actually needs the nth slot justifies requesting it."""
    justified = set()
    for rule in steps:
        counts = Counter(fields[k] for k in rule.inputs if k in fields)
        for k in rule.inputs:
            if k in ordinal and counts[fields[k]] >= ordinal[k]:
                justified.add(k)
    return justified


def _candidates(app, task, findings, limit, alternatives=False):
    domain = app.domain
    reasons = {f.goal: f.reason for f in findings}
    targets = {goal: domain.targets[goal] for goal in task.goals
               if goal in domain.targets and (alternatives or reasons.get(goal) in _EXPLORE)}
    if not targets:
        return ()
    requests = _requests(domain, targets)
    if not requests and not domain.reserve:
        return ()
    fields = {**domain.fields, **{k: req.field for k, req in requests.items()}}
    # A slot created for a multi-input operator cannot be borrowed by a
    # unary operator to turn one reading into two apparent witnesses.
    ordinal = {k: req.ordinal for k, req in requests.items()}
    axes = {**app.axes, **{k: Axis(k, req.question) for k, req in requests.items()}}
    operators = domain.operators + domain.reserve
    compiled, _ = synthesize(fields, operators, targets, depth=domain.depth,
                             max_rules=domain.max_rules)
    rules = {r.key: r for r in compiled}
    routes, complete = routes_for(targets, axes, compiled, limit)
    if not complete:
        raise _RouteLimit

    # A failed expression stays excluded even if it also has another output name.
    rejected = {app.rules[k].expression for f in findings for k in f.blocked}
    options = []
    for goal in targets:
        usable = [r for r in routes if r.goal == goal
                  and all(rules[k].expression not in rejected for k in r.rules)]
        seen = set()
        # A replacement may share an existing input. An explicit confirmation
        # still needs two paths, and the runtime checks actual source identities.
        require_pair = goal in task.confirm or (
            not alternatives and reasons[goal] in {"single_path", "shared_inputs"})
        for proof in _proofs(usable, require_pair, limit):
            inputs = {k for r in proof for k in r.observations}
            added = tuple(v for k, v in requests.items() if k in inputs)
            keys = dict.fromkeys(k for r in proof for k in r.rules)
            used = [rules[k] for k in keys]
            if added and not _required_slots(used, fields, ordinal).issuperset(q.key for q in added):
                continue
            operators_used = {r.operator for r in used}
            activate = tuple(op.key for op in domain.reserve if op.key in operators_used)
            # The same additions enable all equivalent permutations on recompilation.
            if not (added or activate) or (added, activate) in seen:
                continue
            seen.add((added, activate))
            steps = tuple(Step.from_rule(r) for r in used)
            options.append(DimensionHypothesis(goal, added, activate, proof, steps))
    return tuple(options)


def _recommend(hypotheses, limit):
    """Choose one extension per reachable goal, sharing new dimensions across goals."""
    groups = {}
    for i, hypothesis in enumerate(hypotheses):
        groups.setdefault(hypothesis.goal, []).append(i)

    def score(indices):
        batch = [hypotheses[i] for i in indices]
        inputs = {q.key for h in batch for q in h.requests}
        activate = {k for h in batch for k in h.activate}
        steps = {s.rule for h in batch for s in h.steps}
        return len(inputs), len(activate), len(steps), indices

    if prod(map(len, groups.values())) <= limit:
        return min(product(*groups.values()), key=score), True
    chosen = ()
    for group in groups.values():
        chosen = min((chosen+(i,) for i in group), key=score)
    return chosen, False


def reflect(app, task, result, limits, *, alternatives=False):
    if not isinstance(limits, Limits) or type(alternatives) is not bool:
        raise TypeError("需要 Limits 和布尔型 alternatives")
    if result is not None and (not isinstance(result, Result)
                               or result.version != app.version or result.task != task):
        raise ValueError("只接受相同框架版本、任务、对象和材料版本的运行结果")

    def halted(reason):
        findings = tuple(Finding(goal, reason) for goal in task.goals)
        return Reflection(app.version, task, findings, complete=False, optimal=False,
                          route_limit=limits.route_limit, alternatives=alternatives)

    if result is not None and result.status in _STOP:
        return halted(result.status)
    plan = app.plan(task, limits=limits)
    if not plan.complete:
        return halted("route_limit")
    audits = {a.goal: a for a in result.audit} if result is not None else {}
    try:
        findings = tuple(_diagnose(plan, goal, audits.get(goal), limits.route_limit)
                         for goal in task.goals)
        options = _candidates(app, task, findings, limits.route_limit, alternatives) if app.domain else ()
    except RuleLimit:
        return halted("rule_limit")
    except _RouteLimit:
        return halted("route_limit")
    chosen, optimal = _recommend(options, limits.search_limit)
    return Reflection(app.version, task, findings, options, chosen,
                      optimal=optimal, route_limit=limits.route_limit, alternatives=alternatives)


def expand(app, report, version, selected, axes):
    """Use only registered operators. No proof, model text or value becomes executable."""
    domain = app.domain
    if (not domain or not isinstance(report, Reflection) or not report.complete
            or report.version != app.version or name(version) == app.version):
        raise ValueError("需要本领域的完整审视结果及不同的新版本号")
    indices = report.recommended if selected is None else tuple(selected)
    if (not indices or any(type(i) is not int or not 0 <= i < len(report.hypotheses) for i in indices)
            or len(set(indices)) != len(indices)):
        raise ValueError("需要选择有效且不重复的猜想编号")
    chosen = [report.hypotheses[i] for i in indices]
    # Recompile from this domain. Reports carry descriptions only, never callback
    # authority or permission to supply a new role outside the grammar.
    allowed = _candidates(app, report.task, report.findings, report.route_limit, report.alternatives)
    if any(h not in allowed for h in chosen):
        raise ValueError("所选猜想与当前登记的字段、原理或推导路径不符")
    activate = {k for h in chosen for k in h.activate}
    requests = {q.key: q for h in chosen for q in h.requests}
    overrides = {} if axes is None else dict(axes)
    if not requests.keys() >= overrides.keys() or not all(isinstance(a, Axis) for a in overrides.values()):
        raise ValueError("原始问题只能绑定到已选猜想所需的观察项")
    fields, observations = dict(domain.fields), list(app.axes.values())
    for key, req in requests.items():
        axis = overrides.get(key, Axis(key, req.question))
        if axis.key in fields or axis.key in domain.targets:
            raise ValueError("新增观察不能覆盖现有维度")
        fields[axis.key] = req.field
        observations.append(axis)
    if not activate.issubset(op.key for op in domain.reserve):
        raise ValueError("不能启用未登记的运算")
    enabled = tuple(op for op in domain.reserve if op.key in activate)
    remaining = tuple(op for op in domain.reserve if op.key not in activate)
    return type(app).from_types(observations, fields, domain.operators+enabled, domain.targets,
                                reserve=remaining, version=version, depth=domain.depth,
                                max_rules=domain.max_rules)
