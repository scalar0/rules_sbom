# rules_sbom

Generate SBOMs from declared lockfiles with the Syft binary.

```starlark
load("@rules_sbom//:defs.bzl", "sbom")

sbom(
    name = "deps",
    lockfiles = ["Cargo.lock", "package-lock.json"],
    formats = ["syft-json", "spdx-json@3.0", "cyclonedx-json"],
    # config = "syft.yaml",
)
```

Add `rules_sbom` as a Bzlmod dependency.
The module registers its release toolchains.
The [independent example](examples/basic/MODULE.bazel) uses a local module override.

| Attribute         | Contract                                                                                |
| ----------------- | --------------------------------------------------------------------------------------- |
| `lockfiles`       | Required, nonempty list of labels. Each label supplies one file.                        |
| `formats`         | Required, nonempty list of native Syft formats. Version selectors are optional.         |
| `config`          | Optional Syft configuration file. Rule-owned settings take precedence.                  |
| `allow_network`   | Permit network enrichment from the configuration. The default is `False`.               |
| `cargo_licenses`  | Optional list of validated Cargo license metadata labels. Each label supplies one file. |
| `maven_lockfiles` | Optional rules_jvm_external version 3 lockfiles for POM license extraction.             |

Source files, generated files, and external repository files can supply lockfiles.
Each file must keep the filename that Syft recognizes.
The rule does not discover companion files or rename inputs.
Syft determines which formats and lockfiles it supports.
Template output is not supported because it requires an additional input.

One scan reads all declared lockfiles.
Without enrichment, Syft writes each requested format directly.
Each output path is `<target>/<format><extension>`.
For example, `spdx-json@3.0` produces `<target>/spdx-json@3.0.json`.

| Output encoding                | Extension |
| ------------------------------ | --------- |
| JSON                           | `.json`   |
| XML                            | `.xml`    |
| Text, tables, and package URLs | `.txt`    |
| SPDX tag-value                 | `.spdx`   |

Syft format aliases use the same extensions as their corresponding formats.
`DefaultInfo` contains the requested native files.
A standard output group selects one format:

```starlark
filegroup(
    name = "spdx",
    srcs = [":deps"],
    output_group = "spdx-json@3.0",
)
```

The document describes declared lockfile inventory.
It does not describe a Bazel target's resolved dependencies or binary contents.
Syft owns package identity, relationships, and output conversion.
Optional Cargo and Maven enrichment add declared licenses without changing package IDs or dependency relationships.
An empty inventory can succeed.
Native timestamps and identifiers can change between uncached builds.
The rule does not validate whole SPDX documents or normalize output documents.

## Cargo license enrichment

Register source lockfiles in `MODULE.bazel`:

```starlark
cargo = use_extension("@rules_sbom//:extensions.bzl", "cargo")
cargo.from_lockfiles(
    name = "cargo_licenses",
    lockfiles = ["//:Cargo.lock"],
)
use_repo(cargo, "cargo_licenses")
```

Supply the generated metadata target to `sbom`:

```starlark
sbom(
    name = "deps",
    lockfiles = ["Cargo.lock"],
    formats = ["spdx-json@3.0", "cyclonedx-json"],
    cargo_licenses = ["@cargo_licenses//:licenses"],
)
```

Repository setup downloads crates.io archives and verifies their Cargo.lock checksums.
Public HTTPS Git sources require host Git and use the locked commit.
Packages at the same Git commit share one source repository.
The extension requires source lockfiles with format version 3 or 4.
Generated lockfiles remain available for ordinary scans.
No step runs Cargo or reads a host Cargo cache.

One offline action extracts manifest declarations with Python's `tomllib` and validates them with `packaging`.
It resolves workspace inheritance from declared manifests.
It converts legacy Cargo slash separators to `OR` when necessary.
It keeps the original declaration and adds a canonical SPDX expression.
The SBOM action matches package name, version, source, and checksum.
It fills only missing licenses and keeps source evidence in native Syft license URLs.
Syft converts the enriched JSON into each requested format.
Each format determines which evidence fields it can retain.

| Condition                                                      | Behavior                               |
| -------------------------------------------------------------- | -------------------------------------- |
| Missing or invalid license expression                          | Warn and leave the license unresolved. |
| Local packages, alternate registries, or non-HTTPS Git sources | Warn and leave the license unresolved. |
| Custom license references or license-file-only declarations    | Warn and leave the license unresolved. |
| Download failure or checksum mismatch                          | Fail repository fetching.              |
| Malformed manifests or ambiguous package matches               | Fail metadata extraction.              |
| Conflicting metadata records                                   | Fail SBOM enrichment.                  |

The first version does not support private Git, Git submodules, or embedded license text.
Warnings describe unresolved packages in the scanned SBOM.
There is no separate diagnostics output.
The [enriched example](examples/basic/enriched/BUILD.bazel) shows standalone use.

## Java dependency inputs

The shared exporters prepare Java inputs for the native Syft catalogers.
The Python helpers use the standard library.
The consuming build supplies its pinned JDK and JARs.

| Exporter            | Input                                                | Output                                                        |
| ------------------- | ---------------------------------------------------- | ------------------------------------------------------------- |
| `maven_sbom_inputs` | Full locked `group:artifact:version` coordinates.    | One native POM per Maven artifact.                            |
| `osgi_bundle_sbom`  | OSGi JARs or targets that supply those JARs.         | CycloneDX 1.6 with bundle identities and original JAR hashes. |
| `jdk_release`       | Declared JDK files and the `JAVA` template variable. | Native JVM release metadata.                                  |

```starlark
load("@maven//:defs.bzl", "maven_artifacts")
load("@rules_sbom//:defs.bzl", "jdk_release", "maven_sbom_inputs", "osgi_bundle_sbom", "sbom")

maven_inputs = maven_sbom_inputs(
    name = "maven_inputs",
    artifacts = maven_artifacts,
)

osgi_bundle_sbom(
    name = "bundle_inputs",
    srcs = ["//java:osgi_bundles"],
)

jdk_release(
    name = "jdk_input",
    jdk = "@rules_java//toolchains:current_java_runtime",
)

sbom(
    name = "java_deps",
    allow_network = True,
    config = "syft.yaml",
    formats = ["syft-json", "spdx-json@3.0"],
    lockfiles = [
        "maven_install.json",
        ":bundle_inputs",
        ":jdk_input",
    ] + maven_inputs,
    maven_lockfiles = ["maven_install.json"],
)
```

If you include the bundle output, enable `+sbom-cataloger` in the Syft configuration.

```yaml
select-catalogers:
  - +sbom-cataloger
```

The Maven exporter uses the full locked closure from `maven_artifacts`.
It preserves the locked coordinates when embedded JAR metadata differs.
Packaging and classifier coordinate forms fail during analysis.
The source Maven lockfile also belongs in `sbom.lockfiles` for action invalidation and traceability.

The bundle exporter unfolds manifest continuation lines before it decodes UTF-8.
It reads `Bundle-SymbolicName` and `Bundle-Version` instead of guessing identities from filenames.
It keeps main manifest attributes and hashes the original JAR bytes.
Conflicting source bytes for one bundle identity fail metadata extraction.

JDK inspection invokes the declared `JAVA` executable with `-XshowSettings:properties -version`.
Python records the vendor, full runtime version, architecture, operating system, and available release date.
The JDK target must declare its Java and javac executables.
The helper does not invoke javac or compile Java source.
Both Python actions run offline with declared tool and source inputs.

## Maven license enrichment

Set `maven_lockfiles` to the corresponding rules_jvm_external version 3 locks.
Set `allow_network = True` to read published POM license declarations and their parents during an SBOM refresh.
The extractor uses only repository candidates from the declared locks.
It fills missing licenses for exact locked coordinates that appear in the scanned inventory.
It preserves existing licenses and does not add POM dependencies to the inventory.

Without network permission, the extractor makes no requests and reports unresolved packages.
Missing POMs and unsupported expressions produce warnings.
Invalid locks and conflicting checksums fail the action.
Separate license declarations retain separate entries in Syft JSON, CycloneDX, and the evidence report.
SPDX exports leave multiple declarations unspecified because the POM does not define an `AND` or `OR` relationship.
The evidence report records this export gap.

The `maven_license_evidence` output group supplies the report separately from native formats.
It records raw declarations, parent chains, source URLs, POM hashes, and package status.
It reports declaration coverage separately from complete SPDX normalization.
See the [Maven contract](docs/maven-licenses.md) and [standalone consumer](examples/basic/maven/BUILD.bazel).

## Python development

One [pyproject.toml](pyproject.toml) declares runtime dependencies and the test group.
One [uv.lock](uv.lock) pins their versions and hashes.
Use `uv lock` to update dependencies.
Use `uv lock --check` to check the lock.
Use `uv run --locked -m unittest discover -s tests -p '*_test.py'` to run Python unit tests.
The Bazel `pip.parse` extension reads `uv.lock` directly.
The manual `//:python_lock.update` target provides a Bazel-managed uv update command.
The project has no Python workspace or requirements files.

## Configuration

The action copies declared files into a separate scan directory.
It preserves repository-relative paths under separate repository directories.
It does not copy adjacent workspace files.

The action always passes an explicit configuration file and ignores host configuration.
A supplied configuration can select catalogers, exclude inputs, and set document metadata.
The rule overrides source selection, scan paths, output paths, and local dependency-cache searches.
It also disables update checks, Syft caching, extra log files, profiles, and template paths.
User and temporary directories belong to the action.
By default, the rule disables network enrichment and requests Bazel network blocking where the execution strategy supports it.
Set `allow_network = True` to permit network enrichment from the configuration.
For example, enable `javascript.search-remote-licenses` or `python.search-remote-licenses` in the configuration to request registry license data.
The rule then requests network access and disables local and remote spawn caches.
Bazel can still reuse an unchanged action from its persistent action cache.
For a fresh lookup, build with a new value for `--define=RULES_SBOM_REFRESH_KEY=<value>`.
The rule includes this value in the online action environment.
Offline actions ignore this value.
Registry results can change between scans, and Syft can leave unavailable license data unresolved.

See the [toolchain API](docs/toolchains.md) and [design](DESIGN.md).
The [API index](docs/README.md) lists the generated reference pages.

## Compatibility

This API replaces `syft_lockfile`, `lockfile_sbom`, `spdx_check`, and their providers.
Replace scan-target labels with file labels in `sbom.lockfiles`.
Set the required `formats` list.
Replace custom document configuration with optional Syft configuration.
Replace provider access with standard output groups.

The module uses unmodified release binaries.
It does not retain the former Syft or SPDX patches.
The integration tests cover the Bazel contract, not every Syft parser.
