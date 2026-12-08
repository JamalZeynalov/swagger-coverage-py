"""Offline tests of how requests are recorded (no Java needed): a local HTTP server answers every call."""
import http.server
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import yaml

from swagger_coverage_py import listener, request_schema_handler
from swagger_coverage_py.listener import CoverageListener
from swagger_coverage_py.reporter import CoverageReporter
from swagger_coverage_py.results_writers import (base_schemas_manager, openapi_schemas_manager,
                                                 swagger_schemas_manager)
from swagger_coverage_py.uri import URI, coverage_output_dir


class _Handler(http.server.BaseHTTPRequestHandler):
    def _answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        status = 201 if self.command == "POST" else 200
        body = b'{"ok": true}'
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_PUT = do_DELETE = _answer

    def log_message(self, *args):
        pass


class RecordingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.host = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        # Records are written relative to the working directory
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        previous = os.getcwd()
        os.chdir(directory.name)
        self.addCleanup(os.chdir, previous)
        CoverageReporter("test", self.host).cleanup_input_files()
        self.output = Path(coverage_output_dir(self.host))

    def use(self, docs_type="openapi", version="3.0.0", docs_format="json", disabled=False):
        patches = [
            mock.patch.object(request_schema_handler, "API_DOCS_TYPE", docs_type),
            mock.patch.object(openapi_schemas_manager, "API_DOCS_TYPE", docs_type),
            mock.patch.object(swagger_schemas_manager, "API_DOCS_TYPE", docs_type),
            mock.patch.object(openapi_schemas_manager, "API_DOCS_VERSION", version),
            mock.patch.object(swagger_schemas_manager, "API_DOCS_VERSION", version),
            mock.patch.object(base_schemas_manager, "API_DOCS_FORMAT", docs_format),
            mock.patch.object(listener, "IS_DISABLED", disabled),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def call(self, method, raw_path, uri_params=None, **kwargs):
        return CoverageListener(method, self.host, raw_path, uri_params or {}, **kwargs).response

    def records(self):
        files = sorted(self.output.iterdir())
        self.assertTrue(files, "nothing was recorded")
        return files

    def only_record(self):
        files = self.records()
        self.assertEqual(len(files), 1, files)
        text = files[0].read_text(encoding="utf-8")
        return files[0].name, (yaml.safe_load(text) if files[0].suffix == ".yaml" else json.loads(text))

    @staticmethod
    def params(operation, where):
        return {p["name"]: p["x-example"] for p in operation["parameters"] if p["in"] == where}

    # ------------------------------------------------------------------ OpenAPI 3

    def test_openapi_get_with_path_query_and_header_params(self):
        self.use()
        response = self.call(
            "get", "/v2/store/order/{orderId}?expand=items", {"orderId": 42},
            params={"limit": 10}, headers={"X-Request-Id": "abc"},
        )
        self.assertEqual(response.status_code, 200)

        name, record = self.only_record()
        self.assertTrue(name.startswith("GET v2-store-order-42 ("), name)
        self.assertTrue(name.endswith(").json"), name)
        self.assertEqual(record["openapi"], "3.0.0")
        operation = record["paths"]["/v2/store/order/{orderId}"]["get"]
        self.assertEqual(self.params(operation, "path"), {"orderId": "42"})
        self.assertEqual(self.params(operation, "query"), {"limit": "10", "expand": "items"})
        self.assertEqual(self.params(operation, "header"), {"X-Request-Id": "abc"})
        self.assertEqual(list(operation["responses"]), ["200"])
        self.assertNotIn("requestBody", operation)

    def test_openapi_json_object_body(self):
        self.use()
        self.call("post", "/v2/pet", json={"name": "Rex", "age": 3, "weight": 4.5, "vaccinated": True, "tags": ["a"]})

        _, record = self.only_record()
        operation = record["paths"]["/v2/pet"]["post"]
        self.assertEqual(list(operation["responses"]), ["201"])
        content = operation["requestBody"]["content"]["application/json"]
        types = {key: value["type"] for key, value in content["schema"]["properties"].items()}
        self.assertEqual(types, {"name": "string", "age": "number", "weight": "number",
                                 "vaccinated": "boolean", "tags": "array"})
        self.assertEqual(content["example"]["name"], "Rex")

    def test_openapi_json_list_and_string_bodies(self):
        self.use()
        self.call("put", "/v2/pets", json=[1, 2])
        self.call("put", "/v2/name", json="Rex")

        schemas = {}
        for file in self.records():
            record = json.loads(file.read_text(encoding="utf-8"))
            path, operations = next(iter(record["paths"].items()))
            schemas[path] = operations["put"]["requestBody"]["content"]["application/json"]["schema"]
        self.assertEqual(schemas["/v2/pets"], {"type": "array", "items": {"type": "number"}})
        self.assertEqual(schemas["/v2/name"], {"type": "string"})

    def test_query_params_without_a_value_or_with_equals_sign(self):
        self.use()
        self.call("get", "/v2/items?flag&token=a=b")
        self.call("get", "/v2/search", params=[("tag", "x"), ("tag", "y")])
        self.call("get", "/v2/raw", params="q=1&empty")

        queries = {}
        for file in self.records():
            record = json.loads(file.read_text(encoding="utf-8"))
            path, operations = next(iter(record["paths"].items()))
            queries[path] = [(p["name"], p["x-example"]) for p in operations["get"]["parameters"] if p["in"] == "query"]
        self.assertEqual(queries, {
            "/v2/items": [("flag", ""), ("token", "a=b")],
            "/v2/search": [("tag", "x"), ("tag", "y")],
            "/v2/raw": [("q", "1"), ("empty", "")],
        })

    def test_yaml_format(self):
        self.use(docs_format="yaml")
        self.call("delete", "/v2/pet/{petId}", {"petId": 7})

        name, record = self.only_record()
        self.assertTrue(name.endswith(").yaml"), name)
        self.assertEqual(self.params(record["paths"]["/v2/pet/{petId}"]["delete"], "path"), {"petId": "7"})

    def test_disabled_recording_still_sends_the_request(self):
        self.use(disabled=True)
        response = self.call("get", "/v2/store/inventory")
        self.assertEqual(response.json(), {"ok": True})
        self.assertEqual(list(self.output.iterdir()), [])

    # ------------------------------------------------------------------ Swagger 2

    def test_swagger_get(self):
        self.use(docs_type="swagger", version="2.0")
        self.call("get", "/v2/user/{username}", {"username": "john"}, params={"full": "true"})

        _, record = self.only_record()
        self.assertEqual(record["swagger"], "2.0")
        self.assertEqual(record["host"], self.host)
        self.assertEqual(record["schemes"], ["http"])
        self.assertEqual(record["produces"], ["application/json"])
        operation = record["paths"]["/v2/user/{username}"]["get"]
        self.assertEqual(self.params(operation, "path"), {"username": "john"})
        self.assertEqual(self.params(operation, "query"), {"full": "true"})

    def test_swagger_json_body(self):
        self.use(docs_type="swagger", version="2.0")
        self.call("post", "/v2/user", json={"username": "john"})

        _, record = self.only_record()
        self.assertEqual(record["consumes"], ["application/json"])
        operation = record["paths"]["/v2/user"]["post"]
        body = [p for p in operation["parameters"] if p["in"] == "body"]
        self.assertEqual(len(body), 1)
        self.assertEqual(body[0]["schema"]["properties"]["username"]["type"], "string")


class HelpersTest(unittest.TestCase):
    def test_coverage_output_dir(self):
        self.assertEqual(coverage_output_dir("https://petstore.swagger.io"),
                         "swagger-coverage-output/petstore.swagger.io")
        self.assertEqual(coverage_output_dir("http://localhost:8080"), "swagger-coverage-output/localhost_8080")
        self.assertEqual(coverage_output_dir("http://localhost:8080/api/v1"),
                         "swagger-coverage-output/localhost_8080-api-v1")

    def test_uri(self):
        uri = URI("https://petstore.swagger.io", "/v2", "/pet/{petId}", petId=5)
        self.assertEqual(uri.formatted, "/v2/pet/5")
        self.assertEqual(uri.full, "https://petstore.swagger.io/v2/pet/5")
        self.assertEqual(uri.raw, "/pet/{petId}")
        self.assertEqual(uri.uri_params, {"petId": 5})


if __name__ == "__main__":
    unittest.main()
