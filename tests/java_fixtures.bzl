"""Declare SDK fixtures without a Java toolchain dependency."""

def _jdk_fixture_impl(ctx):
    java = ctx.actions.declare_file(ctx.label.name + "/bin/java")
    javac = ctx.actions.declare_file(ctx.label.name + "/bin/javac")
    ctx.actions.write(
        java,
        """#!/bin/bash
set -euo pipefail
if [[ $# != 2 || $1 != -XshowSettings:properties || $2 != -version ]]; then
    exit 17
fi
cat >&2 <<'PROPERTIES'
Property settings:
    java.vendor = Oracle Corporation
    java.version = 25.0.5
    java.runtime.version = 25.0.5+9-LTS
    java.version.date = 2026-10-20
    os.arch = amd64
    os.name = Linux
PROPERTIES
""",
        is_executable = True,
    )
    ctx.actions.write(javac, "#!/bin/bash\nexit 19\n", is_executable = True)
    files = []
    if ctx.attr.include_java:
        files.append(java)
    if ctx.attr.include_compiler:
        files.append(javac)
    return [
        DefaultInfo(files = depset(files)),
        platform_common.TemplateVariableInfo({"JAVA": java.path}),
    ]

jdk_fixture = rule(
    implementation = _jdk_fixture_impl,
    attrs = {
        "include_compiler": attr.bool(default = True),
        "include_java": attr.bool(default = True),
    },
)
