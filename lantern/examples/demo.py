"""Run with python -m lantern.demo from the parent directory."""

from collections import Counter, defaultdict
from itertools import combinations, product

from lantern.core import Axis, Case, Space


AXES = (
    Axis("issuer", "票面约定由谁单独负责结算？"),
    Axis("shop", "面馆今天能正常结算吗？"),
    Axis("guild", "商户联盟今天能正常结算吗？"),
    Axis("medium", "票据的载体是什么？"),
)
EXPIRY = Axis("valid", "票据仍在有效期内吗？")


def market(rule="指定方", *, expiry=False, visible=False):
    """Deliberately artificial rules, equally weighted, fully enumerated."""
    if rule not in ("指定方", "只看面馆", "双方都要"):
        raise ValueError(rule)
    if visible and not expiry:
        raise ValueError("没有设置有效期")
    axes = AXES + ((EXPIRY,) if visible else ())
    rows = []
    for issuer, shop, guild, medium, valid in product(
        ("面馆", "商户联盟"), ("能", "不能"), ("能", "不能"),
        ("纸票", "电子票"), ("是", "否") if expiry else ("是",)
    ):
        ok = {
            "指定方": (shop if issuer == "面馆" else guild) == "能",
            "只看面馆": shop == "能",
            "双方都要": shop == guild == "能",
        }[rule] and valid == "是"
        facts = dict(issuer=issuer, shop=shop, guild=guild, medium=medium)
        if visible:
            facts["valid"] = valid
        rows.append(Case(facts, "收" if ok else "不收"))
    return axes, rows


def fixed_best(axes, rows, budget):
    """Exact best non-adaptive feature subset for this known distribution."""
    best = (-1, ())
    for size in range(len(axes) + 1):
        for group in combinations(axes, size):
            if sum(a.cost for a in group) > budget:
                continue
            joint = defaultdict(Counter)
            for row in rows:
                key = tuple(row.values[a.key] for a in group)
                joint[key][row.label] += row.weight
            correct = sum(max(counts.values()) for counts in joint.values())
            if correct > best[0]:
                best = (correct, tuple(a.key for a in group))
    return best


def evaluate(space, rows, budget, horizon=None):
    # Only this evaluator sees each full test row. The planner observes one field
    # per query. Forced choice is scored separately from unanimous conclusions.
    correct = decided = spend = 0
    for row in rows:
        plan, answers = space.run(lambda axis: row.values[axis.key], budget, horizon=horizon)
        spend += row.weight * sum(space.axes[k].cost for k in answers)
        if plan.votes:
            prediction = min(plan.votes, key=lambda k: (-plan.votes[k], k))
            correct += row.weight * (prediction == row.label)
        decided += row.weight * (plan.conclusion is not None)
    return correct, decided, spend


def main():
    axes, rows = market()
    space = Space(axes, rows)
    print("面票实验 · 等权枚举 16 种情形 · 指标为强制二选一时答对的数量")
    print("预算    最佳固定    只看一步    自适应前瞻    前瞻平均用量")
    for b in range(5):
        fixed, _ = fixed_best(axes, rows, b)
        greedy, _, _ = evaluate(space, rows, b, horizon=1)
        score, _, spend = evaluate(space, rows, b)
        print(f"  {b}      {fixed:2}/16       {greedy:2}/16        {score:2}/16         {spend / 16:.2f}")
    print()
    print("第一问的实际作用")
    for name in space.options["issuer"]:
        d = space.decide({"issuer": name}, 1)
        print(f"  指定方为{name}，当前误判率 {d.risk_now:.0%}，下一问为「{d.next_axis.question}」")
    print()
    print("对照实验 · 每次至多两问")
    for rule in ("只看面馆", "双方都要"):
        ax, cases = market(rule)
        print(f"  {rule}，最佳固定答对 {fixed_best(ax, cases, 2)[0]}/16，"
              f"自适应答对 {evaluate(Space(ax, cases), cases, 2)[0]}/16")
    print()
    print("未观测到期条件的影响 · 两组都用同样的 32 种情形，每次至多三问")
    for visible in (False, True):
        ax, cases = market(expiry=True, visible=visible)
        model = Space(ax, cases)
        correct, _, _ = evaluate(model, cases, 3)
        collisions = list(model.collisions())
        limit = sum(c.minimum_errors for c in collisions)
        print(f"  可问有效期={visible}，强制判断答对 {correct}/32，"
              f"同投影异结论共 {len(collisions)} 组，给足预算仍至少错 {limit} 次")


if __name__ == "__main__":
    main()
