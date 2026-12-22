"""Minimize worst-case rereads for any shared three-way scalar comparison.

A code preserves all registered comparisons. Future thresholds are not an
input to the optimizer. Costs count records requiring a source, not fields.
"""

from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction


def _value(v):
    if type(v) not in (int, Fraction) or v <= 0:
        raise ValueError("比较值必须是正整数或精确分数")
    return Fraction(v)


def _compare(x, t):
    return (x > t) - (x < t)


def _endpoints(regions):
    return {v for r in regions for v in (r.low, r.high) if v}


@dataclass(frozen=True)
class Region:
    """Bounds of one code. Exact codes take precedence over intervals."""
    low: Fraction
    high: Fraction | None
    include_low: bool
    include_high: bool

    @property
    def exact(self):
        return self.low == self.high

    def compare(self, t):
        if self.exact:
            return _compare(self.low, t)
        if t < self.low or (t == self.low and not self.include_low):
            return 1
        if self.high is not None and (t > self.high or (t == self.high and not self.include_high)):
            return -1
        return None

    def contains(self, value):
        if self.exact:
            return self.low == value
        return self.compare(value) is None


@dataclass(frozen=True)
class Burden:
    total: int
    worst: int
    witness: Fraction | None
    separate: int


@dataclass(frozen=True)
class ThresholdBook:
    """A shared codebook. It stores neither sample identifiers nor frequencies."""
    regions: tuple[Region, ...]
    support: frozenset[Fraction] | None

    @property
    def states(self):
        return len(self.regions)

    @property
    def bits(self):
        return (self.states - 1).bit_length()

    def encode(self, value):
        x = _value(value)
        if self.support is not None and x not in self.support:
            raise ValueError("数值超出有限输入范围")
        for i, region in enumerate(self.regions):
            if region.contains(x):
                return i
        raise ValueError("没有对应的编号")

    def compare(self, code, threshold, get=None):
        """Return the sign of x - threshold. None means evidence is missing."""
        if type(code) is not int or not 0 <= code < self.states:
            raise ValueError("编号不在当前编码表中")
        t = _value(threshold)
        result = self.regions[code].compare(t)
        if result is not None or get is None:
            return result
        x = get()
        if x is None:
            return None
        if self.encode(x) != code:
            raise ValueError("读到的原始值与摘要矛盾")
        return _compare(x, t)

    def burden(self, values):
        """A shared threshold crosses at most one non-exact region."""
        counts, example = Counter(), {}
        total = 0
        for value in values:
            i = self.encode(value)
            total += 1
            if not self.regions[i].exact:
                counts[i] += 1
                example.setdefault(i, _value(value))
        if not counts:
            return Burden(total, 0, None, 0)
        i = max(counts, key=counts.get)
        return Burden(total, counts[i], example[i], sum(counts.values()))

    def collapse(self, old):
        """Map every new code back to one old code, or exhibit non-refinement."""
        if self.support != old.support:
            raise ValueError("两份编码的适用范围不同")
        samples = self.support
        if samples is None:
            cuts = [Fraction(0), *sorted(_endpoints(self.regions + old.regions))]
            samples = cuts[1:] + [(a+b)/2 for a, b in zip(cuts, cuts[1:])] + [cuts[-1]+1]
        mapping = {}
        for x in samples:
            new_code, old_code = self.encode(x), old.encode(x)
            if mapping.setdefault(new_code, old_code) != old_code:
                raise ValueError("新编号把两个旧组混在了一起")
        return tuple(mapping[i] for i in range(self.states))


def _atoms(counts, start, end, finite):
    # For unseen positive values, gaps must also receive codes. Unobserved
    # intervals have zero training weight but are not exact values.
    for v, weight in sorted(counts.items()):
        if not finite:
            yield Region(start, v, False, False), 0
        yield Region(v, v, True, True), weight
        start = v
    if not finite:
        yield Region(start, end, False, False), 0


def _plan(atoms, limit, contiguous):
    """For each remaining capacity, keep the cheapest prefix and its exceptions."""
    # An ordinary group may absorb later values, skipping isolated exact
    # points. With fixed exceptions, filling groups from the left is optimal.
    plans = {None: (0, ())}
    for i, (atom, weight) in enumerate(atoms):
        next_plans = {}

        def keep(room, count, singles):
            old = next_plans.get(room)
            if old is None or (count, len(singles), singles) < (old[0], len(old[1]), old[1]):
                next_plans[room] = count, singles

        for room, (used, singles) in plans.items():
            if atom.exact:
                keep(None if contiguous else room, used+1, singles+(i,))
            if weight <= limit:
                new = room is None or weight > room
                keep((limit if new else room) - weight, used+new, singles)
        plans = next_plans
    count, singles = min(plans.values(), key=lambda p: (p[0], len(p[1]), p[1]))
    return count, frozenset(singles)


def _groups(atoms, limit, contiguous):
    count, singles = _plan(atoms, limit, contiguous)
    regions, current, room = [], None, 0
    for i, (atom, weight) in enumerate(atoms):
        if i in singles:
            regions.append(atom)
            if contiguous:
                current = None
        elif current is None or weight > room:
            current = len(regions)
            regions.append(atom)
            room = limit - weight
        else:
            first = regions[current]
            regions[current] = Region(first.low, atom.high, first.include_low, atom.include_high)
            room -= weight
    if len(regions) != count:
        raise AssertionError("分组与最少编号数不符")
    return regions


class ThresholdSpace:
    """Positive scalar values. In finite mode the sample lists the whole domain."""

    def __init__(self, values, required=(), *, finite=False, preserve=None):
        self.values = tuple(map(_value, values))
        if not self.values or type(finite) is not bool:
            raise ValueError("需要非空样本及明确的范围约定")
        self.required = tuple(sorted(set(map(_value, required))))
        self.support = frozenset(self.values) if finite else None
        if preserve is not None and preserve.support != self.support:
            raise ValueError("要保留的旧编码适用范围不同")
        self.fixed = tuple(Region(v, v, True, True) for v in self.required
                           if not finite or v in self.support)
        counts = [Counter() for _ in range(len(self.required)+1)]
        for v in self.values:
            if v not in self.required:
                counts[bisect_left(self.required, v)][v] += 1
        if preserve is not None and not finite:
            for v in _endpoints(preserve.regions).difference(self.required):
                counts[bisect_left(self.required, v)].setdefault(v, 0)
        bounds = (Fraction(0), *self.required, None)
        gaps, runs = [], []
        for i, c in enumerate(counts):
            atoms = tuple(_atoms(c, bounds[i], bounds[i+1], finite))
            if preserve is None:
                gaps.append(atoms)
                runs.append(atoms)
                continue
            # Old endpoints have been included, so an entire open interval
            # belongs to the same old code as its interior sample.
            groups, previous = {}, None
            for atom, weight in atoms:
                x = (atom.low+atom.high)/2 if atom.high is not None else atom.low+1
                code = preserve.encode(x)
                groups.setdefault(code, []).append((atom, weight))
                if code != previous:
                    runs.append([])
                    previous = code
                runs[-1].append((atom, weight))
            gaps.extend(tuple(group) for group in groups.values())
        self.gaps = tuple(gaps)
        self.runs = tuple(tuple(group) for group in runs)

    def at_most(self, rechecks, *, contiguous=False):
        """Fewest codes with at most this many source visits at any one threshold."""
        if type(rechecks) is not int or rechecks < 0:
            raise ValueError("回查上限应为非负整数")
        parts = list(self.fixed)
        for atoms in (self.runs if contiguous else self.gaps):
            parts.extend(_groups(atoms, rechecks, contiguous))
        # An exception may lie strictly inside another region's bounds.
        parts.sort(key=lambda v: (not v.exact, v.low))
        return ThresholdBook(tuple(parts), self.support)

    def fit(self, capacity, *, contiguous=False):
        """Minimize maximum rereads, breaking ties by the number of codes."""
        if type(capacity) is not int or capacity < 1:
            raise ValueError("编号容量应为正整数")
        low, high = -1, len(self.values)
        best = self.at_most(high, contiguous=contiguous)
        if best.states > capacity:
            raise ValueError("容量不足以保留所有已登记问题")
        while high-low > 1:
            mid = (low+high)//2
            book = self.at_most(mid, contiguous=contiguous)
            if book.states <= capacity:
                high, best = mid, book
            else:
                low = mid
        return best
