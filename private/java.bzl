"""Export Java dependency evidence for the native Syft catalogers."""

def _xml(value):
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&apos;")

def _maven_pom_impl(ctx):
    group, artifact, version = ctx.attr.coordinates
    ctx.actions.write(ctx.outputs.out, "\n".join([
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<project xmlns="http://maven.apache.org/POM/4.0.0">',
        "  <modelVersion>4.0.0</modelVersion>",
        "  <groupId>" + _xml(group) + "</groupId>",
        "  <artifactId>" + _xml(artifact) + "</artifactId>",
        "  <version>" + _xml(version) + "</version>",
        "</project>",
        "",
    ]))
    return [DefaultInfo(files = depset([ctx.outputs.out]))]

_maven_pom = rule(
    implementation = _maven_pom_impl,
    attrs = {
        "coordinates": attr.string_list(mandatory = True),
        "out": attr.output(mandatory = True),
    },
)

def maven_sbom_inputs(name, artifacts, visibility = None, tags = None, testonly = False):
    """Write one native POM input per locked Maven artifact.

    Args:
        name: Prefix for generated targets and input paths.
        artifacts: Locked group:artifact:version strings, such as maven_artifacts from rules_jvm_external.
        visibility: Visibility for generated targets.
        tags: Tags for generated targets.
        testonly: Restrict generated targets to tests.

    Returns:
        Generated POM labels for the sbom lockfiles attribute.
    """
    labels = []
    seen = {}
    for index, coordinate in enumerate(sorted(artifacts)):
        parts = coordinate.split(":")
        if len(parts) != 3 or any([not part or part in [".", ".."] or "/" in part or "\\" in part for part in parts]):
            fail("Maven SBOM inputs require group:artifact:version coordinates: " + coordinate)
        if coordinate in seen:
            fail("Duplicate Maven SBOM coordinate: " + coordinate)
        seen[coordinate] = True
        target = name + "_" + str(index)
        _maven_pom(
            name = target,
            coordinates = parts,
            out = name + "/" + "/".join(parts) + "/pom.xml",
            tags = tags,
            testonly = testonly,
            visibility = visibility,
        )
        labels.append(":" + target)
    return labels

def _bundle_sbom_impl(ctx):
    jars = depset(transitive = [target[DefaultInfo].files for target in ctx.attr.srcs])
    if not jars.to_list():
        fail("Declare at least one OSGi bundle JAR.")
    for jar in jars.to_list():
        if jar.is_directory or not jar.basename.lower().endswith(".jar"):
            fail("Each OSGi bundle input must be a JAR file: " + jar.path)
    output = ctx.actions.declare_file(ctx.label.name + ".cdx.json")
    args = ctx.actions.args()
    args.add("bundles")
    args.add("--output", output)
    args.add_all(jars, before_each = "--bundle")
    ctx.actions.run(
        executable = ctx.attr._metadata[DefaultInfo].files_to_run,
        arguments = [args],
        inputs = jars,
        outputs = [output],
        env = {"LANG": "C.UTF-8", "TZ": "UTC"},
        execution_requirements = {"block-network": "1"},
        mnemonic = "SbomJavaBundles",
        progress_message = "Read OSGi bundle metadata for %{label}",
    )
    return [DefaultInfo(files = depset([output]))]

osgi_bundle_sbom = rule(
    implementation = _bundle_sbom_impl,
    attrs = {
        "srcs": attr.label_list(
            allow_files = [".jar"],
            mandatory = True,
            doc = "JAR files or targets that supply OSGi bundle JARs. Each JAR must declare its bundle identity and version.",
        ),
        "_metadata": attr.label(
            default = Label("//private:java_metadata"),
            executable = True,
            cfg = "exec",
        ),
    },
    doc = "Export OSGi identities, original JAR hashes, and main manifest attributes as CycloneDX 1.6. Enable +sbom-cataloger in the Syft configuration.",
)

def _jdk_release_impl(ctx):
    runtime = ctx.attr.jdk
    java = runtime[platform_common.TemplateVariableInfo].variables.get("JAVA")
    files = runtime[DefaultInfo].files
    if not java or not any([file.path == java for file in files.to_list()]):
        fail("The JDK target must declare its JAVA executable.")
    if not any([file.basename in ["javac", "javac.exe"] for file in files.to_list()]):
        fail("The JDK target must declare its javac executable.")
    output = ctx.actions.declare_file(ctx.label.name + "/release")
    args = ctx.actions.args()
    args.add("jdk")
    args.add("--java", java)
    args.add("--output", output)
    ctx.actions.run(
        executable = ctx.attr._metadata[DefaultInfo].files_to_run,
        arguments = [args],
        inputs = files,
        outputs = [output],
        env = {"LANG": "C.UTF-8", "TZ": "UTC"},
        execution_requirements = {"block-network": "1"},
        mnemonic = "SbomJdkRelease",
        progress_message = "Read JDK metadata for %{label}",
    )
    return [DefaultInfo(files = depset([output]))]

jdk_release = rule(
    implementation = _jdk_release_impl,
    attrs = {
        "jdk": attr.label(
            mandatory = True,
            cfg = "exec",
            providers = [platform_common.TemplateVariableInfo],
            doc = "Declared JDK files and a JAVA template variable. The rules_java current_java_runtime target supplies this contract.",
        ),
        "_metadata": attr.label(
            default = Label("//private:java_metadata"),
            executable = True,
            cfg = "exec",
        ),
    },
    doc = "Export the selected JDK vendor and version for the native Syft JVM cataloger. Python inspects the declared JDK without a Java source compiler.",
)
