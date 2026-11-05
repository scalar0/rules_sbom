"""Extract Maven license evidence without changing the locked package inventory."""

import argparse
import json
from pathlib import Path
import sys
from urllib.parse import unquote

from packaging.licenses import InvalidLicenseExpression, canonicalize_license_expression

from private.maven_pom import Coordinate, Fetcher, PomGap, Resolver, check_url


def load_locks(paths):
    packages, repositories = {}, set()
    for path in sorted(set(map(str, paths))):
        document = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(document, dict) or str(document.get("version")) != "3":
            raise ValueError(
                "Use a rules_jvm_external Maven lockfile with version 3: " + path
            )
        artifacts = document.get("artifacts")
        sources = document.get("repositories")
        if not isinstance(artifacts, dict) or not isinstance(sources, dict):
            raise ValueError(
                "The Maven lockfile must contain artifacts and repositories maps: "
                + path
            )
        candidates = {name: set() for name in artifacts}
        for repository, names in sources.items():
            check_url(repository)
            if not isinstance(names, list) or any(
                not isinstance(name, str) for name in names
            ):
                raise ValueError(
                    "Each Maven repository must list artifact names: " + path
                )
            repository = repository.rstrip("/") + "/"
            repositories.add(repository)
            for name in names:
                if name in candidates:
                    candidates[name].add(repository)
        for name, artifact in artifacts.items():
            if (
                not isinstance(name, str)
                or len(name.split(":")) != 2
                or not isinstance(artifact, dict)
            ):
                raise ValueError(
                    "Use group:artifact keys in the Maven lockfile: " + path
                )
            coordinate = Coordinate(*name.split(":"), artifact.get("version"))
            checksums = artifact.get("shasums")
            if not isinstance(checksums, dict) or any(
                not isinstance(key, str)
                or (
                    value is not None
                    and (
                        not isinstance(value, str)
                        or len(value) != 64
                        or any(char not in "0123456789abcdefABCDEF" for char in value)
                    )
                )
                for key, value in checksums.items()
            ):
                raise ValueError(
                    "The Maven lockfile has invalid artifact checksums: "
                    + coordinate.gav
                )
            current = packages.setdefault(
                coordinate, {"checksums": {}, "repositories": set()}
            )
            for key, checksum in checksums.items():
                if (
                    key in current["checksums"]
                    and current["checksums"][key] != checksum
                ):
                    raise ValueError(
                        "Conflicting Maven lock checksums: "
                        + coordinate.gav
                        + " ("
                        + key
                        + ")"
                    )
                current["checksums"][key] = checksum
            current["repositories"].update(candidates[name])
    return packages, repositories


def _coordinate_from_purl(value):
    if not isinstance(value, str) or not value.startswith("pkg:maven/"):
        return None
    value = value.split("?", 1)[0].split("#", 1)[0].removeprefix("pkg:maven/")
    try:
        path, version = value.rsplit("@", 1)
        group, artifact = path.split("/")
        return Coordinate(unquote(group), unquote(artifact), unquote(version))
    except ValueError:
        return None


def _native_license(declaration):
    if not declaration["usable"]:
        return None
    fields = declaration["resolved"]
    value = fields["name"] or fields["url"]
    if not value:
        return None
    expression = ""
    try:
        candidate = canonicalize_license_expression(value)
        if "LicenseRef-" not in candidate:
            expression = candidate
    except InvalidLicenseExpression:
        pass
    urls = list(
        dict.fromkeys(filter(None, [fields["url"], declaration["evidence_url"]]))
    )
    return {
        "value": value,
        "spdxExpression": expression,
        "type": "declared",
        "urls": urls,
        "locations": [],
    }


def evidence(document, locks, allow_network=False, fetcher=None, spdx_output=False):
    packages, repositories = load_locks(locks)
    artifacts = document.get("artifacts")
    if not isinstance(artifacts, list):
        raise ValueError(
            "Maven enrichment requires a native Syft JSON artifacts array."
        )
    scanned = {}
    seen_ids = set()
    for artifact in artifacts:
        coordinate = _coordinate_from_purl(artifact.get("purl"))
        if coordinate not in packages:
            continue
        identity = artifact.get("id")
        if not isinstance(identity, str) or not identity or identity in seen_ids:
            raise ValueError("Each scanned Maven package must have one unique Syft ID.")
        seen_ids.add(identity)
        scanned.setdefault(coordinate, []).append(artifact)
    resolver = Resolver(fetcher or Fetcher(allow_network), repositories)
    records = []
    for coordinate, source in sorted(packages.items()):
        matches = scanned.get(coordinate, [])
        record = {
            "coordinate": coordinate.gav,
            "purl": coordinate.purl,
            "package_ids": sorted(item["id"] for item in matches),
            "unlicensed_package_ids": sorted(
                item["id"] for item in matches if not item.get("licenses")
            ),
            "repositories": sorted(source["repositories"]),
            "status": "unresolved",
            "diagnostics": [],
            "export_diagnostics": [],
            "licenses": [],
            "declarations": [],
            "pom_chain": [],
            "existing_license_count": sum(
                len(item.get("licenses") or []) for item in matches
            ),
        }
        if not matches:
            record["status"] = "not_scanned"
            record["diagnostics"].append(
                "The locked package does not appear in the scanned inventory."
            )
        elif all(item.get("licenses") for item in matches):
            record["status"] = "preserved"
        elif not allow_network:
            record["diagnostics"].append(
                "Network access is disabled. No POM request occurred."
            )
        else:
            try:
                declarations, chain, diagnostics = resolver.declarations(
                    coordinate, source["repositories"]
                )
                record["declarations"] = declarations
                record["pom_chain"] = chain
                record["diagnostics"] = diagnostics
                record["licenses"] = [
                    license
                    for declaration in declarations
                    if (license := _native_license(declaration))
                ]
                if record["licenses"] and not diagnostics:
                    record["status"] = "resolved"
                elif not record["licenses"] and not diagnostics:
                    record["diagnostics"].append(
                        "The license declarations contain no usable name or URL."
                    )
            except (PomGap, RecursionError) as error:
                record["diagnostics"].append(str(error))
        if record["status"] == "unresolved":
            print(
                "Unresolved Maven license "
                + coordinate.gav
                + ": "
                + " | ".join(record["diagnostics"]),
                file=sys.stderr,
            )
        if spdx_output and len(record["licenses"]) > 1:
            message = "SPDX exports leave the package license unspecified because separate POM licenses do not define AND or OR."
            record["export_diagnostics"].append(message)
            print(
                "Maven license export gap " + coordinate.gav + ": " + message,
                file=sys.stderr,
            )
        records.append(record)
    summary = {
        status: sum(record["status"] == status for record in records)
        for status in (
            "resolved",
            "unresolved",
            "preserved",
            "not_scanned",
        )
    }
    summary.update(
        {
            "locked": len(records),
            "with_declarations": sum(bool(record["licenses"]) for record in records),
            "spdx_normalized": sum(
                bool(record["licenses"])
                and all(license["spdxExpression"] for license in record["licenses"])
                for record in records
            ),
        }
    )
    return {
        "packages": records,
        "documents": [resolver.documents[key] for key in sorted(resolver.documents)],
        "summary": summary,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sbom", type=Path, required=True)
    parser.add_argument("--lock", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--allow-network", action="store_true")
    parser.add_argument("--spdx-output", action="store_true")
    args = parser.parse_args(argv)
    try:
        document = json.loads(args.sbom.read_text(encoding="utf-8"))
        result = evidence(
            document, args.lock, args.allow_network, spdx_output=args.spdx_output
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    except (OSError, ValueError) as error:
        parser.exit(1, str(error) + "\n")


if __name__ == "__main__":
    main()
