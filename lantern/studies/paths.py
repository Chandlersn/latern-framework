"""Locations shared by the reproducible studies and legacy renderers."""

from pathlib import Path


STUDIES = Path(__file__).resolve().parent
DATA_DIR = STUDIES.parent / "data"
PROTOCOLS = STUDIES / "protocols"
RESULTS = STUDIES / "results"
TEMPLATES = STUDIES / "templates"
REPOSITORY = STUDIES.parents[1]
REPORTS = REPOSITORY / "docs" / "research" / "experiments"
PAGES = REPOSITORY / "work"
