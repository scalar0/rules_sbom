"""Test the production scan script with a local Maven repository."""

load("@bazel_skylib//lib:shell.bzl", "shell")
load("@jq.bzl//jq/toolchain:toolchain.bzl", "TOOLCHAIN_TYPE")
load("//private:settings.bzl", "SYFT_ENV", "SYFT_OFFLINE_ENV")

def _maven_integration_test_impl(ctx):
    syft = ctx.toolchains["//toolchains:type"].syft
    jq = ctx.toolchains[TOOLCHAIN_TYPE].jqinfo.bin
    files = [syft, jq, ctx.executable._driver, ctx.executable._helper, ctx.file._runner, ctx.file._cargo_filter, ctx.file._maven_filter, ctx.file._schema, ctx.file.cargo_metadata, ctx.file.cargo_lock] + ctx.files.poms
    flags = [
        ("--syft", syft),
        ("--jq", jq),
        ("--helper", ctx.executable._helper),
        ("--runner", ctx.file._runner),
        ("--cargo-filter", ctx.file._cargo_filter),
        ("--maven-filter", ctx.file._maven_filter),
        ("--schema", ctx.file._schema),
        ("--cargo-metadata", ctx.file.cargo_metadata),
        ("--cargo-lock", ctx.file.cargo_lock),
    ] + [("--pom", file) for file in ctx.files.poms]
    command = ['"$TEST_SRCDIR/$TEST_WORKSPACE"/' + shell.quote(ctx.executable._driver.short_path)]
    for flag, file in flags:
        command.extend([flag, '"$TEST_SRCDIR/$TEST_WORKSPACE"/' + shell.quote(file.short_path)])
    env = dict(SYFT_ENV)
    env.update(SYFT_OFFLINE_ENV)
    command.extend(["--env", shell.quote(json.encode(env))])
    runner = ctx.actions.declare_file(ctx.label.name + ".sh")
    ctx.actions.write(runner, "#!/bin/bash\nset -euo pipefail\nexec " + " ".join(command) + "\n", is_executable = True)
    runfiles = ctx.runfiles(files = files)
    runfiles = runfiles.merge(ctx.attr._driver[DefaultInfo].default_runfiles)
    runfiles = runfiles.merge(ctx.attr._helper[DefaultInfo].default_runfiles)
    return [DefaultInfo(executable = runner, runfiles = runfiles)]

maven_integration_test = rule(
    implementation = _maven_integration_test_impl,
    test = True,
    attrs = {
        "cargo_lock": attr.label(allow_single_file = True, mandatory = True),
        "cargo_metadata": attr.label(allow_single_file = True, mandatory = True),
        "poms": attr.label_list(allow_files = True, mandatory = True),
        "_cargo_filter": attr.label(default = Label("//private:enrich.jq"), allow_single_file = True),
        "_driver": attr.label(default = Label("//tests:maven_integration_driver"), executable = True, cfg = "exec"),
        "_helper": attr.label(default = Label("//private:maven_licenses"), executable = True, cfg = "exec"),
        "_maven_filter": attr.label(default = Label("//private:maven_enrich.jq"), allow_single_file = True),
        "_runner": attr.label(default = Label("//private:scan.sh"), allow_single_file = True),
        "_schema": attr.label(default = Label("//private:maven_license_evidence.schema.json"), allow_single_file = True),
    },
    toolchains = [
        "//toolchains:type",
        TOOLCHAIN_TYPE,
    ],
)
