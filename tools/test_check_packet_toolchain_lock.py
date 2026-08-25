#!/usr/bin/env python3
"""Negative tests for the checked-equivalence packet validator."""

from __future__ import annotations

import copy
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import check_packet_toolchain_lock as validator


class CheckedEquivReplayValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.packet = self.root / "packet"
        self.packet.mkdir()
        self.manifest = self.packet / "manifest.json"
        self.manifest.write_text("{}\n", encoding="utf-8")
        self.gold = self.packet / "gold.v"
        self.candidate = self.packet / "candidate.v"
        self.gold.write_text("module gold; endmodule\n", encoding="utf-8")
        self.candidate.write_text("module candidate; endmodule\n", encoding="utf-8")
        self.payload = {
            "replay": {
                "schema": validator.CHECKED_EQUIV_REPLAY_SCHEMA,
                "gold": self._role("gold.v", "gold", self.gold),
                "candidate": self._role("candidate.v", "candidate", self.candidate),
            }
        }
        self.root_patch = mock.patch.object(validator, "ROOT", self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)

    @staticmethod
    def _role(path: str, top: str, source: Path) -> dict[str, object]:
        content = source.read_bytes()
        return {
            "source": {
                "path": path,
                "sha256": hashlib.sha256(content).hexdigest(),
                "size_bytes": len(content),
            },
            "dependencies": [],
            "include_roots": [],
            "defines": [],
            "top": top,
        }

    def validate(self, payload: dict[str, object]) -> list[str]:
        errors: list[str] = []
        validator.validate_checked_equiv_replay(errors, self.manifest, payload)
        return errors

    def test_valid_bound_closure_passes(self) -> None:
        self.assertEqual(self.validate(self.payload), [])

    def test_source_byte_drift_is_rejected(self) -> None:
        self.candidate.write_text("module candidate; wire drift; endmodule\n", encoding="utf-8")

        errors = self.validate(self.payload)

        self.assertTrue(any("candidate.source.size_bytes" in error for error in errors))
        self.assertTrue(any("candidate.source.sha256" in error for error in errors))

    def test_parent_path_escape_is_rejected(self) -> None:
        payload = copy.deepcopy(self.payload)
        payload["replay"]["gold"]["source"]["path"] = "../outside.v"  # type: ignore[index]

        errors = self.validate(payload)

        self.assertTrue(any("gold.source.path must be a confined relative path" in error for error in errors))

    def test_symlinked_source_is_rejected(self) -> None:
        link = self.packet / "gold-link.v"
        link.symlink_to(self.gold.name)
        payload = copy.deepcopy(self.payload)
        payload["replay"]["gold"]["source"]["path"] = link.name  # type: ignore[index]

        errors = self.validate(payload)

        self.assertTrue(any("gold.source.path must not traverse symlinks" in error for error in errors))

    def test_invalid_top_and_define_shapes_are_rejected(self) -> None:
        payload = copy.deepcopy(self.payload)
        payload["replay"]["candidate"]["top"] = "candidate; read_verilog /tmp/x"  # type: ignore[index]
        payload["replay"]["candidate"]["defines"] = [""]  # type: ignore[index]

        errors = self.validate(payload)

        self.assertTrue(any("candidate.top must be a canonical module name" in error for error in errors))
        self.assertTrue(any("candidate.defines must be non-empty strings" in error for error in errors))


if __name__ == "__main__":
    unittest.main()
