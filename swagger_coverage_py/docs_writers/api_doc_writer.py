import json

import requests
import yaml

from swagger_coverage_py.configs import API_DOCS_FORMAT, API_DOCS_TYPE


def write_api_doc_to_file(file_path: str, api_doc_data: requests.Response):
    if API_DOCS_FORMAT == "json":
        data = api_doc_data.json()
    else:
        data = yaml.safe_load(api_doc_data.text)

    if API_DOCS_TYPE == "swagger" and not data.get("swagger"):
        data["swagger"] = "2.0"

    with open(file_path, "w") as file:
        if API_DOCS_FORMAT == "json":
            json.dump(data, file)
        else:
            yaml.safe_dump(data, file, indent=4, sort_keys=False)
