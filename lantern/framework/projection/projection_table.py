"""Cost-aware early stopping for a *complete* binary projection table.

A state can encode several views, including an explicit disagreement. Frequencies
are planning weights only. An unseen combination can still refute a shortcut.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from itertools import combinations, product

from ...core import Axis
from ..evaluation.conditions import ConditionTree, _build_tree, _condition_bit
from ..contracts import Exportable, fingerprint, name, names


@dataclass(frozen=True)
class _Cell:
    bits: tuple[int, ...]
    fit_support: int


def _axis_keys(axes):
    if not axes or not all(isinstance(a, Axis) for a in axes):
        raise ValueError("expected a nonempty sequence of axes")
    keys = names(a.key for a in axes)
    for axis in axes:
        name(axis.question)
        if type(axis.cost) is not int or axis.cost <= 0:
            raise ValueError("axis cost must be a positive integer")
    return keys


def _validate_codes(mapping, width):
    if not isinstance(mapping, Mapping):
        raise TypeError("expected a mapping from binary tuples")
    for code in mapping:
        if not isinstance(code, tuple) or len(code) != width:
            raise ValueError("each code must cover all axes")
        for bit in code:
            _condition_bit(bit)


@dataclass(frozen=True)
class ProjectionSupport(Exportable):
    """A replayable subset of the observations paid for on this branch."""

    state: str
    retained: tuple[str, ...]
    cost: int
    evaluated: int
    optimal: bool


@dataclass(frozen=True)
class ProjectionTable(Exportable):
    """A state-preserving plan. Conditions are numbered in axis order, starting at 0."""

    axes: tuple[Axis, ...]
    states: tuple[str, ...]
    retained: tuple[str, ...]
    tree: ConditionTree
    tree_states: int
    tree_complete: bool
    weight_digest: str

    @classmethod
    def compile(cls, axes, states, *, frequencies=None, search_limit=10000):
        """Compile all completions, never imputing missing cells from nearby cases."""
        axes = tuple(axes)
        keys = _axis_keys(axes)
        if type(search_limit) is not int or search_limit <= 0:
            raise ValueError("search_limit must be a positive integer")
        width = len(axes)
        _validate_codes(states, width)
        if len(states) != 1 << width:
            raise ValueError("complete table required, including unobserved combinations")
        frequencies = {} if frequencies is None else frequencies
        _validate_codes(frequencies, width)
        if any(type(n) is not int or n < 0 for n in frequencies.values()):
            raise ValueError("frequencies must be nonnegative integers")
        cells = tuple(_Cell(bits, frequencies.get(bits, 0))
                      for bits in product((0, 1), repeat=width))
        labels = tuple(name(states[cell.bits]) for cell in cells)
        # An axis is indispensable iff some pair differing in just that bit
        # changes state. All other bits can be flipped one by one without effect.
        retained = []
        for i, key in enumerate(keys):
            mask = 1 << (width - i - 1)
            if any(label != labels[j ^ mask] for j, label in enumerate(labels)):
                retained.append(key)
        tree, count, complete = _build_tree(
            cells, tuple(range(width)), labels.__getitem__, search_limit,
            costs={i: a.cost for i, a in enumerate(axes)})
        return cls(axes, labels, tuple(retained), tree, count, complete,
                   fingerprint(tuple(cell.fit_support for cell in cells)))

    @property
    def fingerprint(self):
        return fingerprint(self)

    def state_for(self, observed):
        """Return the common state of every compatible completion or None."""
        if not isinstance(observed, Mapping):
            raise TypeError("observed must map axis keys to binary values")
        if set(observed).difference(a.key for a in self.axes):
            raise ValueError("unregistered projection axis")
        mask = target = 0
        for axis in self.axes:
            mask <<= 1
            target <<= 1
            if axis.key in observed:
                mask |= 1
                target |= _condition_bit(observed[axis.key])
        label = self.states[target]
        if len(observed) == len(self.axes):
            return label
        return label if all(value == label for code, value in enumerate(self.states)
                            if code & mask == target) else None

    def minimal_support(self, observed, *, search_limit=10000):
        """Minimize a settled branch by count, then cost. Never fetch an unread bit."""
        if type(search_limit) is not int or search_limit <= 0:
            raise ValueError("search_limit must be a positive integer")
        state = self.state_for(observed)
        if state is None:
            return None
        paid = tuple(a for a in self.axes if a.key in observed)
        best = paid
        cost = sum(a.cost for a in best)
        work = 0

        def report(optimal):
            return ProjectionSupport(state, tuple(a.key for a in best), cost, work, optimal)

        for size in range(len(paid)):
            for subset in combinations(paid, size):
                if work >= search_limit:
                    return report(False)
                work += 1
                price = sum(a.cost for a in subset)
                if len(best) == size and price >= cost:
                    continue
                if self.state_for({a.key: observed[a.key] for a in subset}) == state:
                    best, cost = subset, price
            if len(best) == size:
                break
        return report(True)
