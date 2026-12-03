def coverage_output_dir(host: str) -> str:
    _, url = host.split("://", 1)
    authority, separator, path = url.partition("/")
    subdir = (authority.replace(":", "_") + separator + path).replace("/", "-")
    return f"swagger-coverage-output/{subdir}"


class URI:
    def __init__(self, host: str, base_path, unformatted_path: str, **uri_params):
        self.host = host
        self.formatted = base_path + unformatted_path.format(**uri_params)
        self.full = f"{self.host}{self.formatted}"
        self.raw = unformatted_path
        self.uri_params: dict = uri_params
