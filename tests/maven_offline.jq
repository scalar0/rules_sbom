map(select(has("artifacts")))[0] as $sbom |
map(select(has("summary")))[0] as $evidence |
($sbom.artifacts | length == 2) and
all($sbom.artifacts[]; (.licenses | length) == 0) and
($evidence.summary == {
  "locked": 2, "resolved": 0, "unresolved": 2, "preserved": 0,
  "not_scanned": 0, "with_declarations": 0, "spdx_normalized": 0
}) and
($evidence.documents == []) and
all($evidence.packages[];
  (.package_ids | length == 1) and
  (.diagnostics[0] | contains("Network access is disabled")))
