"""Build the golden set from its specifications.

From ``backend``::

    python -m tests.golden.generate                    # write resumes/, labels.json, manifest.json
    python -m tests.golden.generate --check            # compare the committed files with a fresh build
    python -m tests.golden.generate --export-dev DIR   # copy the dev split, and nothing else, to DIR

The build is deterministic: specifications are code, hidden months come from
a fixed seed, the reference date is fixed and both renderers pin every
timestamp. Two runs in one environment give identical bytes. Across
environments a DOCX can differ in its compressed bytes (zlib) and any
rendered file can differ with the version of its library, which is why the
manifest records the environment the committed files were rendered in.

Laying out and labelling need nothing but the standard library; rendering
needs reportlab and python-docx, reading back needs pypdf.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any

from . import corpus, edge_cases, labels, layouts
from .document import Document
from .evaluation import LABELS_SCHEMA_VERSION
from .specification import REFERENCE_DATE, SEED, ResumeSpec

GOLDEN_DIR = Path(__file__).resolve().parent
LABELS_FILE = "labels.json"
MANIFEST_FILE = "manifest.json"
RENDERING_LIBRARIES = ("reportlab", "python-docx")

Entry = tuple[ResumeSpec, Document, dict[str, Any]]


@dataclass(frozen=True, slots=True)
class Build:
    """A complete build: the labels and every document, by path relative to the golden directory."""

    labels: dict[str, Any]
    documents: dict[str, bytes]


def compose_all() -> list[Entry]:
    """Lay out and label every resume, and refuse to go on if a specification is unsound."""
    entries: list[Entry] = []
    problems: list[str] = []
    for spec in corpus.RESUMES:
        document = layouts.compose(spec)
        label = labels.build_label(spec, document)
        problems.extend(labels.check_resume(spec, document, label))
        entries.append((spec, document, label))
    problems.extend(labels.check_vocabulary(entries))
    ids = [spec.id for spec, _, _ in entries]
    if len(set(ids)) != len(ids):
        problems.append(f"duplicate resume ids in {ids}")
    if problems:
        raise ValueError("unsound specifications:\n  " + "\n  ".join(problems))
    return entries


def build_labels(entries: Sequence[Entry] | None = None) -> dict[str, Any]:
    """Content of the labels file. Needs no rendering library."""
    entries = compose_all() if entries is None else entries
    return {
        "schema_version": LABELS_SCHEMA_VERSION,
        "reference_date": REFERENCE_DATE.isoformat(),
        "seed": SEED,
        "resumes": [label for _, _, label in entries],
        "edge_cases": [case.label() for case in edge_cases.CASES],
    }


def render(spec: ResumeSpec, document: Document) -> bytes:
    if spec.fmt == "pdf":
        from . import render_pdf

        return render_pdf.render(document)
    if spec.fmt == "docx":
        from . import render_docx

        return render_docx.render(document)
    raise ValueError(f"{spec.id}: unknown format {spec.fmt!r}")


def build() -> Build:
    """Render everything and check each file against its labels."""
    entries = compose_all()
    documents: dict[str, bytes] = {}
    problems: list[str] = []
    for spec, document, label in entries:
        data = render(spec, document)
        problems.extend(labels.check_rendered(label, data))
        documents[spec.file] = data
    for case in edge_cases.CASES:
        documents[case.file] = case.build()
    if problems:
        raise ValueError("rendered files disagree with their labels:\n  " + "\n  ".join(problems))
    return Build(labels=build_labels(entries), documents=documents)


def serialize(content: dict[str, Any]) -> bytes:
    """JSON as it is committed: UTF-8, two-space indent, LF line ends."""
    return (json.dumps(content, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def build_environment() -> dict[str, str]:
    """Everything outside this package that can change a rendered byte."""
    return {
        "python": f"{sys.version_info.major}.{sys.version_info.minor}",
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
        **{name: metadata.version(name) for name in RENDERING_LIBRARIES},
    }


def build_manifest(documents: dict[str, bytes]) -> dict[str, Any]:
    """Checksums of the documents and the environment that produced them."""
    return {
        "rendered_with": build_environment(),
        "documents": {
            path: {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            for path, data in sorted(documents.items())
        },
    }


def write(result: Build, root: Path = GOLDEN_DIR) -> None:
    """Write the build under ``root``, removing documents that no longer belong to it."""
    resumes = root / "resumes"
    if resumes.is_dir():
        for stale in sorted(path for path in resumes.rglob("*") if path.is_file()):
            if stale.relative_to(root).as_posix() not in result.documents:
                stale.unlink()
    for path, data in result.documents.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    (root / LABELS_FILE).write_bytes(serialize(result.labels))
    (root / MANIFEST_FILE).write_bytes(serialize(build_manifest(result.documents)))


def export_split(result: Build, split: str, target: Path) -> list[str]:
    """Write one split on its own: its documents, labels restricted to it, and the scoring module.

    This is what a parser author may be given. Edge cases and the resumes of
    other splits are left out of the labels as well as of the directory.
    """
    resumes = [label for label in result.labels["resumes"] if label["split"] == split]
    restricted = {**result.labels, "resumes": resumes, "edge_cases": []}
    written = []
    for label in resumes:
        destination = target / label["file"]
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(result.documents[label["file"]])
        written.append(label["file"])
    (target / LABELS_FILE).write_bytes(serialize(restricted))
    (target / "evaluation.py").write_bytes((GOLDEN_DIR / "evaluation.py").read_bytes())
    return [*written, LABELS_FILE, "evaluation.py"]


def differences(result: Build, root: Path = GOLDEN_DIR) -> list[str]:
    """How the files under ``root`` differ from the build; empty when they are identical."""
    expected = {
        **result.documents,
        LABELS_FILE: serialize(result.labels),
        MANIFEST_FILE: serialize(build_manifest(result.documents)),
    }
    found = []
    for path, data in sorted(expected.items()):
        target = root / path
        if not target.is_file():
            found.append(f"missing: {path}")
        elif target.read_bytes() != data:
            found.append(f"differs: {path}")
    resumes = root / "resumes"
    if resumes.is_dir():
        for extra in sorted(path for path in resumes.rglob("*") if path.is_file()):
            if extra.relative_to(root).as_posix() not in expected:
                found.append(f"unexpected: {extra.relative_to(root).as_posix()}")
    return found


def main(argv: Sequence[str] | None = None) -> int:
    arguments = argparse.ArgumentParser(description="Build the golden set of resumes.")
    arguments.add_argument("--check", action="store_true", help="compare the files on disk with a fresh build")
    arguments.add_argument("--root", type=Path, default=GOLDEN_DIR, help="directory to write to or to check")
    arguments.add_argument("--export-dev", type=Path, metavar="DIR", help="write only the dev split to DIR")
    options = arguments.parse_args(argv)

    result = build()
    if options.export_dev:
        written = export_split(result, "dev", options.export_dev)
        print(f"exported {len(written)} files of the dev split to {options.export_dev}")
        return 0
    if options.check:
        found = differences(result, options.root)
        for line in found:
            print(line)
        print(f"{len(result.documents)} documents checked, {len(found)} difference(s)")
        return 1 if found else 0
    write(result, options.root)
    total = sum(len(data) for data in result.documents.values())
    print(f"wrote {len(result.documents)} documents ({total / 1024:.0f} KiB) and {LABELS_FILE} to {options.root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
