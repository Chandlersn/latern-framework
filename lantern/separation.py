"""Small exact searches for identifying a row using only named questions."""

from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations


def _bits(mask):
    while mask:
        one = mask & -mask
        yield one.bit_length()-1
        mask ^= one


@dataclass(frozen=True)
class Fixed:
    questions: int
    solutions: tuple[tuple[str, ...], ...]
    constraints: int


@dataclass(frozen=True)
class Visit:
    status: str
    row: int | None
    trace: tuple[tuple[str, str | None], ...]


@dataclass(frozen=True)
class Node:
    row: int | None = None
    key: str | None = None
    children: tuple[tuple[str, "Node"], ...] = ()

    def follow(self, get, *, budget=None):
        if budget is not None and (type(budget) is not int or budget < 0):
            raise ValueError("提问预算应是非负整数")
        node, trace = self, []
        while node.row is None:
            if len(trace) == budget:
                return Visit("budget", None, tuple(trace))
            answer = get(node.key)
            trace.append((node.key, answer))
            if answer is None:
                return Visit("unknown", None, tuple(trace))
            node = dict(node.children).get(answer)
            if node is None:
                return Visit("conflict", None, tuple(trace))
        return Visit("resolved", node.row, tuple(trace))


@dataclass(frozen=True)
class Adaptive:
    depth: int
    total: int
    root: Node
    pools: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class Tradeoffs:
    depth: int
    # For each strict improvement, one witness pool and its total cost.
    options: tuple[tuple[tuple[str, ...], int], ...]
    append_one: int | None


def _minimal(masks):
    """Discard supersets. They cannot help when other branches share questions."""
    keep = []
    for mask in sorted(set(masks), key=lambda x: (x.bit_count(), x)):
        if not any(other & mask == other for other in keep):
            keep.append(mask)
    return tuple(keep)


class QuestionBank:
    """Each column is a deterministic question, with one answer per possibility.

    Equivalent columns are counted once. An answer is read only along the
    chosen path. A query costs one unit, independent of its implementation.
    """

    def __init__(self, columns):
        unique = {}
        size = None
        for key, values in columns.items():
            values = tuple(values)
            if not isinstance(key, str) or not key or not values or any(
                    not isinstance(v, str) or not v for v in values):
                raise ValueError("需要命名的问题和完整的答案列")
            if size is not None and len(values) != size:
                raise ValueError("每一列必须对应同一组摆放")
            size = len(values)
            unique.setdefault(values, key)
        if not unique or len(set(zip(*unique))) != size:
            raise ValueError("所有问题合起来仍无法区分输入")
        self.size = size
        self.names = tuple(unique.values())
        self.rows = tuple(zip(*unique))
        self.parts = tuple(
            tuple((v, sum(1 << i for i, answer in enumerate(col) if answer == v))
                  for v in sorted(set(col)))
            for col in unique
        )

    def _constraints(self):
        masks = {sum(1 << i for i, (u, v) in enumerate(zip(a, b)) if u != v)
                 for a, b in combinations(self.rows, 2)}
        return _minimal(masks)

    def _coverage(self):
        constraints = self._constraints()
        covers = tuple(sum(1 << i for i, m in enumerate(constraints) if m & (1 << j))
                       for j in range(len(self.names)))

        def options(missing):
            i = (missing & -missing).bit_length()-1
            for j in _bits(constraints[i]):
                yield j, missing & ~covers[j]

        @lru_cache(None)
        def cost(missing):
            return 0 if not missing else 1 + min(cost(rest) for _, rest in options(missing))

        return covers, (1 << len(constraints))-1, options, cost

    def fixed(self):
        """All smallest sets of columns that separate every pair of rows."""
        _, all_pairs, options, cost = self._coverage()

        @lru_cache(None)
        def solutions(missing):
            if not missing:
                return {0}
            return {plan | (1 << j) for j, rest in options(missing)
                    if cost(rest)+1 == cost(missing) for plan in solutions(rest)}

        sets = tuple(sorted(tuple(self.names[i] for i in _bits(plan))
                            for plan in solutions(all_pairs)))
        return Fixed(cost(all_pairs), sets, all_pairs.bit_count())

    def _planner(self):
        width = max(map(len, self.parts))
        all_rows = (1 << self.size)-1

        @lru_cache(None)
        def solve(group, depth):
            size = group.bit_count()
            if size == 1:
                return 0, None
            if not depth or size > width**depth:
                return None
            best = None
            for i, parts in enumerate(self.parts):
                children = [g for _, mask in parts if (g := mask & group)]
                if len(children) < 2:
                    continue
                # The parent question is asked once for every possible row.
                paid = size
                for child in sorted(children, key=int.bit_count, reverse=True):
                    choice = solve(child, depth-1)
                    if choice is None:
                        break
                    paid += choice[0]
                    if best and paid >= best[0]:
                        break
                else:
                    best = paid, i
            return best

        for depth in range(len(self.names)+1):
            if solve(all_rows, depth) is not None:
                return all_rows, depth, solve
        raise AssertionError("所有行互异，依次问完全部问题应能区分")

    def adaptive(self):
        """Minimize worst depth, then total visits, then the global question count."""
        all_rows, depth, solve = self._planner()

        def optimal(group, depth):
            target = solve(group, depth)[0]
            for i, parts in enumerate(self.parts):
                children = tuple((v, mask & group) for v, mask in parts if mask & group)
                if len(children) < 2:
                    continue
                paid = group.bit_count()
                for _, child in children:
                    choice = solve(child, depth-1)
                    if choice is None:
                        break
                    paid += choice[0]
                    if paid > target:
                        break
                else:
                    if paid == target:
                        yield i, children

        @lru_cache(None)
        def pools(group, depth):
            if group.bit_count() == 1:
                return (0,)
            candidates = []
            for i, children in optimal(group, depth):
                masks = (1 << i,)
                for _, child in children:
                    masks = _minimal(a | b for a in masks for b in pools(child, depth-1))
                candidates.extend(masks)
            return _minimal(candidates)

        def build(group, depth, allowed):
            if group.bit_count() == 1:
                return Node(row=group.bit_length()-1)
            for i, children in optimal(group, depth):
                if allowed & (1 << i) and all(
                        any(pool & allowed == pool for pool in pools(child, depth-1))
                        for _, child in children):
                    edges = tuple((v, build(child, depth-1, allowed)) for v, child in children)
                    return Node(key=self.names[i], children=edges)
            raise AssertionError("指定问题集合中未找到最优树")

        sets = pools(all_rows, depth)
        chosen = sets[0]
        smallest = tuple(tuple(self.names[i] for i in _bits(bits))
                         for bits in sets if bits.bit_count() == chosen.bit_count())
        return Adaptive(depth, solve(all_rows, depth)[0], build(all_rows, depth, chosen), smallest)

    def frontier(self):
        """Exact total-visit frontier at the minimum achievable worst depth."""
        root, depth, solve = self._planner()
        n = len(self.names)
        full = (1 << n)-1
        lower = solve(root, depth)[0]
        impossible = self.size * depth + 1
        covers, missing, _, cover_cost = self._coverage()

        @lru_cache(None)
        def relevant(group):
            # A constant question cannot help in any descendant.
            return sum(1 << j for j, parts in enumerate(self.parts)
                       if all(mask & group != group for _, mask in parts))

        @lru_cache(None)
        def choices(group, d):
            # Lower bounds from unrestricted optimal subtrees, cheapest first.
            costs = []
            for j, parts in enumerate(self.parts):
                children = tuple(mask & group for _, mask in parts if mask & group)
                if len(children) < 2:
                    continue
                bounds = [solve(g, d-1) for g in children]
                if all(v is not None for v in bounds):
                    price = group.bit_count() + sum(v[0] for v in bounds)
                    costs.append((price, 1 << j, children))
            return tuple(sorted(costs))

        @lru_cache(100000)
        def limited(group, d, allowed, extra):
            """Best tree costing at most unrestricted optimum plus extra."""
            if group.bit_count() == 1:
                return 0, 0
            cap = solve(group, d)[0]+extra
            best = impossible, 0
            for price, bit, children in choices(group, d):
                if price > cap:
                    break
                if not bit & allowed:
                    continue
                paid, used = price, bit
                for child in children:
                    if child.bit_count() == 1:
                        continue
                    cost, mask = limited(child, d-1, allowed & relevant(child), cap-paid)
                    paid += cost - solve(child, d-1)[0]
                    if paid > cap:
                        break
                    used |= mask
                else:
                    best, cap = (paid, used), paid-1
            return best

        best = [(impossible, 0)] * (n+1)

        def record(cost, pool):
            for k in range(pool.bit_count(), n+1):
                if best[k][0] > cost:
                    best[k] = cost, pool

        record(*limited(root, depth, full, 0))
        fixed = self.fixed()
        minimum = fixed.questions
        smallest = [sum(1 << self.names.index(k) for k in keys) for keys in fixed.solutions]
        cheapest = []
        for pool in smallest:
            price, used = limited(root, depth, pool, impossible-1-lower)
            record(price, used)
            cheapest.append((price, pool))

        # A separate baseline preserves every member of an optimal small pool.
        append = impossible
        for price, pool in cheapest:
            if price != best[minimum][0] or price == impossible:
                continue
            for j in _bits(full ^ pool):
                cost, used = limited(root, depth, pool | (1 << j), append-1-lower)
                append = min(append, cost)
                record(cost, used)

        # Remove expensive-to-lose questions first. Ordering only affects speed.
        penalty = [limited(root, depth, full ^ (1 << j), impossible-1-lower)[0]
                   for j in range(n)]

        def search(allowed, required, remaining):
            # Any pool in this branch needs the mandatory questions plus
            # enough new ones to distinguish the remaining pairs.
            need = required.bit_count()+cover_cost(remaining)
            if need > n or best[need][0] == lower:
                return
            price, used = limited(root, depth, allowed, best[need][0]-1-lower)
            if price == impossible:
                return
            record(price, used)
            # Any improvement must omit a question of this witness tree.
            # Branch by the first omitted question to avoid duplicate pools.
            for j in sorted(_bits(used & ~required), key=lambda i: -penalty[i]):
                if need > n or best[need][0] <= price:
                    break
                search(allowed ^ (1 << j), required, remaining)
                required |= 1 << j
                remaining &= ~covers[j]
                need = required.bit_count()+cover_cost(remaining)

        search(full, 0, missing)
        options = tuple((tuple(self.names[i] for i in _bits(pool)), price)
                        for k, (price, pool) in enumerate(best)
                        if price < impossible and (k == 0 or price < best[k-1][0]))
        return Tradeoffs(depth, options, None if append == impossible else append)
