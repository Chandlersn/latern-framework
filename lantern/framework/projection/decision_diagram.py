"""Shared ordered decision diagrams for finite local projection functions.

A reference indexes a topologically ordered tuple. Terminals are input bits
or text states. A branch stores references, never independent possible values.
"""

from typing import NamedTuple


class Branch(NamedTuple):
    axis: int
    low: int
    high: int


class DiagramBuilder:
    def __init__(self, work_limit):
        self.vertices = []
        self._unique = {}
        self.work = 0
        self._limit = work_limit

    def intern(self, vertex):
        if vertex not in self._unique:
            self._unique[vertex] = len(self.vertices)
            self.vertices.append(vertex)
        return self._unique[vertex]

    def branch(self, axis, low, high):
        if low == high:
            return low
        return self.intern(Branch(axis, low, high))

    def compose(self, inputs, rows):
        """Apply one local table, splitting all uses of a shared bit together."""
        memo = {}
        stack = [(inputs, None)]
        while stack:
            refs, children = stack.pop()
            if refs in memo:
                continue
            if children is not None:
                axis, low, high = children
                memo[refs] = self.branch(axis, memo[low], memo[high])
                continue
            if self.work >= self._limit:
                raise OverflowError("projection network composition work limit exceeded")
            self.work += 1
            args = tuple(self.vertices[i] for i in refs)
            axis = min((arg.axis for arg in args if isinstance(arg, Branch)), default=None)
            if axis is None:
                memo[refs] = self.intern(rows[args])
                continue
            low = tuple(v.low if isinstance(v, Branch) and v.axis == axis else i
                        for i, v in zip(refs, args))
            high = tuple(v.high if isinstance(v, Branch) and v.axis == axis else i
                         for i, v in zip(refs, args))
            # Expand in postorder without imposing a Python recursion depth.
            stack.extend(((refs, (axis, low, high)), (high, None), (low, None)))
        return memo[inputs]


def restrict(vertices, roots, bits):
    """Substitute observations and re-reduce. A late bit can cancel an early branch."""
    if not bits:
        return vertices, roots
    pool = DiagramBuilder(0)
    reduced = []
    for node in vertices:
        if not isinstance(node, Branch):
            ref = pool.intern(node)
        elif node.axis in bits:
            ref = reduced[node.high if bits[node.axis] else node.low]
        else:
            ref = pool.branch(node.axis, reduced[node.low], reduced[node.high])
        reduced.append(ref)
    return pool.vertices, {k: reduced[i] for k, i in roots.items()}


def reachable(vertices, roots):
    """Return only nonterminal vertices reachable from the selected outputs."""
    todo = list(roots)
    seen = set()
    while todo:
        ref = todo.pop()
        node = vertices[ref]
        if ref in seen or not isinstance(node, Branch):
            continue
        seen.add(ref)
        todo.extend((node.low, node.high))
    return seen
