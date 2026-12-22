"""Shared deterministic fixtures for the packaged Lantern test suite."""

from dataclasses import replace

from lantern import Field, Premise, PremiseRequirement, Record, Schema
from lantern.studies.feedback_study import domain as feedback_domain
from lantern.framework import (Axis, Lantern, Observation, Operator, Principle, Rule, Task)


BASIS = Principle("unit", "测试约定", "只检查回调约定", "同一对象",
                  "结果符合测试约定", "回调返回拒绝", "tests/support.py")


def rule(output, *inputs, key=None, derive=None, verify=None):
    return Rule(key or output, inputs, output, output, BASIS,
                derive or (lambda values: sum(values.values())),
                verify or (lambda values, result: result == sum(values.values())))


def engine(*rules, keys=("a", "b", "c")):
    return Lantern([Axis(key, key) for key in keys], rules, version="v1")


def task(*goals):
    return Task("subject", goals)


def op(key, inputs, output, *, check=None):
    return Operator(key, tuple((item, "unit") for item in inputs), (output, "unit"),
                    key, BASIS, sum, check or (lambda values, result: sum(values) == result))


def slot(role, scope="object"):
    return Field("unit", role, scope)


def supplied(value, source):
    return Observation("known", value, source)


def bind(request):
    return Axis(request.field.role, request.question)


def read(_, axis):
    return supplied(1, axis.key)


def domain(fields, ops, targets=None, **options):
    return Lantern.from_types([Axis(key, key) for key in fields], fields, ops,
                              targets or {"x": slot("answer")}, version="1", **options)


def coverage(groups, goals):
    methods = [op(key + goal, (key,), goal)
               for key, group in groups.items() for goal in group]
    return domain({"a": slot("raw")}, methods, {goal: slot(goal) for goal in goals})


def table(keys="abc", goal="x"):
    return Schema(goal, "documented example",
                  {key: Field("unit", "observed_number", "sample") for key in keys},
                  {"observed": "direct readings"})


def fork():
    # Four groups. b only separates the first two, c only the last two.
    return tuple(Record(str(index),
                        {"a": index // 16, "b": (index // 8) % 2, "c": (index // 4) % 2},
                        str(index // 16 * 2 + ((index // 8) % 2
                                               if index < 16 else (index // 4) % 2)))
                 for index in range(32))


def start(schema, reader=None, facts=None):
    session = feedback_domain(schema).session(facts, reader=reader)
    outcome = session.ask(task(schema.goal))
    return session, outcome


def step(output, *inputs, key=None, basis="other", expression=None):
    return replace(rule(output, *inputs, key=key), expression=expression,
                   principle=replace(BASIS, key=basis))


PACK = Premise("full", "每箱装满", ("pack",), ("count",))
CHECK = PremiseRequirement("x", PACK)
CONFIRM = replace(CHECK, kind="confirmation")


def guarded(item, *checks):
    return replace(item, preserve=checks, origins={key: key for key in "abcduvw"})


def method(key, output="answer", basis="pack"):
    return replace(op(key, (key,), output), principle=replace(BASIS, key=basis))


def three():
    return engine(step("x", "a", key="xa", basis="pack"),
                  step("x", "b", key="xb", basis="count"),
                  step("x", "c", key="xc", basis="count"))
