"""Export declared Java bundle and JDK metadata for native Syft catalogers."""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote
from zipfile import BadZipFile, ZipFile


def manifest_attributes(data):
    """Read the main manifest section and unfold continuation lines."""
    unfolded = []
    for line in data.replace(b"\r\n", b"\n").replace(b"\r", b"\n").split(b"\n"):
        if not line:
            break
        if line.startswith(b" "):
            if not unfolded:
                raise ValueError("A manifest continuation has no attribute.")
            unfolded[-1].extend(line[1:])
            continue
        unfolded.append(bytearray(line))
    attributes = {}
    names = {}
    for raw in unfolded:
        line = raw.decode("utf-8")
        key, separator, value = line.partition(": ")
        if not separator or not key:
            raise ValueError("The manifest attribute is invalid: " + line)
        if key.casefold() in names:
            raise ValueError("The manifest attribute is duplicated: " + key)
        names[key.casefold()] = key
        attributes[key] = value
    return attributes


def bundle_component(path):
    """Read the declared bundle identity and hash the original JAR bytes."""
    path = Path(path)
    try:
        with ZipFile(path) as archive:
            attributes = manifest_attributes(archive.read("META-INF/MANIFEST.MF"))
    except (BadZipFile, KeyError, UnicodeError, ValueError) as error:
        raise ValueError(
            f"The Java bundle has an invalid manifest: {path}: {error}"
        ) from error
    normalized = {key.casefold(): value for key, value in attributes.items()}
    name = normalized.get("bundle-symbolicname", "").split(";", 1)[0].strip()
    version = normalized.get("bundle-version", "").strip()
    if not name or not version:
        raise ValueError(
            f"The Java bundle requires Bundle-SymbolicName and Bundle-Version: {path}"
        )
    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    return {
        "type": "library",
        "name": name,
        "version": version,
        "purl": f"pkg:generic/{quote(name, safe='')}@{quote(version, safe='')}",
        "hashes": [{"alg": "SHA-256", "content": digest}],
        "properties": [
            {"name": "java:manifest:" + key, "value": value}
            for key, value in sorted(attributes.items())
        ],
    }


def bundle_document(paths):
    """Keep each bundle identity and reject conflicting archive contents."""
    components = {}
    for path in paths:
        component = bundle_component(path)
        identity = component["purl"]
        if identity in components and components[identity] != component:
            raise ValueError("Conflicting Java bundle contents: " + identity)
        components[identity] = component
    return {
        "$schema": "http://cyclonedx.org/schema/bom-1.6.schema.json",
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "version": 1,
        "components": [components[identity] for identity in sorted(components)],
    }


JDK_PROPERTIES = {
    "IMPLEMENTOR": "java.vendor",
    "JAVA_VERSION": "java.version",
    "JAVA_RUNTIME_VERSION": "java.runtime.version",
    "JAVA_VERSION_DATE": "java.version.date",
    "OS_ARCH": "os.arch",
    "OS_NAME": "os.name",
}


def jdk_release(properties):
    """Export JVM properties without a Java source launcher or compiler."""
    values = {}
    for line in properties.splitlines():
        key, separator, value = line.strip().partition(" = ")
        if not separator or key not in JDK_PROPERTIES.values():
            continue
        if key in values:
            raise ValueError("The JDK property is duplicated: " + key)
        if not value or any(char in value for char in ('"', "\\", "\r", "\n")):
            raise ValueError("The JDK property cannot use release syntax: " + key)
        values[key] = value
    missing = [
        key
        for key in JDK_PROPERTIES.values()
        if key != "java.version.date" and key not in values
    ]
    if missing:
        raise ValueError("The JDK properties are missing: " + ", ".join(missing))
    lines = [
        f'{name}="{values[key]}"'
        for name, key in JDK_PROPERTIES.items()
        if key in values
    ]
    lines.append('IMAGE_TYPE="JDK"')
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    bundles = commands.add_parser("bundles")
    bundles.add_argument("--bundle", action="append", required=True)
    bundles.add_argument("--output", type=Path, required=True)
    jdk = commands.add_parser("jdk")
    jdk.add_argument("--java", required=True)
    jdk.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "bundles":
        result = (
            json.dumps(
                bundle_document(args.bundle),
                ensure_ascii=True,
                sort_keys=True,
                indent=2,
            )
            + "\n"
        )
    else:
        process = subprocess.run(
            [args.java, "-XshowSettings:properties", "-version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
            timeout=30,
        )
        result = jdk_release(process.stdout + "\n" + process.stderr)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(result, encoding="utf-8")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print("rules_sbom: " + str(error), file=sys.stderr)
        sys.exit(1)
