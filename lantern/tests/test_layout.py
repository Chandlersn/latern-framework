"""Repository boundaries, packaged inputs, compatibility and navigation."""

from hashlib import sha256
from importlib import import_module
from importlib.util import find_spec
from pathlib import Path
import ast
import re
import unittest

from lantern._compat import MOVED
from lantern.architecture import layers_for
from lantern.studies.paths import DATA_DIR, PROTOCOLS, RESULTS, TEMPLATES


ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "lantern"


class LayoutTests(unittest.TestCase):
    def test_runtime_and_research_have_one_declared_layer(self):
        for path in PACKAGE.rglob("*.py"):
            parts = path.relative_to(ROOT).with_suffix("").parts
            if "tests" in parts or path.name == "__init__.py":
                continue
            name = ".".join(parts)
            self.assertEqual(len(layers_for(name)), 1, name)
        self.assertEqual(list(PACKAGE.glob("*_study.py")), [])
        self.assertEqual(set(PACKAGE.glob("*.md")), {PACKAGE / "README.md"})
        self.assertFalse(any(PACKAGE.glob("*.json")))

    def test_production_does_not_import_studies_examples_or_tests(self):
        paths = [*PACKAGE.glob("*.py"), *(PACKAGE / "framework").rglob("*.py"),
                 *(PACKAGE / "discrete").rglob("*.py")]
        for path in paths:
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom):
                    names = [node.module] if node.module else [item.name for item in node.names]
                elif isinstance(node, ast.Import):
                    names = [item.name for item in node.names]
                else:
                    continue
                for name in names:
                    self.assertFalse({"studies", "examples", "tests"} & set(name.split(".")), path)

    def test_old_library_paths_refer_to_the_same_classes(self):
        for old, canonical in MOVED.items():
            self.assertIs(import_module(old), import_module(canonical), old)
            self.assertEqual(layers_for(old), layers_for(canonical), old)

    def test_old_commands_resolve_to_the_canonical_files(self):
        for folder in ("studies", "studies/publishing", "examples"):
            for path in (PACKAGE / folder).glob("*.py"):
                if 'if __name__ == "__main__"' not in path.read_text(encoding="utf-8"):
                    continue
                spec = find_spec("lantern." + path.stem)
                self.assertIsNotNone(spec, path)
                self.assertEqual(Path(spec.origin).resolve(), path)

    def test_packaged_study_materials_and_frozen_protocols(self):
        self.assertTrue((DATA_DIR / "balance-scale.data").is_file())
        self.assertTrue((RESULTS / "agnes_observations.json").is_file())
        self.assertTrue((TEMPLATES / "report.template.html").is_file())
        for module, name, key in (
            ("feedback_study", "FEEDBACK", "PROTOCOL"),
            ("condition_study", "CONDITIONS", "PROTOCOL"),
            ("review_study", "REVIEW", "REVIEW_PROTOCOL"),
            ("review_study", "SPAN", "SPAN_PROTOCOL"),
            ("interaction_study", "INTERACTION", "PROTOCOL"),
            ("projection_study", "PROJECTION_STUDY", "PROTOCOL"),
            ("recursion_study", "RECURSION", "PROTOCOL"),
            ("budget_study", "BUDGET", "PROTOCOL"),
            ("budget_study", "MAJORITY", "MAJORITY_PROTOCOL"),
        ):
            data = (PROTOCOLS / (name + "_PROTOCOL.md")).read_text(encoding="utf-8")
            expected = getattr(import_module("lantern.studies." + module), key)
            self.assertEqual(sha256(data.encode()).hexdigest(), expected, name)

    def test_every_topic_is_indexed_and_local_links_resolve(self):
        docs = ROOT / "docs"
        index = (docs / "README.md").read_text(encoding="utf-8")
        pages = [ROOT / "README.md", ROOT / "dsh/README.md", *docs.rglob("*.md"),
                 *PACKAGE.rglob("*.md")]
        for page in pages:
            if docs in page.parents and page.name != "README.md":
                self.assertIn("(" + page.relative_to(docs).as_posix() + ")", index, page)
            for url in re.findall(r"\]\(([^)\n]+)\)", page.read_text(encoding="utf-8")):
                if "://" in url or url.startswith(("#", "mailto:")):
                    continue
                name, _, anchor = url.partition("#")
                target = (page.parent / name).resolve()
                self.assertTrue(target.is_relative_to(ROOT) and target.exists(), (page, url))
                if re.fullmatch(r"L\d+", anchor):
                    self.assertGreaterEqual(len(target.read_bytes().splitlines()), int(anchor[1:]), url)
