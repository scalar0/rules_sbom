"""Check input contracts and execution platform selection."""

load("@bazel_skylib//lib:unittest.bzl", "analysistest", "asserts")
load("//:defs.bzl", "jdk_release", "osgi_bundle_sbom", "sbom")

def _failure_impl(ctx):
    env = analysistest.begin(ctx)
    asserts.expect_failure(env, ctx.attr.message)
    return analysistest.end(env)

_failure_test = analysistest.make(
    _failure_impl,
    expect_failure = True,
    attrs = {"message": attr.string()},
)

def _platform_impl(ctx):
    env = analysistest.begin(ctx)
    actions = [action for action in analysistest.target_actions(env) if action.mnemonic == "SbomScan"]
    asserts.equals(env, 1, len(actions))
    if actions:
        paths = [file.path for file in actions[0].inputs.to_list()]
        asserts.true(env, any(["syft_" + ctx.attr.platform + "/syft" in path for path in paths]), str(paths))
        asserts.false(env, any([path.endswith("/enrich.jq") or "jq_toolchains_" in path for path in paths]), str(paths))
    return analysistest.end(env)

_linux_amd64_test = analysistest.make(_platform_impl, attrs = {"platform": attr.string(default = "linux_amd64")}, config_settings = {"//command_line_option:extra_execution_platforms": ["//tests/platforms:linux_amd64"]})
_linux_arm64_test = analysistest.make(_platform_impl, attrs = {"platform": attr.string(default = "linux_arm64")}, config_settings = {"//command_line_option:extra_execution_platforms": ["//tests/platforms:linux_arm64"]})
_darwin_amd64_test = analysistest.make(_platform_impl, attrs = {"platform": attr.string(default = "darwin_amd64")}, config_settings = {"//command_line_option:extra_execution_platforms": ["//tests/platforms:darwin_amd64"]})
_darwin_arm64_test = analysistest.make(_platform_impl, attrs = {"platform": attr.string(default = "darwin_arm64")}, config_settings = {"//command_line_option:extra_execution_platforms": ["//tests/platforms:darwin_arm64"]})

def _maven_impl(ctx):
    env = analysistest.begin(ctx)
    actions = [action for action in analysistest.target_actions(env) if action.mnemonic == "SbomScan"]
    asserts.equals(env, 1, len(actions))
    if actions:
        paths = [file.path for file in actions[0].inputs.to_list()]
        for suffix in ["maven_install.json", "/maven_enrich.jq", "/maven_licenses", "/maven_licenses.runfiles", "/maven_license_evidence.schema.json"]:
            asserts.true(env, any([path.endswith(suffix) for path in paths]), suffix + ": " + str(paths))
        target = analysistest.target_under_test(env)
        asserts.equals(env, 1, len(target[DefaultInfo].files.to_list()))
        asserts.equals(env, 1, len(target[OutputGroupInfo].maven_license_evidence.to_list()))
    return analysistest.end(env)

_maven_test = analysistest.make(_maven_impl)

def analysis_tests(name):
    """Declare failure cases and toolchain selection tests.

    Args:
        name: Name of the test suite.
    """
    tests = []
    cases = {
        "directory_input": ([":directory"], ["syft-json"], "one regular file"),
        "duplicate_formats": (["//tests/fixtures:Cargo.lock"], ["syft-json", "syft-json"], "Duplicate format"),
        "duplicate_inputs": (["//tests/fixtures:Cargo.lock", ":cargo_alias"], ["syft-json"], "Duplicate lockfile path"),
        "empty_formats": (["//tests/fixtures:Cargo.lock"], [], "Set formats to a nonempty list"),
        "empty_inputs": ([], ["syft-json"], "Set lockfiles to a nonempty list"),
        "multiple_files": ([":two_files"], ["syft-json"], "one regular file"),
        "template_format": (["//tests/fixtures:Cargo.lock"], ["template"], "Template output requires"),
        "unsafe_format": (["//tests/fixtures:Cargo.lock"], ["../outside"], "safe filename component"),
    }
    for case, (lockfiles, formats, message) in cases.items():
        sbom(name = case, lockfiles = lockfiles, formats = formats, tags = ["manual"])
        _failure_test(name = case + "_test", target_under_test = ":" + case, message = message)
        tests.append(":" + case + "_test")

    for platform, test in {
        "darwin_amd64": _darwin_amd64_test,
        "darwin_arm64": _darwin_arm64_test,
        "linux_amd64": _linux_amd64_test,
        "linux_arm64": _linux_arm64_test,
    }.items():
        test(name = platform + "_test", target_under_test = ":combined")
        tests.append(":" + platform + "_test")
    _maven_test(name = "maven_inputs_test", target_under_test = ":maven_offline")
    tests.append(":maven_inputs_test")
    for case, (labels, message) in {
        "duplicate_maven_locks": (["//tests/fixtures:maven_install.json", ":maven_lock_alias"], "Duplicate Maven lockfile"),
        "multiple_maven_files": ([":two_files"], "must supply one JSON lockfile"),
    }.items():
        sbom(name = case, lockfiles = ["//tests/fixtures:Cargo.lock"], formats = ["syft-json"], maven_lockfiles = labels, tags = ["manual"])
        _failure_test(name = case + "_test", target_under_test = ":" + case, message = message)
        tests.append(":" + case + "_test")
    jdk_release(
        name = "undeclared_java",
        jdk = ":jdk_without_java",
        tags = ["manual"],
    )
    jdk_release(
        name = "undeclared_javac",
        jdk = ":jdk_without_compiler",
        tags = ["manual"],
    )
    osgi_bundle_sbom(
        name = "empty_bundles",
        srcs = [],
        tags = ["manual"],
    )
    osgi_bundle_sbom(
        name = "bundle_directory",
        srcs = [":directory"],
        tags = ["manual"],
    )
    for case, message in {
        "bundle_directory": "must be a JAR file",
        "empty_bundles": "at least one OSGi bundle",
        "undeclared_java": "declare its JAVA executable",
        "undeclared_javac": "declare its javac executable",
    }.items():
        _failure_test(name = case + "_test", target_under_test = ":" + case, message = message)
        tests.append(":" + case + "_test")
    native.test_suite(name = name, tests = tests)
