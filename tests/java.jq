first(.[] | select(has("artifacts"))) as $syft |
first(.[] | select(has("@graph"))) as $spdx |
first(.[] | select(has("components") and (.components | length) == 2)) as $bundles |
first(.[] | select(has("components") and (.components | length) > 2)) as $cdx |
[
  "pkg:maven/org.example/first@1.2.3",
  "pkg:maven/org.example/second@4.5.6",
  "pkg:generic/org.example.bundle@1.2.3.v20261104-1430",
  "pkg:generic/org.example.other@3.4.5",
  "pkg:generic/oracle/jdk@25.0.5%2B9-LTS"
] as $expected |
($syft.artifacts | length) == 5 and
($expected - [$syft.artifacts[].purl] | length) == 0 and
($expected - [$cdx.components[].purl] | length) == 0 and
($expected - [$spdx."@graph"[] | select(.type == "software_Package") | .software_packageUrl] | length) == 0 and
([$syft.artifacts[] | select(.foundBy == "java-pom-cataloger")] | length) == 2 and
$bundles.bomFormat == "CycloneDX" and
($bundles.components | length) == 2 and
all($bundles.components[]; .hashes[0].alg == "SHA-256" and (.hashes[0].content | test("^[0-9a-f]{64}$"))) and
all($bundles.components[]; any(.properties[]; .name == "java:manifest:Bundle-SymbolicName"))
