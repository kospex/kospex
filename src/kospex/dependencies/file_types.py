"""Group dependency files by the type the extractor registry gives them.

Pure: it works on file rows already read from the database.
"""
import os

from kospex.extractors.registry import REGISTRY, Kind, classify

# Kinds recognised but not a package source kospex scans (so not "awaiting a parser").
NOT_A_SOURCE_KINDS = {"sca_config", "lockfile"}
_UNRECOGNISED_LABEL = "Unrecognised files"


def type_label(provider):
    """The type label dependency_file_types() groups a path under."""
    entry = classify(provider or "").extractor
    return entry.label if entry else _UNRECOGNISED_LABEL


def known_type_labels():
    """Every label type_label() can return: the registry's, then the catch-all."""
    labels = []
    for entry in REGISTRY:
        if entry.label not in labels:
            labels.append(entry.label)
    return [*labels, _UNRECOGNISED_LABEL]


def dependency_file_types(files):
    """Group /osi/ dependency files by the registry entry classify() returns,
    so every *.csproj is one row whatever it is called.

    files: file_metadata dicts, each with _repo_id and Provider.
    Returns one dict per type, most files first: label, ecosystem (package
    kinds only), files, repos, parsed ("yes", "no", or "not a package source" for
    scan config and lockfiles) and names, the file names inside it with their own files and repos counts.
    Files matching no entry form one "unrecognised" type.
    """
    types = {}
    for f in files:
        provider = f.get("Provider") or ""
        entry = classify(provider).extractor
        group = types.setdefault(entry.name if entry else None, {"entry": entry, "names": {}})
        name = os.path.basename(provider) or "-"
        group["names"].setdefault(name, []).append(f.get("_repo_id"))

    rows = []
    for group in types.values():
        entry = group["entry"]
        is_package = entry is not None and entry.kind == Kind.PACKAGE
        if entry is not None and entry.scanners:
            parsed = "yes"
        elif entry is not None and entry.kind.value in NOT_A_SOURCE_KINDS:
            # The same rule unsupported_dependency_files() uses for its count, so the
            # table says "no" for exactly the files the "not analysed" warning counts.
            parsed = "not a package source"
        else:
            parsed = "no"
        names = [{"name": name, "files": len(repos), "repos": len(set(repos) - {None})}
                 for name, repos in group["names"].items()]
        all_repos = {r for repos in group["names"].values() for r in repos}
        rows.append({
            "label": entry.label if entry else _UNRECOGNISED_LABEL,
            "ecosystem": entry.package_type if is_package else None,
            "files": sum(n["files"] for n in names),
            "repos": len(all_repos - {None}),
            "parsed": parsed,
            "names": sorted(names, key=lambda n: (-n["files"], n["name"])),
        })
    return sorted(rows, key=lambda r: (-r["files"], r["label"]))
