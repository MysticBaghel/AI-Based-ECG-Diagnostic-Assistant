#!/usr/bin/env python3
"""Extract the five trained model artifacts into ``ml/models/``.

The repository keeps the original ZIPs at the project root (ignored by git) and
does not commit the weights. This script unpacks the single ``.keras`` export
named in ``ml/registry.json`` for each model, verifies its SHA-256 against the
registry, and leaves the model's own ``config.json`` next to it for debugging.

Usage:
    python scripts/prepare_models.py            # extract and verify
    python scripts/prepare_models.py --force    # overwrite existing files
    python scripts/prepare_models.py --check    # verify only, never write

Exit code 0 means every artifact is present and matches its recorded hash.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY_PATH = ROOT / "ml" / "registry.json"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_registry() -> dict:
    return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))


def extract_member(archive: zipfile.ZipFile, member: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with archive.open(member) as source, target.open("wb") as destination:
        while True:
            block = source.read(1024 * 1024)
            if not block:
                break
            destination.write(block)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="overwrite existing artifacts")
    parser.add_argument("--check", action="store_true", help="verify only; never write")
    args = parser.parse_args(argv)

    registry = load_registry()
    root = ROOT / registry.get("artifact_root", "ml/models")
    failures: list[str] = []

    for model in registry["models"]:
        model_id = model["id"]
        archive_path = ROOT / model["archive"]
        target = root / model_id / model["artifact"]
        expected = model["sha256"]

        if args.check:
            if not target.exists():
                failures.append(f"{model_id}: missing {target.relative_to(ROOT)}")
                continue
            actual = sha256(target)
            if actual != expected:
                failures.append(
                    f"{model_id}: sha256 mismatch (expected {expected[:12]}…, got {actual[:12]}…)"
                )
            else:
                print(f"ok    {model_id:8s} {target.relative_to(ROOT)}")
            continue

        if target.exists() and not args.force:
            actual = sha256(target)
            if actual == expected:
                print(f"ok    {model_id:8s} already extracted")
                continue
            failures.append(
                f"{model_id}: existing file has the wrong hash; rerun with --force"
            )
            continue

        if not archive_path.exists():
            failures.append(f"{model_id}: archive not found: {archive_path.name}")
            continue

        try:
            with zipfile.ZipFile(archive_path) as archive:
                names = set(archive.namelist())
                if model["artifact"] not in names:
                    failures.append(
                        f"{model_id}: {model['artifact']} is not inside {archive_path.name}"
                    )
                    continue
                print(f"…     {model_id:8s} extracting {model['artifact']}")
                extract_member(archive, model["artifact"], target)
                for auxiliary in ("config.json", "evaluation.json", "rr_scaler.json"):
                    if auxiliary in names:
                        extract_member(archive, auxiliary, target.parent / auxiliary)
        except zipfile.BadZipFile:
            failures.append(f"{model_id}: {archive_path.name} is not a valid ZIP")
            continue

        actual = sha256(target)
        if actual != expected:
            failures.append(
                f"{model_id}: sha256 mismatch after extraction "
                f"(expected {expected[:12]}…, got {actual[:12]}…)"
            )

    if failures:
        print("\nFAILED:", file=sys.stderr)
        for failure in failures:
            print(f"  - {failure}", file=sys.stderr)
        return 1

    print(f"\nAll five artifacts are ready under {root.relative_to(ROOT)}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
