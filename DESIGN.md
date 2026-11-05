# Lockfile SBOM design

One scan action stages declared lockfiles and runs the Syft executable.
The ordinary scan rule delegates package parsing to Syft.
Optional Java exporters prepare declared inputs before the scan.

```mermaid
flowchart LR
    L[Declared lockfiles] --> A[Scan action]
    C[Optional Syft configuration] --> A
    T[Pinned execution toolchain] --> A
    A --> S[Native Syft outputs]
```

| Component                                    | Responsibility                                                              |
| -------------------------------------------- | --------------------------------------------------------------------------- |
| [Rule](private/rules.bzl)                    | Check input contracts, declare outputs, and select the execution toolchain. |
| [Scan script](private/scan.sh)               | Copy inputs, isolate scratch directories, and run one Syft scan.            |
| [Settings](private/settings.bzl)             | Define output extensions and rule-owned Syft environment overrides.         |
| [Java exporters](private/java.bzl)           | Declare Maven POMs and offline Java metadata actions.                       |
| [Java metadata](private/java_metadata.py)    | Read OSGi manifests and inspect the declared JDK with Python.               |
| [Maven extractor](private/maven_licenses.py) | Match locked packages and write license evidence.                           |
| [POM resolver](private/maven_pom.py)         | Read bounded POM requests, parent inheritance, and supported expressions.   |
| [Release data](private/releases.bzl)         | Define the version and platform constraints.                                |
| [Module extension](extensions.bzl)           | Download the pinned release archives.                                       |
| [Toolchain](toolchains/toolchain.bzl)        | Supply the executable and its runfiles.                                     |

The scan directory contains regular files under `main/<path>` or `external/<repository>/<path>`.
Generated files use their repository-relative output paths.
Separate repository directories prevent collisions between equal filenames.
Duplicate scan paths fail during analysis.

The action uses a clean environment and always passes `--config`.
Without a supplied configuration, the rule writes an empty YAML file.
CLI arguments control the source, scan root, and output paths.
Environment overrides disable local dependency-cache searches.
By default, they also disable Syft network enrichment, and the CLI passes `--enrich none`.
With `allow_network = True`, the Syft configuration controls network enrichment.
Both direct scans and Cargo-enriched scans use this policy.
These overrides also disable update checks, caching, profiles, template paths, and extra log files.
The process receives scratch-local user, temporary, and XDG directories.
Offline actions request Bazel network blocking where the execution strategy supports it.
Online actions request network access and disable local and remote spawn caches.
The online action environment includes the `RULES_SBOM_REFRESH_KEY` build variable.
A new value changes the action key and prevents reuse from Bazel's persistent action cache.
Offline actions omit this variable.

The output group name equals the requested format string, including its version selector.
Each output path is `<target>/<format><extension>`.
The extension follows the encoding: `.json`, `.xml`, `.txt`, or `.spdx` for SPDX tag-value.
Version selectors stay in the filename before the extension.
Aliases use the same extension as the corresponding format.
Unknown format names keep their original filename so Syft can report unsupported formats.
The format string must contain only lowercase ASCII letters, digits, hyphens, underscores, periods, or `@`.
Empty strings, `.` and `..` are invalid.
Syft checks whether the format exists.

The shell action preserves Syft's exit status and diagnostics.
The rule does not reject successful empty inventories or inspect parser warnings.
It does not promise identical bytes between uncached builds.

## Java dependency inputs

The Maven exporter receives the locked coordinate list from the consuming build.
Starlark writes one native POM for each artifact.
The scan reads those POMs through the native Maven cataloger.
The source lockfile remains a declared scan input.

The bundle exporter accepts declared JAR files or targets that supply those files.
Python unfolds manifest bytes before UTF-8 decoding.
It exports declared OSGi identities and original archive SHA-256 values through CycloneDX 1.6.
The consuming Syft configuration enables `+sbom-cataloger` for this input.

The JDK exporter accepts declared runtime files and the `JAVA` template variable.
The rule checks that the input declares its Java and javac executables.
Python invokes only the selected Java executable to read its properties.
The helper does not compile source or read an undeclared JDK release file.
The native JVM cataloger reads the exported release metadata.

Both Python actions use the module's pinned interpreter and standard library.
They request network blocking.
The module does not add a JVM installation or Java build rules.

## Cargo enrichment

```mermaid
flowchart LR
    L[Source Cargo.lock files] --> F[Bazel source repositories]
    F --> M[Declared manifests]
    M --> V[Offline extraction and SPDX validation]
    L --> S[Syft JSON scan]
    V --> J[jq enrichment]
    S --> J
    J --> C[Syft conversion]
    C --> O[Requested formats]
```

The `cargo.from_lockfiles` extension uses `toml.bzl` to parse source lockfiles.
It fetches crates.io archives with their SHA-256 checksums.
It fetches public HTTPS Git repositories at locked commits through Bazel's Git repository rule.
The Git rule requires host Git.
It records tracked manifest paths before Bazel removes the Git metadata.
It does not initialize submodules.

The metadata repository declares published crate manifests and tracked Git manifests as build inputs.
It rejects manifest paths outside the source repository.
Source records contain the exact Cargo name, version, source string, and checksum.

Each generated `:licenses` target extracts and validates declarations in one offline Python action.
Python reads each source's manifests once with `tomllib`.
It resolves inherited versions and license declarations from declared workspace manifests.
It rejects ambiguous package matches without reading undeclared files.
The root `pyproject.toml` declares runtime dependencies and the test group.
The root `uv.lock` pins versions and artifact hashes.
The `rules_python` pip extension reads that lock directly.
The `rules_python` uv rules provide the optional manual lock update target.
The project does not use a Python workspace or requirements files.
The tool emits complete native Syft license objects or unresolved reasons.
Each license keeps its raw declaration, canonical expression, and source evidence URL.
Custom license references remain unresolved because this version does not supply their definitions.

One jq invocation reads the SBOM and metadata files and matches complete source identities.
It preserves existing licenses and rejects conflicting records.
Warnings identify unresolved Cargo artifacts in the scanned SBOM.
The filter changes only missing license fields.
Syft converts the enriched native document to each requested output format.
The intermediate document uses the current Syft JSON representation, regardless of the requested output configuration.
Ordinary scan actions do not include jq or the enrichment filter as inputs.

The metadata format is internal and versioned.
Consumers use the generated target rather than construct metadata files.
Cargo source downloads happen before build actions.
Cargo metadata validation remains offline, including when the SBOM scan permits network enrichment.

## Maven enrichment

The scan action receives version 3 Maven locks through `maven_lockfiles`.
These files declare package identities and repository candidates.
The extractor matches the scanned PURLs to exact locked coordinates before it requests POMs.
It ignores POM dependencies, POM repository declarations, local parent paths, and host Maven settings.
The [Maven contract](docs/maven-licenses.md) defines supported inheritance and expressions.

One Python process reads each distinct requested POM URL at most once, apart from bounded transient retries.
It records final URLs and SHA-256 values for fetched bytes.
It keeps raw declarations and unsupported cases in the evidence report.
The JSON Schema defines the report contract.
Only the test group requires a JSON Schema validator.

The action scans native Syft JSON before it applies Cargo and Maven enrichment in that order.
The Maven jq filter changes only missing license fields for the matched package IDs.
Syft converts the result to the requested formats.
For SPDX conversion, the filter removes added lists with multiple POM declarations from a separate conversion input.
This prevents Syft from inventing an `AND` relationship between those declarations.
The native SPDX output leaves that package license unspecified.
The evidence report records the export gap and retains all declarations.
The action preserves existing licenses in every conversion input.

The `maven_license_evidence` output group exposes the report without adding it to `DefaultInfo`.
Offline extraction makes no HTTP requests.
Online extraction shares the scan action's refresh key and cache policy.
Remote POM bytes can change between refreshes.
Build actions still use pinned Python dependencies and declared helper runfiles.

## Custom toolchains

```starlark
load("@rules_sbom//toolchains:toolchain.bzl", "syft_toolchain")

syft_toolchain(
    name = "local_syft",
    syft = ":syft_binary",
)

toolchain(
    name = "local_syft_toolchain",
    toolchain = ":local_syft",
    toolchain_type = "@rules_sbom//toolchains:type",
    exec_compatible_with = [
        "@platforms//os:linux",
        "@platforms//cpu:x86_64",
    ],
)
```

Register the custom toolchain in the consuming module's `MODULE.bazel`.
The executable must support the CLI and configuration controls in the scan script and settings file.
Test these controls before selecting another Syft version.

## Tests

The tests cover combined scans, output groups, configuration overrides, generated inputs, external inputs, and undeclared adjacent files.
Analysis tests cover input errors and toolchain selection for all four platforms.
A custom executable checks action isolation, declared tool runfiles, and network policy for direct and Cargo-enriched scans.
Failure checks verify native format errors and custom executable exit status.
The independent consumer checks Bzlmod use without development dependencies.
Python tests cover manifest errors, workspace inheritance, and SPDX expressions.
Integration tests cover complete source identities, preserved licenses, and output conversion.
Local archive and Git fixtures check source acquisition, locked commits, download failures, and checksum failures.
Java tests check manifest folds, original JAR hashes, full JDK versions, and missing runtime files.
Native Syft tests check the exported inputs in Syft JSON, CycloneDX, and SPDX 3.
Local HTTP fixtures check Maven inheritance, repository fallback, redirects, retries, XML limits, and offline request prevention.
Maven integration tests compare package fields and dependency relationships before and after enrichment.
They check separate declarations, preserved licenses, mixed Cargo inputs, schema validity, and SPDX export gaps.
