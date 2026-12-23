"""One execution path for observations, grounded inference and re-projection."""

from dataclasses import replace

from ..core import Axis
from .bindings import Domain, synthesize
from .contracts import (Cycle, Limits, Memory, Observation, Plan, Proposal, Result, Review,
                        Rule, Step, Task, frozen, name, names, same, scalar_key)
from .retention import checked_steps, restore, select, stages
from .reasoning.reflection import expand, reflect
from .routes import audit_routes, choose_paths, outstanding, routes_for


def _index(items, expected):
    table = {}
    for item in items:
        if not isinstance(item, expected) or name(item.key) in table:
            raise ValueError("定义类型不匹配或名称重复")
        table[item.key] = item
    return frozen(table)


def _dependencies(goals, known, rules):
    wanted = set(goals).difference(known)
    while True:
        size = len(wanted)
        for rule in rules:
            if rule.output in wanted:
                wanted.update(k for k in rule.inputs if k not in known)
        if len(wanted) == size:
            return wanted


def _propose(task, ready, values, proposer):
    if not ready:
        return ()
    options = {r.key: r for r in ready}
    if proposer is None:
        return tuple(Proposal(r.key, r.question, r.principle.prediction, r.principle.refutation)
                     for r in ready)
    visible = frozen({k: values[k] for r in ready for k in r.inputs})
    proposals = tuple(proposer(task, ready, visible))
    seen = set()
    for p in proposals:
        if not isinstance(p, Proposal) or p.rule not in options or p.rule in seen:
            raise ValueError("候选必须指向当前可用且不重复的规则")
        seen.add(p.rule)
    return proposals


class Lantern:
    """Immutable domain bindings. Per-task state lives only in run()."""

    def __init__(self, axes, rules=(), *, version, preferred_axes=(), reorder=None, stop_guard=None):
        self.version = name(version)
        self.axes = _index(axes, Axis)
        self.preferred_axes = frozenset(names(preferred_axes))
        if not self.preferred_axes.issubset(self.axes):
            raise ValueError("preferred axes must be eligible observations")
        if reorder is not None and not callable(reorder):
            raise TypeError("reorder must be a scheduling callback")
        self.reorder = reorder
        self.stop_guard = stop_guard
        self.rules = _index(rules, Rule)
        if not self.axes:
            raise ValueError("需要至少一个可观察维度")
        for a in self.axes.values():
            name(a.question)
            if type(a.cost) is not int or a.cost < 1:
                raise ValueError("读取成本应为正整数")
        available = set(self.axes)
        principles = {}
        expressions = {}
        for rule in self.rules.values():
            p = rule.principle
            if principles.setdefault(p.key, p) != p:
                raise ValueError("同名原理必须有相同的依据和条件")
            if rule.expression is not None:
                expressions.setdefault(rule.expression, set()).add(rule.output)
        aliases = {}
        for group in expressions.values():
            if len(group) > 1:
                for output in group:
                    aliases.setdefault(output, set()).update(group - {output})
        self._aliases = frozen({k: frozenset(v) for k, v in aliases.items()})
        # Cycles with an observation entering them are legal. A closed loop
        # with no external evidence cannot establish any of its own premises.
        while True:
            before = len(available)
            for rule in self.rules.values():
                if available.issuperset(rule.inputs):
                    available.add(rule.output)
            if before == len(available):
                break
        for rule in self.rules.values():
            if not available.issuperset(rule.inputs):
                raise ValueError(f"缺少输入定义或存在无观察起点的循环 {rule.key}")
        self.dimensions = frozenset(available)
        self.gaps = ()
        self.domain = None

    @classmethod
    def from_types(cls, axes, fields, operators, targets, *, version, depth=3, max_rules=256,
                   reserve=()):
        """Request named results by semantic role, unit and scope instead of expression."""
        axes = tuple(axes)
        if {a.key for a in axes} != set(fields):
            raise ValueError("每项原始观察都必须有且只有一份字段说明")
        domain = Domain(fields, operators, targets, reserve, depth, max_rules)
        rules, gaps = synthesize(domain.fields, domain.operators, domain.targets,
                                 depth=depth, max_rules=max_rules)
        app = cls(axes, rules, version=version)
        app.domain = domain
        app.dimensions = app.dimensions.union(targets)
        app.gaps = gaps
        return app

    def plan(self, task, *, limits=Limits()):
        """Inspect possible dependency layers without material, model calls or evaluation."""
        if not isinstance(task, Task) or not self.dimensions.issuperset(task.goals):
            raise ValueError("目标维度尚未登记")
        wanted = _dependencies(task.goals, (), self.rules.values())
        axes = tuple(a for k, a in self.axes.items() if k in wanted)
        found = {a.key for a in axes}
        pending = [r for r in self.rules.values() if r.output in wanted]
        layers = []
        while pending:
            layer = tuple(Step.from_rule(r) for r in pending if found.issuperset(r.inputs))
            if not layer:
                raise ValueError("规则无法从观察出发")
            bound = {s.rule for s in layer}
            pending = [r for r in pending if r.key not in bound]
            found.update(s.output for s in layer)
            layers.append(layer)
        routes, complete = routes_for(task.goals, self.axes, self.rules.values(), limits.route_limit)
        gaps = tuple(g for g in self.gaps if g.goal in task.goals)
        return Plan(self.version, task, axes, tuple(layers), routes, gaps, complete)

    def reflect(self, task, result=None, *, limits=Limits(), alternatives=False):
        """Diagnose gaps and propose grounded extensions without observing any values."""
        return reflect(self, task, result, limits, alternatives=alternatives)

    def diagnose(self, result, premise, *, origins=None):
        """Withhold one premise from an existing audit without executing the domain."""
        from .reasoning.premises import diagnose, unknown_observations
        if (not isinstance(result, Result) or result.version != self.version
                or result.task is None or result.conflict or result.status not in
                ("resolved", "needs_confirmation", "needs_evidence", "no_candidate")):
            raise ValueError("需要当前领域版本的无冲突核查结果")
        return diagnose(self, result.task, result.audit, premise, origins,
                        unknown_observations(result))

    def expand(self, report, *, version, selected=None, axes=None):
        """Compile selected hypotheses into a separate domain with no inherited answers."""
        return expand(self, report, version, selected, axes)

    def reopen(self, task, memory):
        """Only reuse a summary from the same domain and subject revision."""
        if not isinstance(memory, Memory) or (
                memory.version, memory.subject, memory.revision) != (
                self.version, task.subject, task.revision):
            raise ValueError("摘要与当前框架版本、对象或材料版本不匹配")
        if not self.dimensions.issuperset(memory.values):
            raise ValueError("摘要含有未登记的维度")
        return frozen(restore(memory.values, memory.recipes, self.rules))

    def run(self, task, facts=None, *, reader=None, proposer=None, memory=None, limits=Limits()):
        """Run one isolated task, including alternative paths and source checks."""
        if not isinstance(task, Task) or not isinstance(limits, Limits):
            raise TypeError("需要 Task 和 Limits")
        return _Execution(self, task, facts, reader, proposer, memory, limits).run()

    def session(self, facts=None, *, reader=None, proposer=None, bind=None):
        """Share raw observations across questions for one subject and revision."""
        from .reasoning.session import InquirySession
        return InquirySession(self, facts, reader=reader, proposer=proposer, bind=bind)

    def evolve(self, task, facts=None, *, reader=None, proposer=None, bind=None,
               limits=Limits(), max_trials=8, max_new_axes=None, simplify=False,
               strategy="greedy", answer_loss=0):
        """Grow greedily, compare initial unions, or revisit branches after each gain."""
        from .reasoning.evolution import evolve
        return evolve(self, task, facts, reader, proposer, bind, limits, max_trials, max_new_axes,
                      simplify, strategy, answer_loss)

    def simplify(self, task, facts=None, *, reader=None, proposer=None, limits=Limits()):
        """Find a reversible, independently replayed structure for this task."""
        from .reasoning.reduction import simplify
        return simplify(self, task, facts, reader, proposer, limits)


class _TrialChecks:
    """Local evaluations within one search. No answers, sources or route decisions."""

    def __init__(self, domain):
        # Operator names are unique in the registered domain including its
        # reserve. Expansion only enables those same registered operators.
        self.pure = {op.key for op in domain.operators + domain.reserve if op.pure}
        self.entries = {}

    def key(self, rule, values):
        if rule.operator not in self.pure or len(stages(rule)) != 1:
            return None
        # Keep operand order and identity. Equal floats can have different
        # signs at zero, and Python considers True, 1 and 1.0 equal.
        arguments = []
        for k in rule.inputs:
            v = values[k]
            if type(v) not in (bool, int, float, str):
                return None
            arguments.append((k, *scalar_key(v)))
        return rule.operator, rule.field, tuple(arguments)

    def has_match(self, rules, values):
        return any(self.key(rule, values) in self.entries for rule in rules)


class _Execution:
    """The audit log is write-only during inference. Scheduling uses IDs and statuses."""

    def __init__(self, app, task, facts, reader, proposer, memory, limits, *, evidence=None,
                 archive=None, trial_checks=None):
        self.app, self.task, self.limits = app, task, limits
        self.guard = app.stop_guard
        self.review_limits = limits if self.guard is None else replace(limits, review="all")
        self.direct = {}
        self.trial_checks = trial_checks if trial_checks and trial_checks.pure else None
        self.reused_checks = self.restore_checks = 0
        self.reader, self.proposer = reader, proposer
        self.facts = {} if facts is None else dict(facts)
        if not app.axes.keys() >= self.facts.keys():
            raise ValueError("直接输入只能提供已登记的观察维度")
        self.supplied = {k for k, v in self.facts.items() if v is not None}
        self.plan = app.plan(task, limits=limits)
        prior = {} if memory is None else app.reopen(task, memory)
        for k in self.supplied.intersection(prior):
            if not same(prior[k], self.facts[k]):
                raise ValueError("新读数与旧摘要矛盾，请更新材料版本并重新观察")
        # A fresh confirmation must not count an old summary as a witness.
        self.prior = prior
        # The same expression can be bound to a target name in one rule
        # and used under its original name in a longer derivation.
        self.aliases = {g: app._aliases.get(g, frozenset()).difference(task.confirm)
                        for g in task.confirm}
        fresh = _dependencies(task.confirm, (), app.rules.values())
        downstream = set(task.confirm).union(*self.aliases.values())
        while True:
            previous = len(downstream)
            for rule in app.rules.values():
                if not downstream.isdisjoint(rule.inputs):
                    downstream.add(rule.output)
            if len(downstream) == previous:
                break
        fresh.update(downstream)
        self.active = {k: v for k, v in prior.items() if k not in fresh}
        self.accepted = {}
        self.routes, self.complete = self.plan.routes, self.plan.complete
        if memory is not None:
            self.accepted.update((k, app.rules[k]) for k in memory.recipes
                                 if app.rules[k].output not in fresh and fresh.isdisjoint(app.rules[k].inputs))
            self.routes, self.complete = routes_for(
                task.goals, app.axes, app.rules.values(), limits.route_limit,
                seeds=set(self.active), supplied=self.supplied)
        self.sources, self.unavailable = {}, set()
        # Only original readings are shared between alternatives. Each version
        # must derive, verify and compact its answers again, without old recipes.
        self.evidence = evidence
        self.reused = {}
        if evidence is not None:
            for axis in self.plan.observations:
                k = axis.key
                # Bring back only observations addressed by this question.
                if k not in evidence and archive is not None and k in archive:
                    evidence[k] = archive[k]
                if k not in evidence:
                    continue
                obs = self.reused[k] = evidence[k]
                if obs.status == "known":
                    self.active[k], self.sources[k] = obs.value, obs.source
                else:
                    self.unavailable.add(k)
        self.passed, self.blocked = set(), set()
        self.spent = self.checks = 0
        self.history = []
        self.conflict = ()

    def audit(self):
        # Unlock dependants only from established confirmations. Two pending
        # claims cannot corroborate each other in a cycle.
        waiting = set(self.task.confirm)
        while True:
            aliases = set().union(*(self.aliases[g] for g in waiting))
            held = {r.key for r in self.app.rules.values()
                    if r.output in aliases or not waiting.isdisjoint(r.inputs)}
            audits = audit_routes(self.task, self.routes, self.sources, self.unavailable,
                                  self.passed, self.blocked, self.conflict, held=held,
                                  supplied=self.supplied if self.reader is None else None)
            unlocked = {a.goal for a in audits if a.disjoint and a.goal in waiting}
            if not unlocked:
                return audits
            waiting.difference_update(unlocked)

    def pending(self, audits):
        return tuple(outstanding(audits, self.task, self.review_limits, self.supplied))

    @property
    def remaining(self):
        budget = self.limits.read_budget
        return None if budget is None else budget-self.spent

    def affordable(self, path):
        return (not path.missing or self.remaining is None or
                any(self.app.axes[k].cost <= self.remaining for k in path.missing))

    def question_costs(self, paths):
        """Only pending, affordable direct observations may be taken out of a batch."""
        if self.reader is None:
            return {}
        return {k: self.app.axes[k].cost for path in paths for k in path.missing
                if k not in self.sources and k not in self.unavailable and k not in self.supplied
                and (self.remaining is None or self.app.axes[k].cost <= self.remaining)}

    def observe(self, groups, log):
        for keys in groups:
            order = sorted(keys, key=lambda k: k not in self.supplied)
            for k in order:
                if k in self.sources:
                    continue
                if k in self.unavailable:
                    break
                axis = self.app.axes[k]
                if self.remaining is not None and self.remaining < axis.cost:
                    continue
                if k in self.supplied:
                    obs = Observation("known", self.facts[k], self.task.subject)
                elif self.reader is not None:
                    obs = self.reader(self.task, axis)
                else:
                    log[k] = Observation("unknown")
                    self.unavailable.add(k)
                    break
                if not isinstance(obs, Observation):
                    raise TypeError("读取器必须返回 Observation")
                self.spent += axis.cost
                log[k] = obs
                if obs.status in ("conflict", "outside"):
                    self.conflict = (k,)
                    return obs.status
                if self.evidence is not None:
                    self.evidence[k] = obs
                if obs.status == "unknown":
                    self.unavailable.add(k)
                    break
                if any(k in v and not same(v[k], obs.value) for v in (self.active, self.prior)):
                    self.conflict = (k,)
                    return "conflict"
                self.active[k] = obs.value
                self.sources[k] = obs.source
                if self.guard is not None:
                    self.direct[k] = obs.value

    def ready(self):
        routes = self.pending(self.audit())
        eligible = {k for p in routes for k in p.route.rules if k not in self.passed}
        return tuple(r for k, r in self.app.rules.items()
                     if k in eligible and self.active.keys() >= set(r.inputs))

    def verify(self, proposals, reviews):
        before = frozen(self.active)
        cache = self.trial_checks
        for proposal in proposals:
            rule = self.app.rules[proposal.rule]
            signature = cache.key(rule, before) if cache is not None else None
            reused = signature is not None and signature in cache.entries
            if reused:
                steps = ((rule, *cache.entries[signature]),)
                self.reused_checks += 1
            else:
                if self.checks + len(stages(rule)) > self.limits.checks:
                    return "check_limit"
                steps = checked_steps(rule, before)
            for step, status, value in steps:
                if not reused:
                    self.checks += 1
                    if signature is not None:
                        cache.entries[signature] = status, value
                question = proposal if step.key == rule.key else Proposal(
                    step.key, step.question, step.principle.prediction, step.principle.refutation)
                reviews.append(Review(question, step.inputs, step.output, step.principle, status, value,
                                      reused))
            # A reused local result still competes with every other producer
            # of this output. Confirmation is rebuilt by audit() in this version.
            if status != "accepted":
                self.blocked.add(rule.key)
                continue
            key = rule.output
            if any(key in v and not same(v[key], value) for v in (self.active, self.prior)):
                self.conflict = (key,)
                self.blocked.add(rule.key)
                return "conflict"
            self.active[key] = value
            self.accepted[rule.key] = rule
            self.passed.add(rule.key)

    def compact(self, targets, stop):
        if stop is None:
            policy = replace(self.limits, capacity=None, loss=0)
            protected = tuple(targets)
        else:
            policy = self.limits
            protected = tuple(k for k in self.task.protected if k in targets)
        choice = select(self.active, tuple(self.accepted.values()), targets, protected, policy)
        seeds = {k: self.active[k] for k in choice.keys}
        snapshot = Memory(self.app.version, self.task.subject, self.task.revision, seeds, choice.recipes)
        replayed = self.app.reopen(self.task, snapshot)
        # Reopening succeeds only after every step, including folded ones,
        # has run independently. These never spend the candidate check budget.
        self.restore_checks += sum(len(stages(self.app.rules[k])) for k in snapshot.recipes)
        for k in targets:
            if k not in choice.missing and (k not in replayed or not same(self.active[k], replayed[k])):
                raise ValueError(f"精简后无法复现 {k}，请检查规则是否依赖隐含状态")
        if not set(protected).issubset(replayed):
            snapshot = None
            if stop == "resolved":
                stop = "capacity" if choice.optimal else "search_limit"
        return choice, snapshot, replayed, stop

    def result(self, stop, answers=None, needs=(), memory=None):
        answers = frozen(answers or {})
        missing = tuple(k for k in self.task.goals if k not in answers)
        return Result(stop, answers, missing, needs, memory, tuple(self.history), self.spent,
                      self.conflict, self.audit(), self.plan.gaps, self.app.version, self.task)

    def run(self):
        if not self.complete:
            return self.result("route_limit")
        preferred = self.app.preferred_axes
        question = None
        for number in range(1, self.limits.rounds+1):
            observed = dict(self.reused) if number == 1 else {}
            reviews = []
            # Explicit checks need a real observation even if the same key
            # can also be derived. Charge them before optional routes.
            required = self.guard.required if self.guard is not None else ()
            stop = None
            if required and number == 1:
                stop = self.observe(((k,) for k in required), observed)
            paths = () if stop else tuple(p for p in self.pending(self.audit()) if self.affordable(p))
            if question is not None and question in self.question_costs(paths):
                # One observation is not itself a proof route. The complete
                # set of pending routes still participates in ready() and audit().
                requested, price, optimal = (), self.app.axes[question].cost, False
                groups = ((question,),)
            else:
                requested, price, optimal = choose_paths(
                    paths, self.task, self.app.axes, self.supplied, self.reader is not None,
                    self.remaining, self.limits.route_limit, preferred=preferred)
                groups = (route.observations for route in requested)
            question = None
            if required and number == 1:
                price += self.spent
                optimal = False
            if stop is None:
                stop = self.observe(groups, observed)
            projected = tuple(self.active)
            ready = () if stop else self.ready()
            proposals, cross_checks = (), ()
            if (ready and self.checks >= self.limits.checks
                    and not (self.trial_checks and self.trial_checks.has_match(ready, self.active))):
                stop = "check_limit"
            elif ready:
                rank_only = self.proposer is not None and self.limits.proposal_policy == "rank"
                if not rank_only or len(ready) > 1:
                    proposals = _propose(self.task, ready, self.active, self.proposer)
                # The proposer may prioritize questions but cannot conceal a
                # competing conclusion by omitting its corresponding rule.
                # With ranking only, an empty list leaves the registered order intact.
                if rank_only or proposals or self.passed or self.active.keys() & set(self.task.goals):
                    chosen = {p.rule for p in proposals}
                    omitted = tuple(r for r in ready if r.key not in chosen)
                    cross_checks = tuple(r.key for r in omitted)
                    proposals += _propose(self.task, omitted, self.active, None)
                    stop = self.verify(proposals, reviews)
                else:
                    # An empty proposal leaves these paths untested, not rejected.
                    stop = "no_candidate"

            def log(selection, restored, reason):
                self.history.append(Cycle(number, frozen(observed), projected,
                                          tuple(r.key for r in ready), proposals, tuple(reviews),
                                          selection, tuple(restored), reason, requested, cross_checks,
                                          price, optimal, tuple(self.reused) if number == 1 else ()))

            if stop is not None:
                log(None, (), stop)
                return self.result(stop)

            # Only ordering can change between batches. The adviser gets IDs
            # and costs, never values, derived answers or mutable engine state.
            if self.app.reorder is not None:
                unavailable = frozenset(self.unavailable)
                if self.reader is None:
                    unavailable = unavailable.union(self.app.axes.keys() - self.supplied)
                updated = self.app.reorder(
                    number, sources=frozen(self.sources), unavailable=unavailable,
                    blocked=frozenset(self.blocked), spent=self.spent, remaining=self.remaining,
                )
                if updated is not None:
                    preferred = frozenset(names(updated))
                    if not preferred.issubset(self.app.axes):
                        raise ValueError("reordered axes must be eligible observations")

            audits = self.audit()
            todo = self.pending(audits)
            unconfirmed = {a.goal for a in audits if a.goal in self.task.confirm and not a.disjoint}
            answers = {k: self.active[k] for k in self.task.goals
                       if k in self.active and k not in unconfirmed}
            missing = set(self.task.goals).difference(answers)
            unmet = set(required).difference(self.direct)
            if (self.guard is not None and self.limits.review == "available" and todo
                    and not missing and not unmet
                    and not any(outstanding(audits, self.task, self.limits, self.supplied))):
                costs = self.question_costs(todo) if number < self.limits.rounds else {}
                attempt = self.guard.assess(number, audits, frozen(self.direct),
                                            frozenset(self.unavailable), frozen(answers), frozen(costs),
                                            self.remaining, frozen(self.sources))
                if attempt.status == "stable":
                    todo = ()
                else:
                    question = attempt.question
            open_paths = set(todo)
            pending_rules = {k for p in todo for k in p.route.rules if k not in self.passed}
            need_keys = {k for a in audits for p in a.paths
                         if (a.goal in missing and p.status == "unavailable") or p in open_paths
                         for k in p.missing}
            needs = tuple(k for k in self.app.axes if k in need_keys or k in unmet)
            continuing = any(self.affordable(p) for p in todo)
            if continuing and number == self.limits.rounds:
                stop = "round_limit"
            elif not continuing:
                if todo or unmet.difference(self.unavailable):
                    stop = "read_limit"
                elif unmet:
                    stop = "needs_evidence"
                elif unconfirmed.intersection(self.active):
                    stop = "needs_confirmation"
                elif missing:
                    stop = "needs_evidence" if needs else "no_candidate"
                else:
                    stop = "resolved"

            # Unfinished competing routes must not be bypassed by resuming
            # from a provisional value that looks like a settled answer.
            if stop and (unmet or any(p.route.goal in self.active for p in todo)
                         or any(self.app.rules[k].output in self.active for k in pending_rules)):
                log(None, (), stop)
                return self.result(stop, needs=needs)
            if stop and unconfirmed.intersection(self.active):
                log(None, (), stop)
                return self.result(stop, answers, needs)

            targets = {k: self.task.weights[k] for k in answers}
            # Keep provisional values until independent goals finish, so
            # that later rounds cannot mistake them for missing evidence.
            for k in self.task.confirm:
                if k in unconfirmed and k in self.active:
                    targets[k] = self.task.weights[k]
            # Protect operands of unfinished joins. A rejected route has no
            # further claim on working memory.
            for audit in audits:
                for path in audit.paths:
                    waiting = path.status in ("unavailable", "awaiting_confirmation")
                    # A competing proof can unlock after another proof has
                    # already answered the goal. Its accepted intermediates
                    # cannot be read or derived a second time in this run.
                    held = path.status == "awaiting_confirmation" and stop is None
                    if path not in open_paths and not held and not (audit.goal in missing and waiting):
                        continue
                    for k in path.route.rules:
                        if k not in self.passed and k not in self.blocked:
                            rule = self.app.rules[k]
                            for dim in (*rule.inputs, rule.output):
                                if dim in self.active:
                                    targets.setdefault(dim, 1)
            choice, memory, restored, stop = self.compact(targets, stop)
            log(choice, restored, stop)
            if stop is not None:
                return self.result(stop, answers, needs, memory)
            self.active = dict(restored)
        raise AssertionError("运行轮次未正确终止")
