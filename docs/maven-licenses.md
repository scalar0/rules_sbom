---
title: Maven license extraction
---

# Maven license extraction

The extractor reads published POM declarations during an online SBOM refresh.
It does not inspect archive license text or determine which license governs an application.
Only the matched locked package receives a declaration.
Parent POMs supply evidence without adding packages to the inventory.

## Inputs and resolution

| Input or condition    | Contract                                                                                      |
| --------------------- | --------------------------------------------------------------------------------------------- |
| Maven lock            | rules_jvm_external version 3 with `artifacts`, exact versions, `shasums`, and `repositories`. |
| Artifact keys         | `group:artifact` keys. Packaging and classifier keys are unsupported.                         |
| Package match         | Exact decoded Maven PURL coordinates. Qualifiers do not change the coordinate match.          |
| Artifact repositories | Candidates that list the artifact in the lock, in sorted URL order.                           |
| Parent repositories   | The sorted union of repositories from the declared locks.                                     |
| Repository failure    | Try the next declared candidate. Preserve an unresolved diagnostic if none succeeds.          |
| Repository URLs       | HTTPS. HTTP permits only numeric loopback addresses for local tests.                          |
| Redirects             | Follow permitted HTTPS redirects and record the final URL. Reject HTTPS downgrades.           |
| Host configuration    | Ignore Maven settings, local caches, environment properties, and adjacent files.              |
| POM repositories      | Ignore `<repositories>` and local parent `<relativePath>`.                                    |
| Offline mode          | Make no HTTP requests. Preserve existing licenses and report missing evidence.                |

Multiple locks can supply the same coordinate if their artifact checksums agree.
Conflicting checksums fail the action.
Different locked versions remain separate packages.
The extractor never reads a license URL as another input.

## POM support

| Construct             | Behavior                                                                                                   |
| --------------------- | ---------------------------------------------------------------------------------------------------------- |
| Model                 | POM `modelVersion` 4.0.0 with its standard namespace or no namespace.                                      |
| Direct licenses       | Read each `name`, `url`, `distribution`, and `comments` field.                                             |
| Parent licenses       | Use the closest ancestor with license declarations when the child has none.                                |
| Child licenses        | Replace inherited license declarations.                                                                    |
| Properties            | Inherit parent properties and apply child overrides before license interpolation.                          |
| Coordinate properties | Resolve `project.*`, `pom.*`, and parent aliases for `groupId`, `artifactId`, and `version`.               |
| Other expressions     | Report unresolved properties. Do not substitute host values.                                               |
| Profiles              | Report expressions that depend on profile properties. Do not select a build profile.                       |
| Parent errors         | Report missing parents, cycles, depth limits, and unresolved coordinates. Keep usable direct declarations. |
| Coordinate mismatch   | Keep raw evidence but do not assign its licenses to the locked package.                                    |
| Relocation            | Report a gap and do not follow relocation.                                                                 |
| Dependencies and BOMs | Ignore dependency declarations. Do not expand the locked inventory.                                        |
| DTDs and entities     | Reject them through `defusedxml`.                                                                          |

Each request has a 30-second socket timeout.
The extractor permits two retries for transient request failures.
Each POM has a 2 MiB limit.
Each parent chain permits 20 parent levels.
Property interpolation permits 64 levels and bounds expanded text to 2 MiB.
The request cache belongs to one action and includes failed requests.

## License values and exports

The extractor canonicalizes valid SPDX expressions with `packaging`.
It does not replace unknown names or URLs with guessed SPDX identifiers.
Custom license references remain raw declarations because this version does not supply their definitions.
Declaration coverage and complete SPDX normalization have separate counts.
Separate POM license entries do not define an `AND` or `OR` relationship.

| Output          | Multiple separate declarations                                  |
| --------------- | --------------------------------------------------------------- |
| Syft JSON       | Keep separate native license entries.                           |
| CycloneDX       | Let native conversion keep separate license entries.            |
| SPDX            | Leave the package license unspecified and report an export gap. |
| Evidence report | Keep every raw declaration and each supported resolved field.   |

The SPDX conversion input removes only added license lists with multiple declarations.
This prevents native Syft conversion from joining those entries with `AND`.
One explicit SPDX expression in one POM license entry keeps its declared operators.
Existing package licenses remain unchanged.
Each native output format controls which source evidence fields it retains.

## Evidence report

The `maven_license_evidence` output group contains `<target>/maven_license_evidence.json`.
The [JSON Schema](../private/maven_license_evidence.schema.json) defines all fields.
The report accounts for every locked coordinate, including excluded packages.
Its document records keep requested URLs, final URLs, and SHA-256 values for fetched POM bytes.
Its package records keep matched IDs, raw declarations, resolved fields, parent chains, and diagnostics.

| Status        | Meaning                                                                               |
| ------------- | ------------------------------------------------------------------------------------- |
| `resolved`    | The extractor found usable declarations without an extraction gap.                    |
| `unresolved`  | Evidence is missing or unsupported. Partial declarations can remain usable.           |
| `preserved`   | All matched packages already have licenses. The extractor makes no requests for them. |
| `not_scanned` | The locked package does not appear in the scanned inventory.                          |

`export_diagnostics` records format limits separately from extraction status.
`with_declarations` counts packages with usable extracted declarations, including partial results.
`spdx_normalized` counts packages for which every extracted declaration has a canonical SPDX expression.
These counts exclude preserved existing licenses.

Malformed locks and conflicting identities fail the action.
Missing remote evidence produces warnings and explicit report records.
Online results can change because the lock does not pin POM or parent bytes.
The recorded POM hashes identify the evidence from each refresh.
