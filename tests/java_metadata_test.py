"""Check Java source identities, manifest parsing, and JDK inspection."""

import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from private.java_metadata import (
    bundle_component,
    bundle_document,
    jdk_release,
    main,
    manifest_attributes,
)


PROPERTIES = """Property settings:
    java.vendor = Oracle Corporation
    java.version = 25.0.5
    java.runtime.version = 25.0.5+9-LTS
    java.version.date = 2026-10-20
    os.arch = amd64
    os.name = Linux
java version "25.0.5" LTS
"""


def write_bundle(path, manifest, payload=b"fixture"):
    with ZipFile(path, "w", compression=ZIP_STORED) as archive:
        archive.writestr(
            ZipInfo("META-INF/MANIFEST.MF", (1980, 1, 1, 0, 0, 0)),
            manifest,
        )
        archive.writestr(ZipInfo("fixture.txt", (1980, 1, 1, 0, 0, 0)), payload)
    return path


MANIFEST = (
    b"Manifest-Version: 1.0\r\n"
    b"Bundle-SymbolicName: org.example.bundle;singleton:=true\r\n"
    b"Bundle-Version: 1.2.3.v20261104-1430\r\n\r\n"
)


class ManifestTest(unittest.TestCase):
    def test_continuations_and_main_section(self):
        result = manifest_attributes(
            b"Bundle-SymbolicName: org.example.\r\n bundle\r\n"
            b"Bundle-Version: 1.2.3\r\n\r\n"
            b"Name: ignored-entry\r\nBundle-Version: 9\r\n"
        )
        self.assertEqual(result["Bundle-SymbolicName"], "org.example.bundle")
        self.assertEqual(result["Bundle-Version"], "1.2.3")
        self.assertNotIn("Name", result)

    def test_utf8_character_can_cross_a_fold(self):
        result = manifest_attributes(b"Bundle-Vendor: Example \xc3\r\n \xa9\r\n\r\n")
        self.assertEqual(result["Bundle-Vendor"], "Example \u00e9")

    def test_malformed_or_duplicate_attributes_fail(self):
        for source in (
            b" orphan\r\n",
            b"invalid\r\n",
            b"Bundle-Version: 1\r\nbundle-version: 2\r\n",
        ):
            with self.subTest(source=source):
                with self.assertRaises(ValueError):
                    manifest_attributes(source)


class BundleTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def test_declared_identity_and_original_hash(self):
        source = write_bundle(self.root / "misleading-1430.jar", MANIFEST)
        component = bundle_component(source)
        self.assertEqual(component["name"], "org.example.bundle")
        self.assertEqual(component["version"], "1.2.3.v20261104-1430")
        self.assertEqual(
            component["purl"],
            "pkg:generic/org.example.bundle@1.2.3.v20261104-1430",
        )
        self.assertEqual(
            component["hashes"],
            [
                {
                    "alg": "SHA-256",
                    "content": hashlib.sha256(source.read_bytes()).hexdigest(),
                }
            ],
        )
        self.assertIn(
            {
                "name": "java:manifest:Bundle-SymbolicName",
                "value": "org.example.bundle;singleton:=true",
            },
            component["properties"],
        )

    def test_attribute_names_are_case_insensitive(self):
        source = write_bundle(
            self.root / "bundle.jar",
            b"bundle-symbolicname: org.example.bundle\r\nBUNDLE-VERSION: 1.2.3\r\n\r\n",
        )
        self.assertEqual(bundle_component(source)["version"], "1.2.3")

    def test_invalid_or_missing_metadata_fails(self):
        manifests = (
            b"Manifest-Version: 1.0\r\n\r\n",
            b"Bundle-SymbolicName: org.example.bundle\r\n\r\n",
            b"Bundle-Version: 1.2.3\r\n\r\n",
        )
        for index, manifest in enumerate(manifests):
            source = write_bundle(self.root / f"bundle-{index}.jar", manifest)
            with self.subTest(index=index):
                with self.assertRaisesRegex(ValueError, "Bundle-Version"):
                    bundle_component(source)
        invalid = self.root / "invalid.jar"
        invalid.write_bytes(b"invalid")
        with self.assertRaisesRegex(ValueError, "invalid manifest"):
            bundle_component(invalid)

    def test_order_and_duplicate_sources_do_not_change_output(self):
        first = write_bundle(self.root / "first.jar", MANIFEST)
        second = write_bundle(
            self.root / "second.jar",
            MANIFEST.replace(b"org.example.bundle", b"org.example.other"),
        )
        self.assertEqual(
            bundle_document([first, second]),
            bundle_document([second, first, first]),
        )

    def test_conflicting_source_bytes_fail(self):
        first = write_bundle(self.root / "first.jar", MANIFEST)
        second = write_bundle(self.root / "second.jar", MANIFEST, b"changed")
        with self.assertRaisesRegex(ValueError, "Conflicting Java bundle"):
            bundle_document([first, second])

    def test_command_writes_standard_cyclonedx(self):
        source = write_bundle(self.root / "bundle.jar", MANIFEST)
        output = self.root / "nested" / "bundle.json"
        main(["bundles", "--bundle", str(source), "--output", str(output)])
        document = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(document["bomFormat"], "CycloneDX")
        self.assertEqual(document["specVersion"], "1.6")
        self.assertEqual(len(document["components"]), 1)


class JdkTest(unittest.TestCase):
    def test_properties_keep_full_runtime_version(self):
        release = jdk_release(PROPERTIES)
        self.assertIn('JAVA_RUNTIME_VERSION="25.0.5+9-LTS"', release)
        self.assertIn('IMPLEMENTOR="Oracle Corporation"', release)
        self.assertIn('IMAGE_TYPE="JDK"', release)

    def test_older_jdk_can_omit_the_release_date(self):
        release = jdk_release(
            "\n".join(
                line
                for line in PROPERTIES.splitlines()
                if "java.version.date" not in line
            )
        )
        self.assertNotIn("JAVA_VERSION_DATE", release)

    def test_missing_or_duplicate_properties_fail(self):
        for source in (
            "java version 25",
            PROPERTIES + "java.vendor = other",
            PROPERTIES.replace("Oracle Corporation", 'invalid"vendor'),
        ):
            with self.subTest(source=source):
                with self.assertRaises(ValueError):
                    jdk_release(source)

    def test_command_inspects_only_the_declared_executable(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "jdk" / "release"
            with patch("private.java_metadata.subprocess.run") as run:
                run.return_value = subprocess.CompletedProcess(
                    [], 0, stdout="", stderr=PROPERTIES
                )
                main(["jdk", "--java", "declared/bin/java", "--output", str(output)])
                self.assertEqual(
                    run.call_args.args[0],
                    ["declared/bin/java", "-XshowSettings:properties", "-version"],
                )
                self.assertIn(
                    'JAVA_VERSION="25.0.5"',
                    output.read_text(encoding="utf-8"),
                )


if __name__ == "__main__":
    unittest.main()
