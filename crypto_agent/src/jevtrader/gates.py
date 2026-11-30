from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from .config import ROOT, sha256_file
from .jev_schema import validate_schema

GATES_DIR = ROOT / "docs" / "gates"
SCHEMAS_DIR = ROOT / "config" / "schemas"
ACTIVE_POINTER = SCHEMAS_DIR / "ACTIVE"

PHASES = {
    "phase1-spec": ["docs/00_spec.md"],
    "phase2-architecture": ["docs/01_architecture.md"],
    "phase3-plan": ["docs/02_plan.md"],
    "phase4-build": ["src", "tests"],
    "phase5-review": ["docs/04_review.md"],
    "phase6-ship": ["config/risk.toml", "src"],
    "nightly-schema": ["config/risk.toml"],
}


def tree_sha256(path: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(path.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            h.update(str(p.relative_to(path)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def artifact_hashes(name: str) -> dict[str, str]:
    out = {}
    for rel in PHASES[name]:
        p = ROOT / rel
        out[rel] = tree_sha256(p) if p.is_dir() else sha256_file(p)
    return out


def approve(name: str, operator: str, note: str = "") -> Path:
    if name not in PHASES:
        raise ValueError(f"unknown gate {name}; known: {sorted(PHASES)}")
    if not operator.strip():
        raise ValueError("operator name required")
    GATES_DIR.mkdir(parents=True, exist_ok=True)
    path = GATES_DIR / f"{name}.approved.json"
    path.write_text(json.dumps({
        "gate": name, "approved_by": operator, "note": note,
        "approved_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "artifacts": artifact_hashes(name),
    }, indent=1))
    return path


def check(name: str) -> tuple[bool, str]:
    path = GATES_DIR / f"{name}.approved.json"
    if not path.exists():
        return False, f"{name}: not approved"
    rec = json.loads(path.read_text())
    now = artifact_hashes(name)
    changed = [k for k, v in now.items() if rec["artifacts"].get(k) != v]
    if changed:
        return False, f"{name}: changed since approval: {changed}"
    return True, f"{name}: approved by {rec['approved_by']} at {rec['approved_at']}"


def active_schema_path(default: Path) -> Path:
    if ACTIVE_POINTER.exists():
        p = SCHEMAS_DIR / ACTIVE_POINTER.read_text().strip()
        if p.exists():
            return p
    return default


def ship_schema(proposal: Path, operator_approved: bool = False) -> Path:
    """Install a reviewed schema proposal. Needs the nightly-schema gate or an explicit operator approval."""
    ok, why = check("nightly-schema")
    if not (ok or operator_approved):
        raise PermissionError(f"schema not shipped: {why}")
    data = json.loads(proposal.read_text())
    validate_schema(data)
    dest = SCHEMAS_DIR / f"candidates.v{data['version']}.json"
    if dest.exists():
        raise FileExistsError(dest)
    shutil.copyfile(proposal, dest)
    ACTIVE_POINTER.write_text(dest.name + "\n")
    return dest
