#!/usr/bin/env python3
"""Validate CV32 packet manifests against repository policy."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path, PurePosixPath


ROOT = Path(__file__).resolve().parents[1]
LOCK_PATH = ROOT / "tools" / "TOOLCHAIN.lock"
MANIFEST_ROOT = ROOT / "athanor_artifacts"
TAXONOMY_SCHEMA = "cv32_claim_taxonomy_v1"
ALLOWED_TAXONOMY_STATUSES = {"evidence_packet", "auxiliary_evidence_manifest"}
NOT_CUSTOMER_READY = "not_customer_ready"
NOT_CLAIMED = "not_claimed"
CHECKED_EQUIV_REPLAY_SCHEMA = "kairos.checked_equiv_replay_closure.v1"
TOP_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*\Z")


def _safe_relative(value: object) -> PurePosixPath | None:
    if not isinstance(value, str) or not value:
        return None
    logical = PurePosixPath(value)
    if logical.is_absolute() or any(part in {"", ".", ".."} for part in logical.parts):
        return None
    return logical


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fail(errors: list[str], message: str) -> None:
    errors.append(message)


def _get_str(mapping: dict[str, object], key: str) -> str | None:
    value = mapping.get(key)
    return value if isinstance(value, str) and value else None


def validate_claim_taxonomy(errors: list[str], rel: Path, data: dict[str, object]) -> None:
    taxonomy = data.get("claim_taxonomy")
    if not isinstance(taxonomy, dict):
        fail(errors, f"{rel}: claim_taxonomy must be an object")
        return

    if taxonomy.get("schema") != TAXONOMY_SCHEMA:
        fail(errors, f"{rel}: claim_taxonomy.schema must be {TAXONOMY_SCHEMA!r}")
    if taxonomy.get("status") not in ALLOWED_TAXONOMY_STATUSES:
        fail(errors, f"{rel}: claim_taxonomy.status must be one of {sorted(ALLOWED_TAXONOMY_STATUSES)!r}")
    if taxonomy.get("promotion_state") != NOT_CUSTOMER_READY:
        fail(errors, f"{rel}: claim_taxonomy.promotion_state must be {NOT_CUSTOMER_READY!r}")

    if data.get("customer_claim_ready") is not False:
        fail(errors, f"{rel}: customer_claim_ready must be false while promotion_state is not_customer_ready")

    for field in ("accepted_optimization", "whole_core", "customer_impact"):
        if taxonomy.get(field) != NOT_CLAIMED:
            fail(errors, f"{rel}: claim_taxonomy.{field} must be {NOT_CLAIMED!r}")

    for field in ("claim_scope", "ppa_scope", "semantic_equivalence_scope"):
        if not _get_str(taxonomy, field):
            fail(errors, f"{rel}: claim_taxonomy.{field} must be a non-empty string")

    boundary = data.get("boundary")
    if not isinstance(boundary, str):
        fail(errors, f"{rel}: boundary must be a string")
    else:
        lowered = boundary.lower()
        if "no accepted" not in lowered:
            fail(errors, f"{rel}: boundary must explicitly say there is no accepted optimization claim")
        if "no whole-core" not in lowered and "no full-core" not in lowered and "not a whole-core claim" not in lowered:
            fail(errors, f"{rel}: boundary must explicitly deny whole/full-core scope")
        if "no customer" not in lowered and "not a customer" not in lowered:
            fail(errors, f"{rel}: boundary must explicitly deny customer impact scope")

    if taxonomy.get("status") == "evidence_packet" and not _get_str(data, "classification"):
        fail(errors, f"{rel}: evidence packet manifests must carry top-level classification")

    if "dual_scope" in str(data.get("schema", "")) or "dual-scope" in str(data.get("boundary", "")).lower():
        if not _get_str(taxonomy, "local_caveat"):
            fail(errors, f"{rel}: dual-scope packets must name claim_taxonomy.local_caveat")


def _validate_replay_artifact(
    errors: list[str], manifest: Path, field: str, record: object
) -> None:
    rel = manifest.relative_to(ROOT)
    if not isinstance(record, dict) or set(record) != {"path", "sha256", "size_bytes"}:
        fail(errors, f"{rel}: {field} must contain exactly path, sha256, and size_bytes")
        return
    logical = record.get("path")
    expected_sha = record.get("sha256")
    expected_size = record.get("size_bytes")
    relative = _safe_relative(logical)
    if relative is None:
        fail(errors, f"{rel}: {field}.path must be a confined relative path")
        return
    artifact = manifest.parent.joinpath(*relative.parts)
    try:
        cursor = manifest.parent
        for part in relative.parts:
            cursor /= part
            if cursor.is_symlink():
                fail(errors, f"{rel}: {field}.path must not traverse symlinks")
                return
        resolved = artifact.resolve(strict=True)
        resolved.relative_to(manifest.parent.resolve())
    except (OSError, ValueError):
        fail(errors, f"{rel}: {field}.path does not resolve inside the packet")
        return
    if artifact.is_symlink() or not resolved.is_file():
        fail(errors, f"{rel}: {field}.path must name a regular non-symlink file")
        return
    actual_size = resolved.stat().st_size
    if not isinstance(expected_size, int) or isinstance(expected_size, bool) or expected_size != actual_size:
        fail(errors, f"{rel}: {field}.size_bytes does not match the packet artifact")
    if not isinstance(expected_sha, str) or expected_sha != sha256(resolved):
        fail(errors, f"{rel}: {field}.sha256 does not match the packet artifact")


def validate_checked_equiv_replay(
    errors: list[str], manifest: Path, data: dict[str, object]
) -> None:
    replay = data.get("replay")
    if replay is None:
        return
    rel = manifest.relative_to(ROOT)
    if not isinstance(replay, dict) or set(replay) != {"schema", "gold", "candidate"}:
        fail(errors, f"{rel}: replay must contain exactly schema, gold, and candidate")
        return
    if replay.get("schema") != CHECKED_EQUIV_REPLAY_SCHEMA:
        fail(errors, f"{rel}: replay.schema must be {CHECKED_EQUIV_REPLAY_SCHEMA!r}")
    for role_name in ("gold", "candidate"):
        role = replay.get(role_name)
        if not isinstance(role, dict) or set(role) != {
            "source",
            "dependencies",
            "include_roots",
            "defines",
            "top",
        }:
            fail(errors, f"{rel}: replay.{role_name} has an invalid closure shape")
            continue
        _validate_replay_artifact(errors, manifest, f"replay.{role_name}.source", role["source"])
        dependencies = role["dependencies"]
        if not isinstance(dependencies, list):
            fail(errors, f"{rel}: replay.{role_name}.dependencies must be ordered JSON array")
        else:
            for index, dependency in enumerate(dependencies):
                _validate_replay_artifact(
                    errors,
                    manifest,
                    f"replay.{role_name}.dependencies[{index}]",
                    dependency,
                )
        include_roots = role["include_roots"]
        if not isinstance(include_roots, list) or not all(
            _safe_relative(item) is not None
            for item in include_roots
        ):
            fail(errors, f"{rel}: replay.{role_name}.include_roots must be relative strings")
        defines = role["defines"]
        if not isinstance(defines, list) or not all(isinstance(item, str) and item for item in defines):
            fail(errors, f"{rel}: replay.{role_name}.defines must be non-empty strings")
        top = role["top"]
        if not isinstance(top, str) or TOP_RE.fullmatch(top) is None:
            fail(errors, f"{rel}: replay.{role_name}.top must be a canonical module name")


def main() -> int:
    errors: list[str] = []
    lock = json.loads(LOCK_PATH.read_text())
    lock_hash = sha256(LOCK_PATH)
    installable_tag = lock["oss_cad_suite"]["installable_release_tag"]
    yosys_prefix = lock["tools"]["yosys"]["version_prefix"]
    liberty = lock["selected_flow"]["liberty"]
    liberty_sha256 = lock["selected_flow"]["liberty_sha256"]

    manifests = sorted(MANIFEST_ROOT.rglob("*manifest*.json"))
    if not manifests:
        fail(errors, "no packet manifests found")

    for manifest in manifests:
        rel = manifest.relative_to(ROOT)
        data = json.loads(manifest.read_text())

        selected_toolchain = data.get("selected_toolchain")
        if not isinstance(selected_toolchain, dict):
            fail(errors, f"{rel}: selected_toolchain must be an object")
        else:
            yosys_version = selected_toolchain.get("yosys_version")
            if not isinstance(yosys_version, str) or not yosys_version.startswith(yosys_prefix):
                fail(errors, f"{rel}: yosys_version must start with {yosys_prefix!r}")
            if selected_toolchain.get("liberty") != liberty:
                fail(errors, f"{rel}: liberty must be {liberty!r}")
            if selected_toolchain.get("liberty_sha256") != liberty_sha256:
                fail(errors, f"{rel}: liberty_sha256 must match tools/TOOLCHAIN.lock")

        toolchain_lock = data.get("toolchain_lock")
        if not isinstance(toolchain_lock, dict):
            fail(errors, f"{rel}: toolchain_lock must be an object")
        else:
            if toolchain_lock.get("path") != "tools/TOOLCHAIN.lock":
                fail(errors, f"{rel}: toolchain_lock.path must be tools/TOOLCHAIN.lock")
            if toolchain_lock.get("sha256") != lock_hash:
                fail(errors, f"{rel}: toolchain_lock.sha256 does not match current lock")
            if toolchain_lock.get("installable_release_tag") != installable_tag:
                fail(errors, f"{rel}: toolchain_lock.installable_release_tag must be {installable_tag!r}")

        validate_claim_taxonomy(errors, rel, data)
        validate_checked_equiv_replay(errors, manifest, data)

    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1

    print(f"validated {len(manifests)} packet manifests against {LOCK_PATH.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
