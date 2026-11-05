"""Check native SBOM formats through the production Maven enrichment pipeline."""

import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

from jsonschema import Draft202012Validator

from tests.maven_fixtures import licenses, lock, parent, pom, repository


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def inventory(document):
    artifacts = deepcopy(document["artifacts"])
    for artifact in artifacts:
        artifact.pop("licenses", None)
    return artifacts, document["artifactRelationships"]


def run_scan(args, root, url, online=True, cargo=True, existing=False):
    root.mkdir()
    config = root / "config.json"
    config.write_text("{}")
    source = lock(
        root / "maven.json", url, ("org.example:example:1", "org.example:other:1")
    )
    (root / "jq").symlink_to(args.jq.resolve())
    for name, path in (
        ("cargo.jq", args.cargo_filter),
        ("maven.jq", args.maven_filter),
        ("cargo.json", args.cargo_metadata),
        ("Cargo.lock", args.cargo_lock),
    ):
        (root / name).symlink_to(path.resolve())
    helper = root / "helper"
    helper.write_text(
        "#!/bin/bash\nexec " + shlex.quote(str(args.helper.absolute())) + ' "$@"\n'
    )
    helper.chmod(0o755)
    syft = root / "syft"
    syft.write_text(
        "#!/bin/bash\nset -euo pipefail\n"
        + shlex.quote(str(args.syft.resolve()))
        + ' "$@"\n'
        "if [[ $1 == scan ]]; then\n"
        '  for argument in "$@"; do\n'
        "    if [[ $argument == syft-json=* ]]; then\n"
        '      cp "${argument#*=}" ' + shlex.quote(str(root / "baseline.json")) + "\n"
        "    fi\n  done\nfi\n"
    )
    syft.chmod(0o755)
    inputs = []
    for index, source_pom in enumerate(args.pom):
        target = root / ("input-" + str(index) + ".pom")
        content = source_pom.read_text(encoding="utf-8")
        if existing and "<artifactId>example</artifactId>" in content:
            content = content.replace(
                "</project>", licenses("BSD-3-Clause") + "</project>"
            )
        target.write_text(content, encoding="utf-8")
        inputs.extend([target.name, "main/java/" + str(index) + "/pom.xml"])
    if cargo:
        inputs.extend(["Cargo.lock", "main/Cargo.lock"])
    formats = ["syft-json", "cyclonedx-json", "spdx-json@3.0", "spdx-json@2.3"]
    command = [
        "bash",
        str(args.runner.absolute()),
        "syft",
        config.name,
        str(online).lower(),
        "1" if cargo else "0",
        "1",
        "jq",
        "cargo.jq" if cargo else "",
        "maven.jq",
    ]
    if cargo:
        command.append("cargo.json")
    command.extend(
        [helper.name, "evidence.json", source.name, str(len(inputs) // 2), *inputs]
    )
    for format in formats:
        command.extend([format, format + ".json"])
    env = dict(os.environ)
    env.update(json.loads(args.env))
    env["RUNFILES_DIR"] = os.environ["TEST_SRCDIR"]
    result = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True)
    if result.returncode:
        raise AssertionError(result.stdout + result.stderr)
    documents = {format: read(root / (format + ".json")) for format in formats}
    baseline = read(root / "baseline.json")
    assert inventory(baseline) == inventory(documents["syft-json"])
    by_id = {item["id"]: item for item in documents["syft-json"]["artifacts"]}
    for artifact in baseline["artifacts"]:
        if artifact["licenses"]:
            assert artifact["licenses"] == by_id[artifact["id"]]["licenses"]
    report = read(root / "evidence.json")
    Draft202012Validator(read(args.schema)).validate(report)
    return documents, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (
        "syft",
        "jq",
        "helper",
        "runner",
        "cargo-filter",
        "maven-filter",
        "cargo-metadata",
        "cargo-lock",
        "schema",
    ):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--pom", type=Path, action="append", required=True)
    parser.add_argument("--env", required=True)
    args = parser.parse_args()
    routes = {
        "/org/example/example/1/example-1.pom": pom(body=licenses("MIT", "Apache-2.0")),
        "/org/example/other/1/other-1.pom": pom("other", parent=parent()),
        "/org/example/parent/1/parent-1.pom": pom("parent", licenses("Company terms")),
    }
    with (
        tempfile.TemporaryDirectory() as temporary,
        repository(routes) as (url, requests),
    ):
        root = Path(temporary)
        documents, report = run_scan(args, root / "online", url)
        assert report["summary"]["resolved"] == 2
        assert report["summary"]["spdx_normalized"] == 1
        assert len(requests) == 3
        artifacts = documents["syft-json"]["artifacts"]
        maven = {
            item["name"]: item
            for item in artifacts
            if item.get("purl", "").startswith("pkg:maven/")
        }
        assert {item["spdxExpression"] for item in maven["example"]["licenses"]} == {
            "MIT",
            "Apache-2.0",
        }
        assert maven["other"]["licenses"][0]["value"] == "Company terms"
        cargo = [item for item in artifacts if item["name"] == "fixture-dep"]
        assert cargo[0]["licenses"][0]["spdxExpression"] == "MIT OR Apache-2.0"
        cdx = {
            item["name"]: item
            for item in documents["cyclonedx-json"]["components"]
            if item.get("purl", "").startswith("pkg:maven/")
        }
        assert {item["license"]["id"] for item in cdx["example"]["licenses"]} == {
            "MIT",
            "Apache-2.0",
        }
        assert cdx["other"]["licenses"][0]["license"]["name"] == "Company terms"
        spdx = documents["spdx-json@3.0"]["@graph"]
        assert any(item.get("name") == "Company terms" for item in spdx)
        assert not any(
            item.get("type") == "expandedlicensing_ConjunctiveLicenseSet"
            for item in spdx
        )
        assert report["packages"][0]["export_diagnostics"]
        spdx2 = {
            item["name"]: item
            for item in documents["spdx-json@2.3"]["packages"]
            if any(
                reference.get("referenceLocator", "").startswith("pkg:maven/")
                for reference in item.get("externalRefs", [])
            )
        }
        assert spdx2["example"]["licenseDeclared"] == "NOASSERTION"
        offline, offline_report = run_scan(args, root / "offline", url, online=False)
        assert len(requests) == 3
        assert offline_report["summary"]["unresolved"] == 2
        assert offline_report["documents"] == []
        assert all(
            not item["licenses"]
            for item in offline["syft-json"]["artifacts"]
            if item.get("purl", "").startswith("pkg:maven/")
        )
        _, repeated = run_scan(args, root / "repeated", url, cargo=False)
        assert report == repeated
        _, preserved = run_scan(args, root / "preserved", url, existing=True)
        assert preserved["packages"][0]["status"] == "preserved"
        assert preserved["packages"][0]["existing_license_count"] == 1
        assert len(requests) == 8
    print(
        "Maven enrichment preserves inventory, existing licenses, and native output conversion."
    )


if __name__ == "__main__":
    main()
