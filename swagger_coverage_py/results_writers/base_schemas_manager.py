import json
import os
import platform
import urllib

import yaml
from faker import Faker
from requests import Response

from swagger_coverage_py.configs import API_DOCS_FORMAT
from swagger_coverage_py.uri import URI, coverage_output_dir


class ApiDocsManagerBase:
    def __init__(self, uri: URI, response: Response, kwargs: dict, method: str = None):
        self._uri = uri
        self._method = method
        self._response: Response = response
        self._other_request_params = kwargs

    def _get_path_params(self) -> list:
        params_ = []
        for key, value in self._uri.uri_params.items():
            params_.append(
                {
                    "name": key,
                    "in": "path",
                    "required": False,
                    "x-example": urllib.parse.unquote(str(value)),
                }
            )
        return params_

    def _get_body_params(self):
        try:
            request_body = json.loads(self._response.request.body)
        except Exception:
            request_body = None

        if request_body:
            types = {
                "object": "object",
                "str": "string",
                "int": "number",
                "float": "number",
                "bool": "boolean",
                "list": "array",
            }
            if isinstance(request_body, dict):
                properties = {}
                for k, v in request_body.items():
                    value_type = types.get(type(v).__name__, "object")
                    if value_type == "string":
                        value = urllib.parse.unquote(str(v))
                    else:
                        value = v
                    properties[k] = {"example": value, "type": value_type}

                request_body: dict = {
                    "content": {
                        "application/json": {
                            "schema": {"type": "object", "properties": properties},
                            "example": json.loads(self._response.request.body),
                        }
                    }
                }
            elif isinstance(request_body, list):
                items_type = types.get(type(request_body[0]).__name__, "object")
                request_body: dict = {
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "array",
                                "items": {"type": items_type},
                            },
                            "example": json.loads(self._response.request.body),
                        }
                    }
                }
            else:
                request_body: dict = {
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "string",
                            },
                            "example": urllib.parse.unquote(
                                str(self._response.request.body)
                            ),
                        }
                    }
                }
        else:
            request_body = None

        return request_body

    @staticmethod
    def _split_query(query: str) -> list:
        """'a=1&flag&b=x=y' -> [('a', '1'), ('flag', ''), ('b', 'x=y')]"""
        pairs = []
        for part in query.split("&"):
            if part:
                key, _, value = part.partition("=")
                pairs.append((key, value))
        return pairs

    def _get_other_request_params(self, params_key: str, params_in: str) -> list:
        # "requests" accepts a dict, a list of pairs or a ready query string
        params_raw = self._other_request_params.get(params_key) or {}
        if isinstance(params_raw, bytes):
            params_raw = params_raw.decode()
        if isinstance(params_raw, str):
            params = self._split_query(params_raw)
        elif hasattr(params_raw, "items"):
            params = list(params_raw.items())
        else:
            params = list(params_raw)

        # A query string written right in the path ("/items?limit=5") is part of the query only
        raw = self._uri.raw.split("?", 1)
        if params_in == "query" and len(raw) > 1:
            params += self._split_query(raw[1])
        if not params:
            return []

        params_ = []
        for key, value in params:
            params_.append(
                {
                    "name": key,
                    "in": params_in,
                    "required": False,
                    "x-example": urllib.parse.unquote(str(value)),
                }
            )
        return params_

    def _get_query_params(self) -> list:
        return self._get_other_request_params(params_key="params", params_in="query")

    def _get_header_params(self) -> list:
        return self._get_other_request_params(params_key="headers", params_in="header")

    def write_schema(self):
        schema_dict = self._get_schema()
        rnd = Faker().pystr(min_chars=5, max_chars=5)
        file_name = f"{self._method.upper()} {self._uri.formatted[1::]}".replace(
            "/", "-"
        ).replace(":", "_")
        path_ = coverage_output_dir(self._uri.host)
        file_path = f"{path_}/{file_name}".split("?")[0]
        file_path = f"{file_path} ({rnd}).{API_DOCS_FORMAT}"

        try:
            with open(file_path, "w+") as file:
                if API_DOCS_FORMAT == "yaml":
                    file.write(yaml.safe_dump(schema_dict, indent=4, sort_keys=False))
                elif API_DOCS_FORMAT == "json":
                    file.write(json.dumps(schema_dict, indent=4))
                else:
                    raise Exception(
                        f"Unexpected docs format: {API_DOCS_FORMAT}. Valid formats: json, yaml"
                    )

        except FileNotFoundError as e:
            system_ = platform.system()
            abs_path = os.path.abspath(file_path)

            if system_ == "Windows" and len(abs_path) > 256:
                raise EnvironmentError(
                    f"Absolute path length is greater than 256 symbols:\n"
                    f"{abs_path}\n"
                    f"To remove this restriction you can use this guide: "
                    f"https://docs.microsoft.com/en-us/windows/win32/fileio/maximum-file-path-limitation#enable-long-paths-in-windows-10-version-1607-and-later "
                )
            else:
                raise Exception(
                    f"Cannot write to file.\n"
                    f"Path: {abs_path}\n"
                    f"Details: {e.strerror}"
                )

        return schema_dict
