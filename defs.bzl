"""Generate native Syft documents from declared lockfiles."""

load("//private:java.bzl", _jdk_release = "jdk_release", _maven_sbom_inputs = "maven_sbom_inputs", _osgi_bundle_sbom = "osgi_bundle_sbom")
load("//private:rules.bzl", _sbom = "sbom")

sbom = _sbom
jdk_release = _jdk_release
maven_sbom_inputs = _maven_sbom_inputs
osgi_bundle_sbom = _osgi_bundle_sbom
