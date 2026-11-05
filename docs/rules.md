<!-- Generated with Stardoc: http://skydoc.bazel.build -->

Generate native Syft documents from declared lockfiles.

<a id="jdk_release"></a>

## jdk_release

<pre>
load("@rules_sbom//:defs.bzl", "jdk_release")

jdk_release(<a href="#jdk_release-name">name</a>, <a href="#jdk_release-jdk">jdk</a>)
</pre>

Export the selected JDK vendor and version for the native Syft JVM cataloger. Python inspects the declared JDK without a Java source compiler.

**ATTRIBUTES**


| Name  | Description | Type | Mandatory | Default |
| :------------- | :------------- | :------------- | :------------- | :------------- |
| <a id="jdk_release-name"></a>name |  A unique name for this target.   | <a href="https://bazel.build/concepts/labels#target-names">Name</a> | required |  |
| <a id="jdk_release-jdk"></a>jdk |  Declared JDK files and a JAVA template variable. The rules_java current_java_runtime target supplies this contract.   | <a href="https://bazel.build/concepts/labels">Label</a> | required |  |


<a id="osgi_bundle_sbom"></a>

## osgi_bundle_sbom

<pre>
load("@rules_sbom//:defs.bzl", "osgi_bundle_sbom")

osgi_bundle_sbom(<a href="#osgi_bundle_sbom-name">name</a>, <a href="#osgi_bundle_sbom-srcs">srcs</a>)
</pre>

Export OSGi identities, original JAR hashes, and main manifest attributes as CycloneDX 1.6. Enable +sbom-cataloger in the Syft configuration.

**ATTRIBUTES**


| Name  | Description | Type | Mandatory | Default |
| :------------- | :------------- | :------------- | :------------- | :------------- |
| <a id="osgi_bundle_sbom-name"></a>name |  A unique name for this target.   | <a href="https://bazel.build/concepts/labels#target-names">Name</a> | required |  |
| <a id="osgi_bundle_sbom-srcs"></a>srcs |  JAR files or targets that supply OSGi bundle JARs. Each JAR must declare its bundle identity and version.   | <a href="https://bazel.build/concepts/labels">List of labels</a> | required |  |


<a id="sbom"></a>

## sbom

<pre>
load("@rules_sbom//:defs.bzl", "sbom")

sbom(<a href="#sbom-name">name</a>, <a href="#sbom-allow_network">allow_network</a>, <a href="#sbom-cargo_licenses">cargo_licenses</a>, <a href="#sbom-config">config</a>, <a href="#sbom-formats">formats</a>, <a href="#sbom-lockfiles">lockfiles</a>, <a href="#sbom-maven_lockfiles">maven_lockfiles</a>)
</pre>

Scan declared lockfiles together.
Return native files through DefaultInfo and one output group per format.

**ATTRIBUTES**


| Name  | Description | Type | Mandatory | Default |
| :------------- | :------------- | :------------- | :------------- | :------------- |
| <a id="sbom-name"></a>name |  A unique name for this target.   | <a href="https://bazel.build/concepts/labels#target-names">Name</a> | required |  |
| <a id="sbom-allow_network"></a>allow_network |  Permit network enrichment from the Syft configuration. Disable spawn caching. RULES_SBOM_REFRESH_KEY changes the online action key.   | Boolean | optional |  `False`  |
| <a id="sbom-cargo_licenses"></a>cargo_licenses |  Optional validated Cargo license metadata labels. A nonempty list enables offline enrichment.   | <a href="https://bazel.build/concepts/labels">List of labels</a> | optional |  `[]`  |
| <a id="sbom-config"></a>config |  Optional Syft configuration with lower priority than rule-owned input, output, and offline settings.   | <a href="https://bazel.build/concepts/labels">Label</a> | optional |  `None`  |
| <a id="sbom-formats"></a>formats |  Nonempty list of native Syft formats, such as syft-json or spdx-json@3.0.   | List of strings | required |  |
| <a id="sbom-lockfiles"></a>lockfiles |  Nonempty list of file labels with one lockfile per label.   | <a href="https://bazel.build/concepts/labels">List of labels</a> | required |  |
| <a id="sbom-maven_lockfiles"></a>maven_lockfiles |  Optional rules_jvm_external version 3 lockfiles. Fill missing Maven licenses from published POMs when allow_network is True. Return evidence through maven_license_evidence.   | <a href="https://bazel.build/concepts/labels">List of labels</a> | optional |  `[]`  |


<a id="maven_sbom_inputs"></a>

## maven_sbom_inputs

<pre>
load("@rules_sbom//:defs.bzl", "maven_sbom_inputs")

maven_sbom_inputs(<a href="#maven_sbom_inputs-name">name</a>, <a href="#maven_sbom_inputs-artifacts">artifacts</a>, <a href="#maven_sbom_inputs-visibility">visibility</a>, <a href="#maven_sbom_inputs-tags">tags</a>, <a href="#maven_sbom_inputs-testonly">testonly</a>)
</pre>

Write one native POM input per locked Maven artifact.

**PARAMETERS**


| Name  | Description | Default Value |
| :------------- | :------------- | :------------- |
| <a id="maven_sbom_inputs-name"></a>name |  Prefix for generated targets and input paths.   |  none |
| <a id="maven_sbom_inputs-artifacts"></a>artifacts |  Locked group:artifact:version strings, such as maven_artifacts from rules_jvm_external.   |  none |
| <a id="maven_sbom_inputs-visibility"></a>visibility |  Visibility for generated targets.   |  `None` |
| <a id="maven_sbom_inputs-tags"></a>tags |  Tags for generated targets.   |  `None` |
| <a id="maven_sbom_inputs-testonly"></a>testonly |  Restrict generated targets to tests.   |  `False` |

**RETURNS**

Generated POM labels for the sbom lockfiles attribute.


