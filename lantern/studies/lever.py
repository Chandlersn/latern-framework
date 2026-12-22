"""UCI Balance Scale. Keep a configuration and its mirror in the same split."""

import csv
import random

from lantern.studies.paths import DATA_DIR
from lantern.discovery import Record
from lantern.theory import Field, Schema


DATA = DATA_DIR / "balance-scale.data"
LEVER = Schema("判断天平左倾、平衡或右倾", "https://doi.org/10.24432/C5488X", {
    "左重": Field("weight_step", "left_load", "同一根理想天平"),
    "左距": Field("length_step", "left_arm", "同一根理想天平"),
    "右重": Field("weight_step", "right_load", "同一根理想天平"),
    "右距": Field("length_step", "right_arm", "同一根理想天平"),
}, {"observed": "先检验每侧的重量或与支点的距离能否单独区分倾向。",
    "moment": "载荷垂直于水平杠杆，重量和距离各有统一刻度，可在同侧计算相对力矩。",
    "order": "两侧相反且无其他外力矩。比较两侧同类量的大小顺序能否区分三种状态。"})


def lever_split():
    groups = {}
    with DATA.open(encoding="ascii", newline="") as f:
        for i, (label, *raw) in enumerate(csv.reader(f), 1):
            values = tuple(map(int, raw))
            if label not in {"L", "B", "R"} or len(values) != 4 or not all(1 <= v <= 5 for v in values):
                raise ValueError(f"第 {i} 行的天平记录格式不符")
            key = tuple(sorted((values[:2], values[2:])))
            row = Record(f"lever-{i}", dict(zip(LEVER, values)), label)
            groups.setdefault(key, []).append(row)
    parts = [[] for _ in range(5)]
    rng = random.Random(20261219)
    for size in (1, 2):
        batch = [rows for rows in groups.values() if len(rows) == size]
        rng.shuffle(batch)
        for i, rows in enumerate(batch):
            parts[i % 5].extend(rows)
    return parts[0] + parts[1] + parts[2], parts[3], parts[4]
