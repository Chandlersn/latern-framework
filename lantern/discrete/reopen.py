"""Precompute one possible follow-up at each ambiguous, field-limited leaf."""

from collections import Counter, defaultdict
from dataclasses import dataclass

from ..core import Decision
from ..discovery import Prediction, Projection, propose
from ..theory import Hypothesis, hypotheses


def read_fields(trace):
    return {k for p, _ in trace for k in p.inputs}


def _blocked(model, fields):
    pred = model.predict(fields, reserve=1)
    if (pred.decision.conclusion is not None or not pred.decision.votes
            or len(pred.trace) >= model.budget
            or len(read_fields(pred.trace)) != model.max_fields
            or any(v is None for _, v in pred.trace)):
        return None
    return pred.trace


@dataclass(frozen=True)
class Review:
    path: tuple
    rule: Projection
    train_n: int
    validation_n: int
    validation_net: int
    trial_only: bool
    basis: Hypothesis


class Reopened:
    """Keep the original path. A previously unused field must earn its place."""

    def __init__(self, model, train, validation, schema, *, support=4, min_gain=.02):
        if model.max_fields is None:
            raise ValueError("需要指定原始字段上限")
        hypotheses(schema)
        if model.schema is not None and schema != model.schema:
            raise ValueError("复查时不能更换观测对象或理论依据")
        if not 0 <= min_gain <= 1 or type(support) is not int or support < 1:
            raise ValueError("验证门槛或最少样本数无效")
        train, validation = tuple(train), tuple(validation)
        ids = [r.uid for r in train + validation]
        if not train or not validation or len(set(ids)) != len(ids):
            raise ValueError("两组材料应非空，编号不得重复")
        self.base, self.reviews, self._extra = model, [], {}
        blocked, check = defaultdict(list), defaultdict(list)
        for source, buckets in ((train, blocked), (validation, check)):
            for r in source:
                path = _blocked(model, r.fields)
                if path is not None:
                    buckets[path].append(r)
        for path, cases in blocked.items():
            used = read_fields(path)
            # One proposal per leaf, ranked before any validation labels are read.
            candidate = next((c for c in propose(cases, (), schema, support=support)
                              if c.errors_removed > 0 and
                              len(set(c.rule.inputs) - used) == 1), None)
            if candidate is None:
                continue
            operator = candidate.rule
            votes = defaultdict(Counter)
            for row in cases:
                votes[operator.read(row.fields)][row.label] += 1
            self._extra[path] = (operator, dict(votes))
            net = 0
            for row in check[path]:
                old = model.predict(row.fields, reserve=1).majority
                new = self.preview(row.fields).majority
                net += int(new == row.label) - int(old == row.label)
            accept = (len(check[path]) >= support and net > 0
                      and net / len(validation) >= min_gain)
            if not accept:
                del self._extra[path]
            self.reviews.append(Review(path, operator, len(cases), len(check[path]), net, accept,
                                       candidate.basis))

    def preview(self, fields):
        """Shadow evaluation only. Standard predictions still use the frozen base."""
        first = self.base.predict(fields, reserve=1)
        if first.trace not in self._extra:
            return first
        operator, partitions = self._extra[first.trace]
        value = operator.read(fields)
        history = first.trace + ((operator, value),)
        if value not in partitions:
            # An unknown answer does not strengthen the original conclusion.
            return Prediction(first.decision, history)
        votes = partitions[value]
        risk = 1 - max(votes.values()) / sum(votes.values())
        status = "resolved" if len(votes) == 1 else "unresolved"
        return Prediction(Decision(status, None, dict(votes), risk, risk, 0), history)
