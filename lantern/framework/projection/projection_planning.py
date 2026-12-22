"""Optional exact scheduling under an explicitly independent input model."""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from itertools import product
from math import prod

from ..evaluation.conditions import ConditionTree
from .decision_diagram import Branch, reachable
from .projection_table import ProjectionTable


@dataclass(frozen=True)
class BlockPlan:
    outputs: tuple[str, ...]
    axes: tuple[str, ...]
    weight: int
    tree_states: int
    tree: ConditionTree

    @property
    def expected_cost(self):
        return Fraction(self.tree.query_cost, self.weight)

    def next_axis(self, observed):
        bits = {i: observed[k] for i, k in enumerate(self.axes) if k in observed}
        i = self.tree.next_condition(bits)
        return self.axes[i] if i is not None else None


def _components(network):
    """Connected components of the output-to-essential-axis incidence graph."""
    support, users = {}, defaultdict(list)
    for key in network.outputs:
        refs = reachable(network._vertices, (network._roots[key],))
        support[key] = {network._vertices[ref].axis for ref in refs}
        for i in support[key]:
            users[i].append(key)
    done = set()
    order = {key: i for i, key in enumerate(network.outputs)}
    for key in network.outputs:
        if key in done or not support[key]:
            continue
        stack, group, indices = [key], set(), set()
        while stack:
            current = stack.pop()
            if current in group:
                continue
            group.add(current)
            for i in support[current] - indices:
                indices.add(i)
                stack.extend(users[i])
        done.update(group)
        yield tuple(sorted(group, key=order.get)), tuple(sorted(indices))


def _label(network, key, bits):
    node = network._vertices[network._roots[key]]
    while isinstance(node, Branch):
        node = network._vertices[node.high if bits[node.axis] else node.low]
    return node


def independent_plan(network, counts, cell_limit, search_limit):
    """Use integer product weights. The original graph alone determines answers."""
    if any(type(n) is not int or n < 1 for n in (cell_limit, search_limit)):
        raise ValueError("expected positive cell and search limits")
    keys = tuple(axis.key for axis in network.axes)
    if counts is None:
        counts = dict.fromkeys(keys, (0, 0))
    if not isinstance(counts, Mapping) or set(counts) != set(keys):
        raise ValueError("supply counts for every axis")
    weights = []
    for key in keys:
        pair = counts[key]
        if (not isinstance(pair, (list, tuple)) or len(pair) != 2
                or any(type(n) is not int or n < 0 for n in pair)):
            raise ValueError("expected a pair of nonnegative integer counts")
        weights.append((1 + pair[0], 1 + pair[1]))

    components = tuple(_components(network))
    if sum(1 << len(indices) for _, indices in components) > cell_limit:
        raise OverflowError("projection plan cell limit exceeded")
    plans = []
    for outputs, indices in components:
        if search_limit < 1:
            raise OverflowError("projection plan search limit exceeded")
        labels, frequencies, symbols = {}, {}, {}
        for code in product((0, 1), repeat=len(indices)):
            bits = dict(zip(indices, code))
            state = tuple(_label(network, key, bits) for key in outputs)
            labels[code] = symbols.setdefault(state, str(len(symbols)))
            frequencies[code] = prod(weights[i][value] for i, value in bits.items())
        axes = tuple(network.axes[i] for i in indices)
        table = ProjectionTable.compile(axes, labels, frequencies=frequencies, search_limit=search_limit)
        if not table.tree_complete:
            raise OverflowError("projection plan search limit exceeded")
        search_limit -= table.tree_states
        plans.append(BlockPlan(outputs, tuple(a.key for a in axes), sum(frequencies.values()),
                               table.tree_states, table.tree))
    return tuple(plans), tuple(weights)
