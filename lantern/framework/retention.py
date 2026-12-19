"""Select values to keep, then replay checked derivations without the archive."""

from dataclasses import dataclass
from itertools import combinations

from .contracts import Rule, Selection, frozen, scalar


@dataclass(frozen=True, kw_only=True)
class _Chain(Rule):
    """Bound only inside a task-local reduction. All original checks remain mandatory."""
    stages: tuple[Rule, ...]

    def __post_init__(self):
        super().__post_init__()
        if len(self.stages) < 2 or self.stages[-1].key != self.key:
            raise ValueError("折叠需要完整的原始推导步骤")


def stages(rule):
    return rule.stages if isinstance(rule, _Chain) else (rule,)


def checked_steps(rule, values):
    """Fold private intermediate values locally without exposing them to later joins."""
    if not isinstance(rule, _Chain):
        status, value = _check_one(rule, values)
        yield rule, status, value
        return
    local = {k: values[k] for k in rule.inputs}
    for step in rule.stages:
        status, value = _check_one(step, local)
        yield step, status, value
        if status != "accepted":
            return
        local[step.output] = value


def check(rule, values):
    if not isinstance(rule, _Chain):
        return _check_one(rule, values)
    for _, status, value in checked_steps(rule, values):
        if status != "accepted":
            return status, None
    return status, value


def _check_one(rule, values):
    """The model cannot supply the result of a verification."""
    inputs = frozen({k: values[k] for k in rule.inputs})
    valid = rule.applies(inputs)
    if type(valid) is not bool:
        raise ValueError("适用条件必须明确返回布尔值")
    if not valid:
        return "inapplicable", None
    candidate = rule.derive(inputs)
    if candidate is None:
        return "insufficient", None
    scalar(candidate)
    decision = rule.verify(inputs, candidate)
    if decision is None:
        return "unverified", candidate
    if type(decision) is not bool:
        raise ValueError("核查必须返回布尔值或 None")
    return ("accepted" if decision else "rejected"), candidate


def restore(values, recipes, rules):
    """Recipes contain rule IDs, never copies of results or hidden input values."""
    current = dict(values)
    for key in recipes:
        rule = rules.get(key)
        if rule is None or rule.output in current or not current.keys() >= set(rule.inputs):
            raise ValueError("摘要中的推导步骤缺失、重复或顺序有误")
        status, value = check(rule, current)
        if status != "accepted":
            raise ValueError(f"摘要无法通过重新核查 {key}")
        current[rule.output] = value
    return current


def _reachable(keys, rules, targets):
    """Forward closure, followed by a backwards slice for the useful recipes."""
    found, path = set(keys), []
    while True:
        before = len(found)
        for rule in rules:
            if rule.output not in found and found.issuperset(rule.inputs):
                found.add(rule.output)
                path.append(rule)
        if len(found) == before:
            break
    needed, recipes = set(targets), []
    for rule in reversed(path):
        if rule.output in needed:
            needed.update(rule.inputs)
            recipes.append(rule.key)
    return found, tuple(reversed(recipes))


def select(values, rules, weights, protected, limits):
    """Maximize reconstructible target weight, then minimize retained dimensions.

    Only previously verified edges are eligible. No subset larger than the
    target set is necessary because all targets can be retained directly.
    """
    targets = tuple(weights)
    maximum = sum(weights.values())
    cap = len(targets) if limits.capacity is None else min(len(targets), limits.capacity)
    required = set(protected)
    candidates = tuple(dict.fromkeys((*targets, *values)))
    ranked = sorted(targets, key=lambda k: (k not in required, -weights[k]))
    levels = {}
    count = 0

    def consider(keys):
        nonlocal count
        count += 1
        found, path = _reachable(keys, rules, targets)
        missing = tuple(k for k in targets if k not in found)
        score = maximum - sum(weights[k] for k in missing)
        rank = (len(required & found), score, -len(path))
        prior = levels.get(len(keys))
        if prior is None or rank > prior[0]:
            levels[len(keys)] = rank, keys, path, missing
        return score == maximum

    # Always have a real, replayable option even if the search is cut short.
    fallback = tuple(ranked[:cap])
    consider(fallback)
    exact = True
    for size in range(cap+1):
        done = False
        for keys in combinations(candidates, size):
            if size == cap and set(keys) == set(fallback):
                continue
            if count >= limits.search_limit:
                exact = False
                break
            if consider(keys):
                done = True
                break
        if done or not exact:
            break
    mandatory, peak, _ = max(row[0] for row in levels.values())
    size = min(k for k, (rank, *_) in levels.items()
               if rank[0] == mandatory and rank[1] >= peak-limits.loss)
    rank, keys, recipes, missing = levels[size]
    return Selection(keys, recipes, missing, rank[1], count, exact)
