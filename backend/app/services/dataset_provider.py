from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

# tekion_combined root: .../PRAVEX/tekion_combined
TEKION_ROOT = Path(__file__).resolve().parents[3]
# PRAVEX workspace root: .../PRAVEX
PRAVEX_ROOT = TEKION_ROOT.parent

VALID_PROFILES = ("bangalore", "advanced_synthetic", "test_fixture")


class DatasetProfileError(RuntimeError):
    """Raised when a requested dataset profile or root is missing or invalid (fail-closed)."""


def get_active_profile() -> str:
    profile = os.getenv("PRAVEX_DATA_PROFILE", "bangalore").strip().lower()
    if profile not in VALID_PROFILES:
        raise DatasetProfileError(
            f"Unsupported PRAVEX_DATA_PROFILE={profile!r}. Expected one of {VALID_PROFILES}."
        )
    return profile


def get_data_root(profile: str | None = None) -> Path:
    prof = profile or get_active_profile()
    override = os.getenv("PRAVEX_DATA_ROOT", "").strip()
    if override:
        p = Path(override)
        if not p.is_absolute():
            p = (TEKION_ROOT / p).resolve()
        return p
    if prof == "bangalore":
        return TEKION_ROOT / "data"
    if prof == "advanced_synthetic":
        return PRAVEX_ROOT / "data" / "advanced_synthetic"
    if prof == "test_fixture":
        return TEKION_ROOT / "data" / "scenarios"
    raise DatasetProfileError(f"Unsupported profile: {prof}")


class DatasetProvider:
    """Explicit dataset-profile provider that prevents accidental mixing or silent fallback."""

    def __init__(self, profile: str | None = None, data_root: Path | None = None) -> None:
        self.profile = profile or get_active_profile()
        if self.profile not in VALID_PROFILES:
            raise DatasetProfileError(f"Invalid profile {self.profile!r}")
        self.data_root = data_root or get_data_root(self.profile)
        if not self.data_root.exists():
            raise DatasetProfileError(
                f"Data root for profile {self.profile!r} does not exist: {self.data_root}"
            )

    def get_manifest(self) -> dict[str, Any]:
        if self.profile == "bangalore":
            return {
                "dataset_name": "bengaluru_reference",
                "profile": "bangalore",
                "version": "1.0.0",
                "data_root": str(self.data_root),
                "protected_reference": True,
            }
        if self.profile == "test_fixture":
            return {
                "dataset_name": "test_fixture",
                "profile": "test_fixture",
                "version": "1.0.0",
                "data_root": str(self.data_root),
            }
        manifest_path = self.data_root / "manifests" / "dataset_manifest.json"
        if not manifest_path.exists():
            raise DatasetProfileError(
                f"Missing manifest for advanced_synthetic profile at {manifest_path}"
            )
        return json.loads(manifest_path.read_text(encoding="utf-8"))

    def load_processed_entity(self, name: str) -> list[dict[str, Any]] | dict[str, Any]:
        if self.profile != "advanced_synthetic":
            raise DatasetProfileError(
                f"load_processed_entity is only valid for 'advanced_synthetic', got {self.profile!r}"
            )
        path = self.data_root / "processed" / f"{name}.json"
        if not path.exists():
            raise DatasetProfileError(f"Missing processed entity file: {path}")
        return json.loads(path.read_text(encoding="utf-8"))

    def list_advanced_scenarios(self) -> list[dict[str, Any]]:
        if self.profile != "advanced_synthetic":
            return []
        idx_path = self.data_root / "scenarios" / "scenarios_index.json"
        if not idx_path.exists():
            raise DatasetProfileError(f"Missing scenarios_index.json at {idx_path}")
        return json.loads(idx_path.read_text(encoding="utf-8"))

    def load_advanced_scenario(self, scenario_id: str) -> dict[str, Any]:
        if self.profile != "advanced_synthetic":
            raise DatasetProfileError(
                f"Cannot load advanced scenario {scenario_id!r} under profile {self.profile!r}"
            )
        sc_path = self.data_root / "scenarios" / f"{scenario_id}.json"
        if not sc_path.exists():
            raise DatasetProfileError(f"Advanced scenario not found: {sc_path}")
        state = json.loads(sc_path.read_text(encoding="utf-8"))
        state.setdefault("state_version", 1)
        state.setdefault("tenant_id", "tenant-demo")
        state.setdefault("rooftop_id", "roof-demo")
        return state

    def query_repair_orders(
        self,
        *,
        offset: int = 0,
        limit: int = 100,
        dealership_id: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        orders = self.load_processed_entity("repair_orders")
        if not isinstance(orders, list):
            raise DatasetProfileError("repair_orders.json must be a JSON array")
        filtered = orders
        if dealership_id:
            filtered = [o for o in filtered if o.get("dealership_id") == dealership_id]
        if status:
            filtered = [o for o in filtered if o.get("status") == status]
        total = len(filtered)
        page = filtered[offset : offset + limit]
        return {
            "profile": self.profile,
            "total": total,
            "offset": offset,
            "limit": limit,
            "returned": len(page),
            "repair_orders": page,
        }
