#!/bin/bash
set -euo pipefail

exec_root=$PWD
syft_binary="$exec_root/$1"
syft_config="$exec_root/$2"
allow_network=$3
metadata_count=$4
maven_count=$5
shift 5
enrichment_args=()
if [[ $allow_network == false ]]; then
    enrichment_args=(--enrich none)
fi
metadata=()
if ((metadata_count > 0 || maven_count > 0)); then
    jq_binary="$exec_root/$1"
    enrich_filter="$exec_root/$2"
    maven_filter="$exec_root/$3"
    shift 3
fi
for ((i = 0; i < metadata_count; i++)); do
    metadata+=("$exec_root/$1")
    shift
done
maven_locks=()
if ((maven_count > 0)); then
    maven_helper="$exec_root/$1"
    maven_evidence="$exec_root/$2"
    shift 2
    for ((i = 0; i < maven_count; i++)); do
        maven_locks+=(--lock "$exec_root/$1")
        shift
    done
fi
input_count=$1
shift

scan_scratch=$(mktemp -d "$exec_root/.sbom.XXXXXXXX")
trap 'rm -rf "$scan_scratch"' EXIT
scan_root="$scan_scratch/inputs"
mkdir -p "$scan_root" "$scan_scratch/home" "$scan_scratch/tmp" "$scan_scratch/cache" "$scan_scratch/config"

for ((i = 0; i < input_count; i++)); do
    destination="$scan_root/$2"
    mkdir -p "${destination%/*}"
    cp -L "$exec_root/$1" "$destination"
    shift 2
done

outputs=()
spdx_outputs=()
maven_export=()
while (($#)); do
    output="$exec_root/$2"
    mkdir -p "${output%/*}"
    if ((maven_count > 0)) && [[ $1 == spdx* ]]; then
        spdx_outputs+=(--output "$1=$output")
        maven_export=(--spdx-output)
    else
        outputs+=(--output "$1=$output")
    fi
    shift 2
done

export HOME="$scan_scratch/home" TMPDIR="$scan_scratch/tmp"
export XDG_CACHE_HOME="$scan_scratch/cache" XDG_CONFIG_HOME="$scan_scratch/config"

if ((metadata_count == 0 && maven_count == 0)); then
    "$syft_binary" scan "$scan_root" --config "$syft_config" \
        --from dir --base-path "$scan_root" "${enrichment_args[@]}" "${outputs[@]}"
else
    SYFT_FORMAT_JSON_LEGACY=false "$syft_binary" scan "$scan_root" --config "$syft_config" \
        --from dir --base-path "$scan_root" "${enrichment_args[@]}" \
        --output "syft-json=$scan_scratch/raw.json"
    enriched="$scan_scratch/raw.json"
    if ((metadata_count > 0)); then
        "$jq_binary" --slurp -f "$enrich_filter" \
            "$enriched" "${metadata[@]}" > "$scan_scratch/cargo.json"
        enriched="$scan_scratch/cargo.json"
    fi
    if ((maven_count > 0)); then
        maven_network=()
        if [[ $allow_network == true ]]; then
            maven_network=(--allow-network)
        fi
        "$maven_helper" --sbom "$enriched" "${maven_locks[@]}" \
            --output "$maven_evidence" "${maven_network[@]}" "${maven_export[@]}"
        "$jq_binary" --slurp -f "$maven_filter" \
            "$enriched" "$maven_evidence" > "$scan_scratch/maven.json"
        enriched="$scan_scratch/maven.json"
    fi
    if ((${#outputs[@]} > 0)); then
        "$syft_binary" convert "$enriched" --config "$syft_config" "${outputs[@]}"
    fi
    if ((${#spdx_outputs[@]} > 0)); then
        "$jq_binary" --slurp --argjson spdx true -f "$maven_filter" \
            "$enriched" "$maven_evidence" > "$scan_scratch/spdx.json"
        "$syft_binary" convert "$scan_scratch/spdx.json" --config "$syft_config" "${spdx_outputs[@]}"
    fi
fi
