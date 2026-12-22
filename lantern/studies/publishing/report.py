"""Generate the offline, inspectable companion to the two experiment logs."""

import json
from lantern.studies.paths import PAGES, RESULTS, TEMPLATES


def render():
    raw = json.loads((RESULTS / "reserve_results.json").read_text(encoding="utf-8"))
    view = {}
    for name, section in raw.items():
        rows = [case for part in section.get("folds", [section]) for case in part["checks"]]
        assert len(rows) == section["changes"]["extra"] + section["reopen_changes"]["extra"]
        view[name] = {"scores": section["scores"], "rows": rows}
    payload = json.dumps(view, ensure_ascii=False).replace("<", r"\u003c")
    return (TEMPLATES / "report.template.html").read_text(encoding="utf-8").replace(
        "<!--STUDY-->", payload)


if __name__ == "__main__":
    target = PAGES / "lantern-study.html"
    target.parent.mkdir(exist_ok=True)
    target.write_text(render(), encoding="utf-8")
    print(target)
