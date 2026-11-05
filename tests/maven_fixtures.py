"""Provide local POM repositories for Maven enrichment tests."""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading


def pom(artifact="example", body="", group="org.example", version="1", parent=""):
    return (
        '<project xmlns="http://maven.apache.org/POM/4.0.0">'
        "<modelVersion>4.0.0</modelVersion>"
        + parent
        + "<groupId>"
        + group
        + "</groupId><artifactId>"
        + artifact
        + "</artifactId><version>"
        + version
        + "</version>"
        + body
        + "</project>"
    ).encode()


def parent(artifact="parent", version="1"):
    return (
        "<parent><groupId>org.example</groupId><artifactId>"
        + artifact
        + "</artifactId><version>"
        + version
        + "</version><relativePath>../../undeclared/pom.xml</relativePath></parent>"
    )


def licenses(*names):
    return (
        "<licenses>"
        + "".join("<license><name>" + name + "</name></license>" for name in names)
        + "</licenses>"
    )


def lock(path, repository, artifacts=("org.example:example:1",), repositories=None):
    entries = {}
    for coordinate in artifacts:
        group, artifact, version = coordinate.split(":")
        entries[group + ":" + artifact] = {
            "version": version,
            "shasums": {"jar": "a" * 64},
        }
    document = {
        "version": "3",
        "artifacts": entries,
        "repositories": repositories or {repository: sorted(entries)},
    }
    Path(path).write_text(json.dumps(document), encoding="utf-8")
    return Path(path)


def scanned(*coordinates):
    artifacts = []
    for index, coordinate in enumerate(coordinates or ("org.example:example:1",)):
        group, artifact, version = coordinate.split(":")
        artifacts.append(
            {
                "id": "package-" + str(index),
                "name": artifact,
                "version": version,
                "purl": "pkg:maven/"
                + group
                + "/"
                + artifact
                + "@"
                + version
                + "?type=jar",
                "licenses": [],
            }
        )
    return {"artifacts": artifacts, "artifactRelationships": []}


@contextmanager
def repository(routes):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            response = routes.get(self.path, (404, {}, b"missing"))
            if isinstance(response, list):
                response = response.pop(0) if len(response) > 1 else response[0]
            if isinstance(response, bytes):
                response = (200, {}, response)
            status, headers, body = response
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield "http://127.0.0.1:" + str(server.server_port) + "/", requests
    finally:
        server.shutdown()
        worker.join()
        server.server_close()
