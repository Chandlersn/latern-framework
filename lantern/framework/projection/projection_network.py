"""Compose finite projections without materializing the global truth table."""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from fractions import Fraction
from graphlib import TopologicalSorter
from itertools import product
from math import prod

from ..evaluation.conditions import _condition_bit
from ..contracts import Exportable, fingerprint, frozen, name, names
from .decision_diagram import Branch, DiagramBuilder, reachable, restrict
from .projection_planning import BlockPlan, independent_plan
from .projection_table import ProjectionTable, _axis_keys


@dataclass(frozen=True)
class ProjectionNode:
    """A complete local table on raw integer bits and/or previous text labels."""

    key: str
    inputs: tuple[str, ...]
    rows: Mapping[tuple, str]

    def __post_init__(self):
        name(self.key)
        inputs = names(self.inputs)
        if not inputs or not isinstance(self.rows, Mapping) or not self.rows:
            raise ValueError("a projection node needs inputs and rows")
        for code, label in self.rows.items():
            if not isinstance(code, tuple) or len(code) != len(inputs):
                raise ValueError("one value per local input required")
            for item in code:
                if not isinstance(item, str):
                    _condition_bit(item)
            name(label)
        object.__setattr__(self, "inputs", inputs)
        object.__setattr__(self, "rows", frozen(self.rows))

    def _validate(self, domains):
        expected = tuple(domains[k] for k in self.inputs)
        if (len(self.rows) != prod(map(len, expected))
                or any(v not in domain for code in self.rows for v, domain in zip(code, expected))):
            raise ValueError(f"incomplete or invalid local table: {self.key}")


@dataclass(frozen=True)
class NetworkReview(Exportable):
    """A text label may itself mean 'unknown'. None means still undetermined."""

    states: Mapping[str, str | None]
    outputs: tuple[str, ...]
    pending: tuple[str, ...]

    @property
    def state(self):
        if self.pending:
            return None
        return frozen({key: self.states[key] for key in self.outputs})

    @property
    def next_axis(self):
        return self.pending[0] if self.pending else None


@dataclass(frozen=True)
class ProjectionNetwork:
    """One decision root per local node. Only named outputs govern stopping."""

    axes: tuple
    nodes: tuple[ProjectionNode, ...]
    outputs: tuple[str, ...]
    work: int
    fingerprint: str
    _vertices: tuple = field(repr=False)
    _roots: Mapping[str, int] = field(repr=False)
    _priority: tuple[int, ...] = field(repr=False)
    plans: tuple[BlockPlan, ...] | None = field(default=None, repr=False)

    @classmethod
    def compile(cls, axes, nodes, *, outputs, work_limit=100000):
        """Build from local tables. Limit joint input states across all applications."""
        axes, nodes = tuple(axes), tuple(nodes)
        keys, outputs = _axis_keys(axes), names(outputs)
        if type(work_limit) is not int or work_limit < 1:
            raise ValueError("work_limit must be a positive integer")
        if not nodes or not all(isinstance(n, ProjectionNode) for n in nodes):
            raise ValueError("expected projection nodes")
        node_keys = names(n.key for n in nodes)
        lookup = dict(zip(node_keys, nodes))
        if set(keys).intersection(lookup) or not outputs or set(outputs).difference(lookup):
            raise ValueError("node and axis names must be distinct and outputs must name nodes")
        known = set(keys).union(lookup)
        graph = TopologicalSorter()
        for key in sorted(lookup):
            inputs = lookup[key].inputs
            if set(inputs).difference(known):
                raise ValueError(f"unknown input to {key}")
            graph.add(key, *(s for s in inputs if s in lookup))
        ordered = tuple(lookup[k] for k in graph.static_order())
        domains = dict.fromkeys(keys, frozenset((0, 1)))
        for node in ordered:
            node._validate(domains)
            domains[node.key] = frozenset(node.rows.values())

        pool = DiagramBuilder(work_limit)
        zero, one = pool.intern(0), pool.intern(1)
        refs = {k: pool.branch(i, zero, one) for i, k in enumerate(keys)}
        for node in ordered:
            refs[node.key] = pool.compose(tuple(refs[k] for k in node.inputs), node.rows)
        roots = frozen({n.key: refs[n.key] for n in ordered})
        spec = [(n.key, n.inputs, sorted(n.rows.items())) for n in ordered]
        digest = fingerprint(("projection-network-v1", axes, spec, outputs))
        priority = tuple(sorted(range(len(axes)), key=lambda i: axes[i].cost))
        return cls(axes, ordered, outputs, pool.work, digest, tuple(pool.vertices), roots, priority)

    @classmethod
    def factor(cls, table, blocks, *, output="combined", work_limit=100000):
        """Construct the smallest separate summary of each block of a small reference."""
        if not isinstance(table, ProjectionTable) or not isinstance(blocks, Mapping):
            raise TypeError("expected a ProjectionTable and named blocks")
        keys = _axis_keys(table.axes)
        parts = {name(k): names(v) for k, v in blocks.items()}
        flat = names(a for part in parts.values() for a in part)
        if not all(parts.values()) or set(flat) != set(keys):
            raise ValueError("nonempty blocks must partition the reference axes")
        if len(table.states) != 1 << len(keys):
            raise ValueError("incomplete reference")
        codes = tuple(product((0, 1), repeat=len(keys)))
        summaries, layers = [], []
        for key in sorted(parts):
            indices = tuple(keys.index(k) for k in parts[key])
            local = [tuple(bits[i] for i in indices) for bits in codes]
            # Filtering lexicographic full codes by fixed local bits always
            # leaves the other bits in the same order, even for interleaved blocks.
            reactions = defaultdict(list)
            for inp, state in zip(local, table.states):
                reactions[inp].append(state)
            ids, rows = {}, {}
            for inp, row in sorted(reactions.items()):
                rows[inp] = ids.setdefault(tuple(row), str(len(ids)))
            summaries.append([rows[inp] for inp in local])
            layers.append(ProjectionNode(key, parts[key], rows))
        combined = {}
        for code, label in zip(zip(*summaries), table.states):
            if combined.setdefault(code, label) != label:
                raise AssertionError("block summaries lost a distinction")
        layers.append(ProjectionNode(output, tuple(sorted(parts)), combined))
        return cls.compile(table.axes, layers, outputs=(output,), work_limit=work_limit)

    @property
    def cells(self):
        return sum(len(node.rows) for node in self.nodes)

    @property
    def vertices(self):
        """Storage count, including raw bits, intermediate results and terminals."""
        return len(self._vertices)

    @property
    def branches(self):
        """Nonterminal vertices reachable from the protected roots only."""
        return len(reachable(self._vertices, (self._roots[k] for k in self.outputs)))

    def plan_independent(self, counts=None, *, cell_limit=4096, search_limit=10000):
        """Return a new network with a product-distribution question order."""
        if self.plans is not None:
            raise ValueError("build a new plan from the original network")
        plans, weights = independent_plan(self, counts, cell_limit, search_limit)
        digest = fingerprint((self.fingerprint, "independent-v1", weights, plans))
        return replace(self, plans=plans, fingerprint=digest)

    @property
    def expected_cost(self):
        """Exact cost under the declared product model, starting without evidence."""
        if self.plans is None:
            return None
        return sum((p.expected_cost for p in self.plans), Fraction())

    def inspect(self, observed):
        """Restrict every node to the same evidence, then find essential remaining axes."""
        if not isinstance(observed, Mapping):
            raise TypeError("observed must map raw axis keys to bits")
        bits = {i: _condition_bit(observed[a.key]) for i, a in enumerate(self.axes)
                if a.key in observed}
        if len(bits) != len(observed):
            raise ValueError("unregistered projection axis")
        vertices, roots = restrict(self._vertices, self._roots, bits)
        states = {k: None if isinstance(vertices[i], Branch) else vertices[i]
                  for k, i in roots.items()}
        live = reachable(vertices, (roots[k] for k in self.outputs))
        needed = {vertices[i].axis for i in live}
        pending = tuple(self.axes[i].key for i in self._priority if i in needed)
        if self.plans and pending:
            for plan in self.plans:
                if any(states[k] is None for k in plan.outputs):
                    preferred = plan.next_axis(observed)
                    if preferred in pending:
                        pending = (preferred,) + tuple(k for k in pending if k != preferred)
                    break
        return NetworkReview(frozen(states), self.outputs, pending)

    def state_for(self, observed):
        return self.inspect(observed).state

    def support(self, observed):
        """Return one inclusion-minimal certificate. Try dropping costly axes first."""
        state = self.state_for(observed)
        if state is None:
            return None
        kept = dict(observed)
        for i in reversed(self._priority):
            key = self.axes[i].key
            if key in kept:
                bit = kept.pop(key)
                if self.state_for(kept) != state:
                    kept[key] = bit
        return tuple(a.key for a in self.axes if a.key in kept)
