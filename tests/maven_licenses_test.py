"""Check Maven license evidence, inheritance, and network limits."""

from contextlib import redirect_stderr
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jsonschema import Draft202012Validator

from private.maven_licenses import evidence, load_locks
from private.maven_pom import (
    Coordinate,
    Fetcher,
    MAX_POM_BYTES,
    PomGap,
    check_url,
    interpolate,
)
from tests.maven_fixtures import licenses, lock, parent, pom, repository, scanned


PATH = "/org/example/example/1/example-1.pom"
PARENT_PATH = "/org/example/parent/1/parent-1.pom"


class MavenLicensesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        schema = json.loads(
            (
                Path(__file__).parent.parent
                / "private/maven_license_evidence.schema.json"
            ).read_text()
        )
        Draft202012Validator.check_schema(schema)
        cls.validator = Draft202012Validator(schema)

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def extract(
        self,
        routes,
        document=None,
        allow_network=True,
        artifacts=("org.example:example:1",),
    ):
        with repository(routes) as (url, requests):
            source = lock(self.root / "maven.json", url, artifacts)
            with redirect_stderr(io.StringIO()):
                result = evidence(
                    document or scanned(*artifacts), [source], allow_network
                )
            self.validator.validate(result)
            return result, requests

    def test_direct_declarations_keep_separate_entries_and_raw_fields(self):
        content = pom(
            body=(
                "<licenses><license><name> mit </name><url>https://example.org/license</url>"
                "<distribution>repo</distribution><comments>Original comment</comments></license>"
                "<license><name>Apache-2.0</name></license></licenses>"
            )
        )
        report, requests = self.extract({PATH: content})
        record = report["packages"][0]
        self.assertEqual(record["status"], "resolved")
        self.assertEqual(
            [item["spdxExpression"] for item in record["licenses"]],
            ["MIT", "Apache-2.0"],
        )
        self.assertEqual(record["declarations"][0]["raw"]["name"], " mit ")
        self.assertEqual(record["declarations"][0]["raw"]["distribution"], "repo")
        self.assertEqual(
            record["declarations"][0]["raw"]["comments"], "Original comment"
        )
        self.assertEqual(
            report["documents"][0]["sha256"], hashlib.sha256(content).hexdigest()
        )
        self.assertEqual(requests, [PATH])

    def test_parent_licenses_use_inherited_properties_and_child_overrides(self):
        report, requests = self.extract(
            {
                PATH: pom(
                    body="<properties><kind>Apache-2.0</kind></properties>",
                    parent=parent(),
                ),
                PARENT_PATH: pom(
                    "parent",
                    "<properties><kind>MIT</kind><site>https://example.org</site></properties>"
                    "<licenses><license><name>${kind}</name><url>${site}/${project.artifactId}</url>"
                    "</license></licenses>",
                ),
            }
        )
        record = report["packages"][0]
        self.assertEqual(record["status"], "resolved")
        self.assertEqual(record["licenses"][0]["spdxExpression"], "Apache-2.0")
        self.assertTrue(record["licenses"][0]["urls"][0].endswith("/example"))
        self.assertEqual(
            record["pom_chain"], ["org.example:example:1", "org.example:parent:1"]
        )
        self.assertTrue(
            record["declarations"][0]["declaring_pom"].endswith(PARENT_PATH)
        )
        self.assertEqual(requests, [PATH, PARENT_PATH])

    def test_child_declarations_override_parent_declarations(self):
        report, _ = self.extract(
            {
                PATH: pom(body=licenses("MIT"), parent=parent()),
                PARENT_PATH: pom("parent", licenses("Apache-2.0")),
            }
        )
        self.assertEqual(report["packages"][0]["licenses"][0]["value"], "MIT")

    def test_group_and_version_can_come_from_the_parent(self):
        content = (
            pom(body=licenses("MIT"), parent=parent())
            .replace(b"</parent><groupId>org.example</groupId>", b"</parent>")
            .replace(
                b"<artifactId>example</artifactId><version>1</version>",
                b"<artifactId>example</artifactId>",
            )
        )
        report, _ = self.extract({PATH: content, PARENT_PATH: pom("parent")})
        self.assertEqual(report["packages"][0]["status"], "resolved")

    def test_unknown_names_urls_and_custom_references_remain_declarations(self):
        for declaration in (
            licenses("Company terms"),
            licenses("LicenseRef-Company"),
            "<licenses><license><url>https://example.org/license</url></license></licenses>",
        ):
            with self.subTest(declaration=declaration):
                report, _ = self.extract({PATH: pom(body=declaration)})
                self.assertEqual(report["packages"][0]["status"], "resolved")
                self.assertEqual(
                    report["packages"][0]["licenses"][0]["spdxExpression"], ""
                )
                self.assertEqual(report["summary"]["with_declarations"], 1)
                self.assertEqual(report["summary"]["spdx_normalized"], 0)

    def test_unresolved_expression_keeps_partial_evidence_and_a_gap(self):
        report, _ = self.extract(
            {
                PATH: pom(
                    body=(
                        "<licenses><license><name>MIT</name><url>${unknown}</url></license></licenses>"
                    )
                )
            }
        )
        record = report["packages"][0]
        self.assertEqual(record["status"], "unresolved")
        self.assertEqual(record["licenses"][0]["value"], "MIT")
        self.assertIn("unknown", " ".join(record["diagnostics"]))
        self.assertEqual(record["declarations"][0]["raw"]["url"], "${unknown}")

    def test_missing_parent_keeps_direct_evidence_and_a_gap(self):
        report, _ = self.extract({PATH: pom(body=licenses("MIT"), parent=parent())})
        self.assertEqual(report["packages"][0]["status"], "unresolved")
        self.assertEqual(report["packages"][0]["licenses"][0]["value"], "MIT")

    def test_profile_dependent_properties_remain_unresolved(self):
        report, _ = self.extract(
            {
                PATH: pom(
                    body=(
                        "<properties><kind>MIT</kind></properties><profiles><profile><id>other</id>"
                        "<properties><kind>Apache-2.0</kind></properties></profile></profiles>"
                        + licenses("${kind}")
                    )
                )
            }
        )
        self.assertEqual(report["packages"][0]["status"], "unresolved")
        self.assertIn("profile", " ".join(report["packages"][0]["diagnostics"]))

    def test_child_properties_override_parent_profile_properties(self):
        report, _ = self.extract({
            PATH: pom(body="<properties><kind>MIT</kind></properties>", parent=parent()),
            PARENT_PATH: pom("parent", licenses("${kind}") + (
                "<profiles><profile><id>other</id><properties><kind>Apache-2.0</kind>"
                "</properties></profile></profiles>"
            )),
        })
        self.assertEqual(report["packages"][0]["status"], "resolved")
        self.assertEqual(report["packages"][0]["licenses"][0]["spdxExpression"], "MIT")

    def test_relocation_and_coordinate_mismatch_do_not_attach_licenses(self):
        for content in (
            pom("wrong", licenses("MIT")),
            pom(
                body=licenses("MIT")
                + (
                    "<distributionManagement><relocation><artifactId>other</artifactId>"
                    "</relocation></distributionManagement>"
                )
            ),
        ):
            with self.subTest(content=content):
                report, _ = self.extract({PATH: content})
                self.assertEqual(report["packages"][0]["status"], "unresolved")
                self.assertEqual(report["packages"][0]["licenses"], [])
                self.assertFalse(report["packages"][0]["declarations"][0]["usable"])

    def test_parent_cycles_and_depth_limits_produce_gaps(self):
        for limit, ancestor in ((20, "example"), (0, "other")):
            with (
                self.subTest(limit=limit),
                patch("private.maven_pom.MAX_PARENT_DEPTH", limit),
            ):
                report, _ = self.extract(
                    {
                        PATH: pom(parent=parent()),
                        PARENT_PATH: pom("parent", parent=parent(ancestor)),
                    }
                )
                self.assertEqual(report["packages"][0]["status"], "unresolved")
                self.assertIn("chain", " ".join(report["packages"][0]["diagnostics"]))

    def test_dependencies_and_pom_repositories_do_not_expand_the_inventory(self):
        report, requests = self.extract(
            {
                PATH: pom(
                    body=licenses("MIT")
                    + (
                        "<repositories><repository><url>http://127.0.0.1:1/untrusted/</url>"
                        "</repository></repositories><dependencies><dependency><groupId>other</groupId>"
                        "<artifactId>unlocked</artifactId><version>2</version></dependency></dependencies>"
                    )
                )
            }
        )
        self.assertEqual(len(report["packages"]), 1)
        self.assertEqual(requests, [PATH])

    def test_offline_mode_does_not_make_requests(self):
        report, requests = self.extract(
            {PATH: pom(body=licenses("MIT"))}, allow_network=False
        )
        self.assertEqual(requests, [])
        self.assertEqual(report["summary"]["unresolved"], 1)
        with self.assertRaisesRegex(PomGap, "disabled"):
            Fetcher(False).get("https://example.org/pom.xml")

    def test_existing_licenses_and_excluded_packages_do_not_make_requests(self):
        document = scanned()
        document["artifacts"][0]["licenses"] = [{"value": "existing"}]
        report, requests = self.extract(
            {}, document, artifacts=("org.example:example:1", "org.example:excluded:1")
        )
        self.assertEqual(requests, [])
        self.assertEqual(
            [item["status"] for item in report["packages"]],
            ["preserved", "not_scanned"],
        )

    def test_missing_malformed_and_unsafe_poms_produce_gaps(self):
        for content in (
            None,
            b"<project>",
            b"<!DOCTYPE project [<!ENTITY x SYSTEM 'file:///etc/passwd'>]>"
            + pom(body=licenses("&x;")),
        ):
            with self.subTest(content=content):
                report, _ = self.extract({PATH: content} if content else {})
                self.assertEqual(report["packages"][0]["status"], "unresolved")
                self.assertEqual(report["packages"][0]["licenses"], [])

    def test_repository_fallback_redirects_retries_and_request_cache(self):
        content = pom(body=licenses("MIT"))
        routes = {
            "/b" + PATH: (302, {"Location": "/final.pom"}, b""),
            "/final.pom": [(503, {}, b"retry"), content],
        }
        with repository(routes) as (url, requests):
            source = lock(
                self.root / "maven.json",
                url,
                repositories={
                    url + "b/": ["org.example:example"],
                    url + "a/": ["org.example:example"],
                },
            )
            fetcher = Fetcher(True)
            with patch("private.maven_pom.time.sleep"):
                report = evidence(scanned(), [source], True, fetcher)
                repeated = evidence(scanned(), [source], True, fetcher)
            self.assertEqual(report, repeated)
            self.assertEqual(
                requests,
                ["/a" + PATH, "/b" + PATH, "/final.pom", "/b" + PATH, "/final.pom"],
            )
            self.assertTrue(report["documents"][0]["final_url"].endswith("/final.pom"))

    def test_parent_requests_are_shared_between_children(self):
        other_path = PATH.replace("example/1/example-", "other/1/other-")
        report, requests = self.extract(
            {
                PATH: pom(parent=parent()),
                other_path: pom("other", parent=parent()),
                PARENT_PATH: pom("parent", licenses("MIT")),
            },
            artifacts=("org.example:example:1", "org.example:other:1"),
        )
        self.assertEqual(report["summary"]["resolved"], 2)
        self.assertEqual(requests.count(PARENT_PATH), 1)

    def test_pom_byte_limit(self):
        report, requests = self.extract({PATH: b" " * (MAX_POM_BYTES + 1)})
        self.assertEqual(requests, [PATH])
        self.assertIn("2 MiB", " ".join(report["packages"][0]["diagnostics"]))

    def test_invalid_lockfiles_and_conflicting_checksums_fail(self):
        first = lock(self.root / "first.json", "https://example.org/")
        second = self.root / "second.json"
        original = json.loads(first.read_text())
        for mutate in (
            lambda value: value.update(version="2"),
            lambda value: value["artifacts"]["org.example:example"].update(
                shasums={"jar": "b" * 64}
            ),
            lambda value: value.update(repositories={"file:///tmp/": []}),
        ):
            value = json.loads(json.dumps(original))
            mutate(value)
            second.write_text(json.dumps(value))
            with self.assertRaises(ValueError):
                load_locks([first, second])

    def test_repository_urls_and_properties_have_explicit_limits(self):
        for value in (
            "http://example.org/",
            "file:///tmp/pom.xml",
            "https://user:secret@example.org/",
            "https://example.org/?key=1",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                check_url(value)
        for value, properties in (
            ("${a}", {"a": "${b}", "b": "${a}"}),
            ("${env.LICENSE}", {}),
        ):
            with self.subTest(value=value), self.assertRaises(PomGap):
                interpolate(value, properties)
        self.assertEqual(
            Coordinate("org.example", "name", "1+2").path,
            "org/example/name/1%2B2/name-1%2B2.pom",
        )
        with self.assertRaisesRegex(PomGap, "size limit"):
            interpolate("${large}${large}", {"large": "x" * (MAX_POM_BYTES // 2 + 1)})

    def test_evidence_schema_rejects_unknown_fields(self):
        report, _ = self.extract({}, allow_network=False)
        report["schema_version"] = 1
        self.assertFalse(self.validator.is_valid(report))


if __name__ == "__main__":
    unittest.main()
