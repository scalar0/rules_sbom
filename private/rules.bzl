"""Scan declared lockfiles with the Syft executable."""

load("@jq.bzl//jq/toolchain:toolchain.bzl", "TOOLCHAIN_TYPE")
load(":settings.bzl", "FORMAT_EXTENSIONS", "SYFT_ENV", "SYFT_OFFLINE_ENV")

_TOOLCHAIN = "//toolchains:type"
_FORMAT_CHARS = "abcdefghijklmnopqrstuvwxyz0123456789-_.@"

def _scan_path(file):
    path = file.short_path
    if path.startswith("../"):
        path = "external/" + path[3:]
    else:
        path = "main/" + path
    if any([part in ["", ".", ".."] for part in path.split("/")]):
        fail("The lockfile path must stay inside its repository: " + file.short_path)
    return path

def _sbom_impl(ctx):
    if not ctx.attr.lockfiles:
        fail("Set lockfiles to a nonempty list of file labels.")
    if not ctx.attr.formats:
        fail("Set formats to a nonempty list of Syft formats.")

    inputs = []
    paths = {}
    for target in ctx.attr.lockfiles:
        files = target[DefaultInfo].files.to_list()
        if len(files) != 1 or files[0].is_directory:
            fail("Each lockfile label must supply one regular file: " + str(target.label))
        file = files[0]
        path = _scan_path(file)
        if path in paths:
            fail("Duplicate lockfile path: " + path)
        paths[path] = file
        inputs.append(file)

    outputs = {}
    for format in ctx.attr.formats:
        if not format or format in [".", ".."] or any([char not in _FORMAT_CHARS for char in format.elems()]):
            fail("Each format must be a safe filename component: " + repr(format))
        if format.split("@")[0] == "template":
            fail("Template output requires an additional input and is not supported.")
        if format in outputs:
            fail("Duplicate format: " + format)
        format_name = format.split("@")[0].replace("-", "").replace("_", "")
        extension = FORMAT_EXTENSIONS.get(format_name, "")
        outputs[format] = ctx.actions.declare_file(ctx.label.name + "/" + format + extension)

    config = ctx.file.config
    if config == None:
        config = ctx.actions.declare_file(ctx.label.name + ".syft.yaml")
        ctx.actions.write(config, "{}\n")

    toolchain = ctx.toolchains[_TOOLCHAIN]
    metadata = []
    for target in ctx.attr.cargo_licenses:
        files = target[DefaultInfo].files.to_list()
        if len(files) != 1 or files[0].is_directory:
            fail("Each cargo_licenses label must supply one metadata file: " + str(target.label))
        metadata.append(files[0])
    maven_locks = []
    for target in ctx.attr.maven_lockfiles:
        files = target[DefaultInfo].files.to_list()
        if len(files) != 1 or files[0].is_directory:
            fail("Each maven_lockfiles label must supply one JSON lockfile: " + str(target.label))
        if files[0] in maven_locks:
            fail("Duplicate Maven lockfile: " + str(target.label))
        maven_locks.append(files[0])
    evidence = None
    tools = [toolchain.files_to_run]
    args = ctx.actions.args()
    args.add(toolchain.syft)
    args.add(config)
    args.add("true" if ctx.attr.allow_network else "false")
    args.add(len(metadata))
    args.add(len(maven_locks))
    enrichment_inputs = []
    if metadata or maven_locks:
        jq = ctx.toolchains[TOOLCHAIN_TYPE].jqinfo.bin
        args.add(jq)
        args.add(ctx.file._enrich if metadata else "")
        args.add(ctx.file._maven_enrich if maven_locks else "")
        enrichment_inputs.append(jq)
    if metadata:
        args.add_all(metadata)
        enrichment_inputs.extend(metadata + [ctx.file._enrich])
    if maven_locks:
        evidence = ctx.actions.declare_file(ctx.label.name + "/maven_license_evidence.json")
        args.add(ctx.executable._maven_licenses)
        args.add(evidence)
        args.add_all(maven_locks)
        enrichment_inputs.extend(maven_locks + [ctx.file._maven_enrich, ctx.file._maven_schema])
        tools.append(ctx.attr._maven_licenses[DefaultInfo].files_to_run)
    args.add(len(paths))
    for path, file in paths.items():
        args.add(file)
        args.add(path)
    for format, output in outputs.items():
        args.add(format)
        args.add(output)

    env = dict(SYFT_ENV)
    if ctx.attr.allow_network:
        env["RULES_SBOM_REFRESH_KEY"] = ctx.var.get("RULES_SBOM_REFRESH_KEY", "")
        execution_requirements = {"no-cache": "1", "requires-network": "1"}
    else:
        env.update(SYFT_OFFLINE_ENV)
        execution_requirements = {"block-network": "1"}

    ctx.actions.run(
        executable = ctx.file._runner,
        arguments = [args],
        inputs = inputs + enrichment_inputs + [config, toolchain.syft],
        tools = tools,
        outputs = outputs.values() + ([evidence] if evidence else []),
        env = env,
        use_default_shell_env = False,
        execution_requirements = execution_requirements,
        mnemonic = "SbomScan",
        progress_message = "Scan lockfiles for %{label}",
    )
    groups = {format: depset([file]) for format, file in outputs.items()}
    if evidence:
        groups["maven_license_evidence"] = depset([evidence])
    return [
        DefaultInfo(files = depset(outputs.values())),
        OutputGroupInfo(**groups),
    ]

sbom = rule(
    implementation = _sbom_impl,
    attrs = {
        "allow_network": attr.bool(
            default = False,
            doc = "Permit network enrichment from the Syft configuration. Disable spawn caching. RULES_SBOM_REFRESH_KEY changes the online action key.",
        ),
        "cargo_licenses": attr.label_list(
            allow_files = [".json"],
            doc = "Optional validated Cargo license metadata labels. A nonempty list enables offline enrichment.",
        ),
        "config": attr.label(
            allow_single_file = True,
            doc = "Optional Syft configuration with lower priority than rule-owned input, output, and offline settings.",
        ),
        "formats": attr.string_list(
            mandatory = True,
            doc = "Nonempty list of native Syft formats, such as syft-json or spdx-json@3.0.",
        ),
        "lockfiles": attr.label_list(
            allow_files = True,
            mandatory = True,
            doc = "Nonempty list of file labels with one lockfile per label.",
        ),
        "maven_lockfiles": attr.label_list(
            allow_files = [".json"],
            doc = "Optional rules_jvm_external version 3 lockfiles. Fill missing Maven licenses from published POMs when allow_network is True. Return evidence through maven_license_evidence.",
        ),
        "_enrich": attr.label(
            default = Label("//private:enrich.jq"),
            allow_single_file = True,
        ),
        "_maven_enrich": attr.label(
            default = Label("//private:maven_enrich.jq"),
            allow_single_file = True,
        ),
        "_maven_licenses": attr.label(
            default = Label("//private:maven_licenses"),
            executable = True,
            cfg = "exec",
        ),
        "_maven_schema": attr.label(
            default = Label("//private:maven_license_evidence.schema.json"),
            allow_single_file = True,
        ),
        "_runner": attr.label(
            default = Label("//private:scan.sh"),
            allow_single_file = True,
        ),
    },
    toolchains = [
        _TOOLCHAIN,
        TOOLCHAIN_TYPE,
    ],
    doc = "Scan declared lockfiles together.\nReturn native files through DefaultInfo and one output group per format.",
)
