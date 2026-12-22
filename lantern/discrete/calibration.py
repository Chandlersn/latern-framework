"""Test a stated family of constant offsets on an ideal lever."""

from dataclasses import dataclass

from ..core import Axis, Case, Space
from ..theory import Principle


OFFSET = Principle(
    "offset", "静力学与仪器校准",
    "绕支点的合力矩包含左右载荷的力矩和额外外力矩。以向左为正。",
    "人工压力测试。水平杠杆，统一刻度，额外力矩恒定且为整数，观测无噪声。",
    "若原有力矩差与额外力矩恰好抵消，改变砝码与距离的组合后仍应平衡。",
    "若专门设置的抵消试验仍有倾斜，撤回当前判断。重新检查范围、恒定性与读数。",
    "https://openstax.org/books/university-physics-volume-1/pages/12-1-conditions-for-static-equilibrium")

OFFSETS = (-2, -1, 0, 1, 2)
Placement = tuple[int, int, int, int]


def tilt(point, offset):
    """Conditional prediction, never an observation of a real apparatus."""
    a, x, b, y = point
    net = a*x - b*y + offset
    return "L" if net > 0 else "R" if net < 0 else "B"


def alternatives(point, offsets=OFFSETS):
    labels = {}
    for offset in offsets:
        labels.setdefault(tilt(point, offset), []).append(offset)
    return labels


@dataclass(frozen=True)
class Probe:
    purpose: str
    point: Placement
    before: tuple[int, ...]
    observed: str | None
    after: tuple[int, ...]


@dataclass(frozen=True)
class Calibration:
    status: str
    trace: tuple[Probe, ...]

    @property
    def estimate(self):
        if self.status == "verified":
            return self.trace[-1].after[0]
        return None


class Calibrator:
    """Plan reference measurements. The callback alone supplies their outcomes."""

    def __init__(self):
        self.settings = {str(d): (3+d, 1, 3, 1) for d in OFFSETS}
        axes = [Axis(k, f"施加相对力矩差 {k} 后天平怎样倾斜？") for k in self.settings]
        cases = [Case({k: tilt(point, offset) for k, point in self.settings.items()}, str(offset))
                 for offset in OFFSETS]
        self.space = Space(axes, cases)

    def run(self, observe, *, first=None, budget=6):
        """Use another physical arrangement for the final cancellation check."""
        if first is not None and (type(first) is not int or first not in OFFSETS):
            raise ValueError("首个校准试验应在已登记的相对力矩差内")
        if type(budget) is not int or budget < 0:
            raise ValueError("校准次数应为非负整数")
        seen, trace, remaining = {}, [], OFFSETS
        for _ in range(budget):
            verify = len(remaining) == 1
            if verify:
                # Change distances instead of weights. Under this hypothesis
                # the new arrangement must balance, even beyond the fit probes.
                point = (1, 3-remaining[0], 1, 3)
            else:
                step = self.space.decide(seen, len(self.settings)-len(seen))
                key = str(first) if first is not None and not trace else step.next_axis.key
                point = self.settings[key]
            outcome = observe(point)
            if outcome not in ("L", "B", "R", None):
                raise ValueError("校准结果应为 L、B、R 或未知")
            after = remaining if outcome is None else tuple(
                b for b in remaining if tilt(point, b) == outcome)
            trace.append(Probe("verify" if verify else "identify", point, remaining, outcome, after))
            if outcome is None:
                return Calibration("unknown", tuple(trace))
            if not after:
                return Calibration("conflict", tuple(trace))
            if verify:
                return Calibration("verified", tuple(trace))
            seen[key] = outcome
            remaining = after
        return Calibration("budget", tuple(trace))
