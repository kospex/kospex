"""Read Gradle's dependency lockfiles (#507).

``gradle.lockfile``, ``buildscript-gradle.lockfile`` and
``settings-gradle.lockfile`` list every module Gradle resolved, transitive ones
included, with the configurations that resolve it::

    com.cronutils:cron-utils:9.2.1=mainPmdAuxClasspath,testRuntimeClasspath
    empty=spotbugsPlugins

``is_dev`` means "not in the production closure", and the production closure is
what a production runtime classpath resolves. So a module on one is False and a
module on none is True. That includes compile-only modules, which the
build-file parser (gradle.py) records as False because a build file doesn't
show the classpaths.

A lockfile covers only the configurations the build locks. When it names no
production runtime classpath, not even in ``empty=``, or names a compile
classpath without its runtime one, part of what ships isn't in it: ``is_dev`` is
None for every row that would have been True. ``testRuntimeClasspath`` can't
stand in: it contains the runtime closure, so a module on it may ship.
"""
import os
import re

from kospex.extractors.errors import UnreadableManifest
from kospex.extractors.gradle import _TEST_CONFIGURATION, _read_text, _template

_NAME = r"[^\s:=,]+"
_ENTRY = re.compile(rf"({_NAME}:{_NAME}):({_NAME})=({_NAME}(?:,{_NAME})*)")
_EMPTY = re.compile(rf"empty=((?:{_NAME}(?:,{_NAME})*)?)")
_RUNTIME_CLASSPATH = re.compile(r"runtimeClasspath|.+RuntimeClasspath")
_COMPILE_CLASSPATH = re.compile(r"compileClasspath|.+CompileClasspath")

# These lock the build's own classpath, not the application's.
_BUILD_LOCKFILES = ("buildscript-gradle.lockfile", "settings-gradle.lockfile")


def is_production_configuration(name):
    """Whether a configuration is a runtime classpath that ships.

    IntelliJ's ``intellijPlatform*`` classpaths resolve the IDE a plugin runs
    inside, which the plugin doesn't ship.
    """
    return bool(_RUNTIME_CLASSPATH.fullmatch(name)
                and not _TEST_CONFIGURATION.search(name)
                and not name.startswith("intellijPlatform"))


def _runtime_of(compile_classpath):
    prefix = compile_classpath[:-len("compileClasspath")]
    return prefix + ("RuntimeClasspath" if prefix else "runtimeClasspath")


def _all_runtime_locked(locked):
    """Whether the file covers everything that ships: it locks a production
    runtime classpath, and the one for each compile classpath it locks."""
    return any(map(is_production_configuration, locked)) and all(
        _runtime_of(name) in locked
        for name in locked
        if _COMPILE_CLASSPATH.fullmatch(name)
        and not _TEST_CONFIGURATION.search(name))


def extract_gradle_lockfile(path):
    """One record per locked (module, version).

    Empty list only for a lockfile whose ``empty=`` line is all it has. Raises
    UnreadableManifest for a file that can't be read, a line that is neither an
    entry nor ``empty=``, a control character, or an ``empty=`` that isn't the
    last line: Gradle writes it last, so without it the file is cut off.
    """
    entries = {}
    empty = None
    for number, line in enumerate(_read_text(path).split("\n"), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if empty is not None:
            raise UnreadableManifest(f"{path}:{number}: a line after empty=")
        if not line.isprintable():      # ESC and the like reach a terminal (CWE-150)
            raise UnreadableManifest(
                f"{path}:{number}: control character: {line[:200]!r}")
        if match := _EMPTY.fullmatch(line):
            empty = {c for c in match[1].split(",") if c}
        elif match := _ENTRY.fullmatch(line):
            entries.setdefault((match[1], match[2]), set()).update(match[3].split(","))
        else:
            raise UnreadableManifest(
                f"{path}:{number}: not a Gradle lockfile entry: {line[:200]!r}")

    if empty is None:
        raise UnreadableManifest(f"{path}: no empty= line; the file is cut off")

    build = os.path.basename(path).lower() in _BUILD_LOCKFILES
    locked = empty.union(*entries.values())
    covered = _all_runtime_locked(locked)

    records = []
    for (name, version), configurations in entries.items():
        record = _template()
        record["package_name"] = name
        record["package_version"] = version
        # Not "gradle": that makes a bare version a minimum, as it is in a build
        # file (_constraint_system). A locked version is exact.
        record["ecosystem"] = "maven"
        record["requirements_type"] = "resolved"
        record["declared_scope"] = ",".join(sorted(configurations))
        if build:
            record["is_dev"] = True
        elif any(map(is_production_configuration, configurations)):
            record["is_dev"] = False
        elif covered:
            record["is_dev"] = True
        records.append(record)
    return records
