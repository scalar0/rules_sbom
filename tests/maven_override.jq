map(select(has("artifacts")))[0] as $sbom |
map(select(has("summary")))[0] as $evidence |
($sbom == {"toolchain":"override","isolated":true,"network":true,"artifacts":[]}) and
($evidence.summary.locked == 2) and
($evidence.summary.not_scanned == 2) and
($evidence.documents == [])
