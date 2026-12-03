"""Offline integration tests for the Java analyzer shipped by the adapter."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from swagger_coverage_py.reporter import CoverageReporter


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "exclusions"
REFRESH = "/auth/user/refresh"
EXACT = "^/auth/user/refresh$"


class ReportExclusionsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.spec = json.loads((EXAMPLE / "swagger-doc-refresh.json").read_text(encoding="utf-8"))
        self.config = json.loads((EXAMPLE / "swagger-coverage-config-refresh.json").read_text(encoding="utf-8"))
        self.inputs = self.root / "records"
        shutil.copytree(EXAMPLE / "swagger-coverage-output/localhost_8080", self.inputs)
        self.reporter = CoverageReporter("refresh", "http://localhost:8080")
        self.reporter.output_dir = str(self.inputs)
        self.reporter.swagger_doc_file = str(self.root / "spec.json")
        self.reporter.swagger_coverage_config = str(self.root / "config.json")
        self.config["writers"] = {"json": {"filename": str(self.root / "result.json")}}

    def generate(self):
        config_path = Path(self.reporter.swagger_coverage_config)
        config = json.dumps(self.config)
        config_path.write_text(config)
        Path(self.reporter.swagger_doc_file).write_text(json.dumps(self.spec))
        self.reporter.generate_report()
        self.assertEqual(config_path.read_text(encoding="utf-8"), config)
        return json.loads((self.root / "result.json").read_text(encoding="utf-8"))

    def add_call(self, method, path):
        data = json.loads((self.inputs / "call-1.json").read_text(encoding="utf-8"))
        operation = data["paths"][REFRESH]["post"]
        data["paths"] = {path: {method: operation}}
        (self.inputs / (method + ".json")).write_text(json.dumps(data))

    def test_condition_exclusions(self):
        result = self.generate()
        op = result["operations"][REFRESH + " POST"]
        self.assertEqual((op["coveredConditionCount"], op["allConditionCount"], op["processCount"]), (3, 5, 2))
        self.assertEqual(result["conditionCounter"]["all"], 5)
        self.assertTrue({"HTTP status 400", "not empty body request"}.isdisjoint(c["name"] for c in op["conditions"]))

    def test_path_and_method_exclusions(self):
        self.spec["paths"][REFRESH]["get"] = {"responses": {"202": {"description": "Accepted"}}}
        self.add_call("get", REFRESH)
        self.add_call("delete", REFRESH)
        self.add_call("patch", "/unrelated")
        self.config["exclusions"] = [{"path": EXACT}]
        result = self.generate()
        self.assertFalse(result["operations"])
        self.assertFalse(result["flatOperations"])
        self.assertEqual(set(result["missed"]), {"/unrelated PATCH"})
        self.assertEqual(result["conditionCounter"]["all"], 0)
        self.config["exclusions"][0]["method"] = "POST"
        result = self.generate()
        self.assertEqual(set(result["operations"]), {REFRESH + " GET"})
        self.assertIn(REFRESH + " DELETE", result["missed"])

    def test_legacy_paths_are_literal_and_combine_with_new_rules(self):
        template = "/api.v1/{id}"
        self.spec["paths"][template] = self.spec["paths"][REFRESH]
        self.spec["paths"]["/apiXv1/{id}"] = self.spec["paths"][REFRESH]
        self.add_call("delete", "/api.v1/123")
        self.config["rules"]["paths"] = {"enable": True, "ignore": [template]}
        result = self.generate()
        self.assertNotIn(template + " POST", result["operations"])
        self.assertFalse(result["missed"])
        self.assertIn("/apiXv1/{id} POST", result["operations"])
        self.assertEqual(result["operations"][REFRESH + " POST"]["allConditionCount"], 5)
        for enable in [False, None]:
            self.config["rules"]["paths"] = {"ignore": [template]}
            if enable is not None:
                self.config["rules"]["paths"]["enable"] = enable
            self.assertIn(template + " POST", self.generate()["operations"])

    def test_invalid_or_empty_exclusion_is_rejected(self):
        for rule in [{}, {"path": "["}, {"condition": ""}]:
            with self.subTest(rule=rule):
                self.config["exclusions"] = [rule]
                with self.assertRaises(subprocess.CalledProcessError):
                    self.generate()
