"""Tests for the Gradle lockfile reader (#507).

The forms tested here come from 57 lockfiles in five public repositories; see
changes/202611-gradle-lockfile-parser.md.
"""
import pytest

from kospex.extractors.errors import UnreadableManifest
from kospex.extractors.gradle import _template
from kospex.extractors.gradlelock import (
    extract_gradle_lockfile,
    is_production_configuration,
)

HEADER = (
    "# This is a Gradle generated file for dependency locking.\n"
    "# Manual edits can break the build and are not advised.\n"
    "# This file is expected to be part of source control.\n"
)


def _lock(tmp_path, body, name="gradle.lockfile"):
    path = tmp_path / name
    path.write_bytes((HEADER + body).encode("utf-8"))
    return str(path)


class TestRecords:

    def test_entry_fields(self, tmp_path):
        [r] = extract_gradle_lockfile(_lock(
            tmp_path,
            "com.cronutils:cron-utils:9.2.1=testRuntimeClasspath,mainPmdAuxClasspath\n"
            "empty=runtimeClasspath\n"))
        assert r["package_name"] == "com.cronutils:cron-utils"
        assert r["package_version"] == "9.2.1"
        assert r["ecosystem"] == "maven"
        assert r["requirements_type"] == "resolved"
        assert r["declared_scope"] == "mainPmdAuxClasspath,testRuntimeClasspath"
        assert r["is_optional"] is None
        assert r["runs_install_script"] is None

    def test_template_matches_get_package_template(self, tmp_path):
        from kospex_dependencies import KospexDependencies
        expected = set(KospexDependencies().get_package_template())
        [r] = extract_gradle_lockfile(_lock(tmp_path, "g:a:1=runtimeClasspath\nempty=\n"))
        assert set(r) == set(_template()) == expected

    def test_a_locked_version_is_pinned_not_a_minimum(self, tmp_path):
        """A bare version is a floor in a Gradle build file, exact in a lockfile."""
        from kospex_dependencies import KospexDependencies
        from kospex.extractors.constraints import classify_constraint
        [r] = extract_gradle_lockfile(_lock(tmp_path, "g:a:1.0=runtimeClasspath\nempty=\n"))
        system = KospexDependencies._constraint_system(r, "maven")
        assert classify_constraint(r["package_version"], system) == ("pinned", "")

    def test_two_versions_of_a_module_are_two_records(self, tmp_path):
        records = extract_gradle_lockfile(_lock(
            tmp_path, "g:a:1=runtimeClasspath\ng:a:2=testRuntimeClasspath\nempty=\n"))
        assert [(r["package_version"], r["is_dev"]) for r in records] == [
            ("1", False), ("2", True)]

    @pytest.mark.parametrize("first,second", [
        ("checkstyle", "runtimeClasspath"), ("runtimeClasspath", "checkstyle")])
    def test_duplicate_coordinate_merges_configurations(self, tmp_path, first, second):
        [r] = extract_gradle_lockfile(_lock(
            tmp_path, f"g:a:1={first}\ng:a:1={second}\nempty=\n"))
        assert r["declared_scope"] == "checkstyle,runtimeClasspath"
        assert r["is_dev"] is False

    def test_crlf_line_endings(self, tmp_path):
        [r] = extract_gradle_lockfile(_lock(
            tmp_path, "g:a:1=checkstyle,runtimeClasspath\r\nempty=\r\n"))
        assert r["declared_scope"] == "checkstyle,runtimeClasspath"
        assert r["is_dev"] is False

    def test_blank_lines_are_skipped(self, tmp_path):
        records = extract_gradle_lockfile(_lock(
            tmp_path, "\ng:a:1=runtimeClasspath\n   \nempty=\n\n"))
        assert len(records) == 1


class TestIsDev:

    @pytest.mark.parametrize("configurations,is_dev", [
        ("runtimeClasspath", False),
        ("compileClasspath,runtimeClasspath", False),
        ("releaseRuntimeClasspath", False),
        ("productionRuntimeClasspath", False),
        ("testRuntimeClasspath,runtimeClasspath", False),
        ("compileClasspath", True),                    # compile-only, e.g. Lombok
        ("testRuntimeClasspath", True),
        ("debugUnitTestRuntimeClasspath", True),
        ("debugAndroidTestRuntimeClasspath", True),
        ("functionalTestRuntimeClasspath", True),
        ("testFixturesRuntimeClasspath", True),
        ("intellijPlatformRuntimeClasspath", True),
        ("intellijPlatformTestRuntimeClasspath_runLocalIde", True),
        ("jvmTestRuntimeClasspathForLint", True),
        ("checkstyle,pmd,spotbugs", True),
        ("dokkaHtmlRuntime", True),
        ("annotationProcessor", True),
    ])
    def test_from_configurations(self, tmp_path, configurations, is_dev):
        records = extract_gradle_lockfile(_lock(
            tmp_path, f"g:a:1={configurations}\ng:z:1=runtimeClasspath\nempty=\n"))
        assert records[0]["is_dev"] is is_dev

    @pytest.mark.parametrize("configurations", [
        "compileClasspath,testRuntimeClasspath",   # an implementation dependency
        "testRuntimeClasspath",                    # may be a runtimeOnly one
        "pmd",
    ])
    def test_unknown_when_no_production_runtime_classpath_is_locked(
            self, tmp_path, configurations):
        """13 of 15 Netflix/maestro lockfiles: nothing says what ships."""
        [r] = extract_gradle_lockfile(_lock(
            tmp_path, f"g:a:1={configurations}\nempty=annotationProcessor\n"))
        assert r["is_dev"] is None

    def test_an_empty_runtime_classpath_is_locked(self, tmp_path):
        [r] = extract_gradle_lockfile(_lock(
            tmp_path, "g:a:1=compileClasspath\nempty=pmd,runtimeClasspath\n"))
        assert r["is_dev"] is True

    @pytest.mark.parametrize("name", [
        "buildscript-gradle.lockfile", "settings-gradle.lockfile"])
    @pytest.mark.parametrize("configuration", ["classpath", "runtimeClasspath"])
    def test_the_builds_own_classpath_is_dev(self, tmp_path, name, configuration):
        [r] = extract_gradle_lockfile(_lock(
            tmp_path, f"g:a:1={configuration}\nempty=\n", name=name))
        assert r["is_dev"] is True

    def test_is_production_configuration_needs_the_whole_name(self):
        assert is_production_configuration("runtimeClasspath")
        assert not is_production_configuration("RuntimeClasspath")
        assert not is_production_configuration("runtimeClasspathElements")


class TestEmptyAndUnreadable:

    @pytest.mark.parametrize("body", ["empty=\n", "empty=incomingCatalogForLibs0\n"])
    def test_only_an_empty_line_is_genuinely_empty(self, tmp_path, body):
        assert extract_gradle_lockfile(_lock(tmp_path, body)) == []

    @pytest.mark.parametrize("body", [
        "not a lockfile line\n",
        "g:a:1.0:jdk8=runtimeClasspath\n",
        "g:a=runtimeClasspath\n",
        "g:a:1.0=\n",
        "g:a:1.0=runtimeClasspath,\n",
        "g:a:1.0=runtimeClasspath,,pmd\n",
        "g:a:1.0\n",
        "<<<<<<< HEAD\ng:a:1.0=runtimeClasspath\n=======\n"
        "g:a:1.1=runtimeClasspath\n>>>>>>> x\n",
        "empty=\nempty=\n",
        "",                                            # cut off after the header
    ])
    def test_raises(self, tmp_path, body):
        with pytest.raises(UnreadableManifest):
            extract_gradle_lockfile(_lock(tmp_path, body))

    def test_zero_byte_file_raises(self, tmp_path):
        path = tmp_path / "gradle.lockfile"
        path.touch()
        with pytest.raises(UnreadableManifest):
            extract_gradle_lockfile(str(path))

    def test_directory_raises(self, tmp_path):
        with pytest.raises(UnreadableManifest):
            extract_gradle_lockfile(str(tmp_path))

    def test_non_utf8_raises(self, tmp_path):
        path = tmp_path / "gradle.lockfile"
        path.write_bytes(b"g:caf\xe9:1=runtimeClasspath\nempty=\n")
        with pytest.raises(UnreadableManifest):
            extract_gradle_lockfile(str(path))

    @pytest.mark.parametrize("body", [
        "g:a:1=compileClasspath,runtimeClasspath\n",             # between lines
        "g:a:1=compileClasspath,runtimeClasspath\ng:b:1=compileClasspath,run",
        "empty=\ng:a:1=runtimeClasspath\n",
    ])
    def test_empty_line_must_come_last(self, tmp_path, body):
        """Gradle writes it last, so without it the file is cut off."""
        with pytest.raises(UnreadableManifest):
            extract_gradle_lockfile(_lock(tmp_path, body))

    @pytest.mark.parametrize("code", [0x00, 0x1B, 0x202E])
    @pytest.mark.parametrize("line", ["g:a{}:1=x", "g:a:1{}=x", "g:a:1=x{}"])
    def test_control_and_format_characters_raise(self, tmp_path, code, line):
        with pytest.raises(UnreadableManifest):
            extract_gradle_lockfile(_lock(
                tmp_path, line.format(chr(code)) + "z\nempty=\n"
                if line.endswith("{}") else line.format(chr(code)) + "\nempty=\n"))


class TestPartlyLocked:
    """Some production variant's runtime classpath isn't locked, so "on none of
    the locked ones" doesn't mean "doesn't ship"."""

    @pytest.mark.parametrize("configurations,other", [
        ("compileClasspath,testRuntimeClasspath", "jmhRuntimeClasspath"),
        ("testRuntimeClasspath", "jmhRuntimeClasspath"),
        ("releaseCompileClasspath", "debugRuntimeClasspath"),
    ])
    def test_unknown(self, tmp_path, configurations, other):
        records = extract_gradle_lockfile(_lock(
            tmp_path, f"g:a:1={configurations}\ng:z:1={other}\n"
                      "empty=compileClasspath\n"))
        assert [r["is_dev"] for r in records] == [None, False]

    def test_an_unlocked_test_runtime_classpath_does_not_matter(self, tmp_path):
        records = extract_gradle_lockfile(_lock(
            tmp_path, "g:a:1=testCompileClasspath\n"
                      "g:z:1=compileClasspath,runtimeClasspath\nempty=\n"))
        assert [r["is_dev"] for r in records] == [True, False]

    def test_a_hyphenated_runtime_classpath_is_production(self):
        assert is_production_configuration("my-appRuntimeClasspath")


class TestDevNeedsEvidence:
    """A build can ship any configuration, so only names known not to ship make
    a module dev. SonarSource/sonarlint-intellij ships `sqplugins` and `sloop`."""

    def _is_dev(self, tmp_path, configurations):
        return extract_gradle_lockfile(_lock(
            tmp_path, f"g:a:1={configurations}\ng:z:1=runtimeClasspath\nempty=\n"
        ))[0]["is_dev"]

    @pytest.mark.parametrize("configurations", [
        "sqplugins",
        "sloop",
        "sqplugins,testRuntimeClasspath",              # every name must be known
        "pmd,sloop",
        "intellijPlatformComposedJar",                 # what goes in the plugin
        "intellijPlatformSandboxRuntimeClasspath",
        "implementationDependenciesMetadata",
        "pmdRules",                                    # tool names match whole
        "myspotbugs",
        "Checkstyle",
        "dokkaBundle",
        "testnetReleaseRuntimeClasspath",              # an Android flavor
        "testnetReleaseBundle",
    ])
    def test_unknown(self, tmp_path, configurations):
        assert self._is_dev(tmp_path, configurations) is None

    @pytest.mark.parametrize("configurations", [
        "compileClasspath", "compileOnlyDependenciesMetadata",
        "annotationProcessor", "debugAnnotationProcessor", "testAnnotationProcessor",
        "checkstyle", "pmd", "mainPmdAuxClasspath", "spotbugs", "spotbugsSlf4j",
        "spotbugsPlugins", "spotless865459188", "detekt", "animalsniffer",
        "jacocoAgent", "jacocoAnt", "koverJvmAgent", "koverJvmReporter",
        "dokkaHtmlPlugin", "dokkaGfmPartialRuntime", "bcv-rt-jvm-cp-resolver",
        "kotlinCompilerClasspath", "kotlinCompilerPluginClasspathMain",
        "kotlinBuildToolsApiClasspath", "kotlinKlibCommonizerClasspath",
        "kotlinAbiValidationCompatClasspath", "kotlinInternalAbiValidation",
        "kotlinBouncyCastleConfiguration", "swiftExportClasspathResolvable",
        "intellijPlatformJavaCompiler", "intellijPluginVerifier",
        "marketplaceZipSigner", "composeHotReloadAgent",
        "_internal-unified-test-platform-core",
        "compileClasspath,pmd,testRuntimeClasspath",
    ])
    def test_dev(self, tmp_path, configurations):
        assert self._is_dev(tmp_path, configurations) is True

    def test_a_flavor_named_like_a_test_needs_its_runtime_classpath(self, tmp_path):
        records = extract_gradle_lockfile(_lock(
            tmp_path, "g:a:1=testnetReleaseCompileClasspath\n"
                      "g:z:1=runtimeClasspath\nempty=\n"))
        assert records[0]["is_dev"] is None

    def test_a_runtime_classpath_wins_over_an_unknown_name(self, tmp_path):
        assert self._is_dev(tmp_path, "runtimeClasspath,sloop") is False
