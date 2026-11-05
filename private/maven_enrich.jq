# Change only missing licenses for the package IDs in the evidence report.
# SPDX conversion must not infer AND between separate POM declarations.
.[0] as $sbom
| (.[1].packages | reduce .[] as $record ({};
    reduce $record.unlicensed_package_ids[] as $id (.; .[$id] = $record.licenses))) as $licenses
| $sbom
| .artifacts |= map(
    if $ARGS.named.spdx == true and (($licenses[.id] // []) | length) > 1
    then .licenses = []
    elif $ARGS.named.spdx != true and ((.licenses // []) | length) == 0 and (($licenses[.id] // []) | length) > 0
    then .licenses = $licenses[.id]
    else .
    end
  )
