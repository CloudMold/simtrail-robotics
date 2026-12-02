"""Local-only station configuration. Plan and directory choices belong to the operator."""
from dataclasses import dataclass
from pathlib import Path

from . import quality
from .intake import read_input
from .intake_store import history, save, show


@dataclass(frozen=True)
class Station:
    plan: dict
    evidence_root: Path
    ledger: Path | None
    registry: Path | None = None

    @classmethod
    def open(cls, plan_path, evidence_root=None, ledger=None, registry=None):
        if plan_path is None:
            if evidence_root is not None or ledger is not None or registry is not None:
                raise ValueError("Station paths require --plan.")
            return None
        from .server import WEB
        plan_path = Path(plan_path).resolve(strict=True)
        root = Path(evidence_root or plan_path.parent).resolve(strict=True)
        db = None if ledger is None else Path(ledger).resolve()
        registry_path = Path(registry).resolve(strict=True) if registry else None
        if registry_path and (not registry_path.is_file() or registry_path in (plan_path, db)):
            raise ValueError("Select a separate local registration registry.")
        if not root.is_dir():
            raise ValueError("Evidence root must be a directory.")
        if any(path.is_relative_to(WEB.resolve()) for path in (plan_path, root, db, registry_path) if path):
            raise ValueError("Keep station inputs and the ledger outside the static site directory.")
        if db == plan_path or (db and db.exists() and not db.is_file()):
            raise ValueError("Select a separate ledger file.")
        if registry_path is not None:
            from .reader_registry import validate_store
            validate_store(registry_path)
        plan = read_input(plan_path)
        quality.template(plan)  # validate before accepting connections
        return cls(plan, root, db, registry_path)

    def describe(self):
        return {"configured": True, "writable": self.ledger is not None,
                "plan": self.plan, "template": quality.template(self.plan)}

    def inspect(self, action, document):
        if not isinstance(document, dict):
            raise ValueError("Expected a JSON object.")
        if action == "evaluate":
            return quality.evaluate(self.plan, document, evidence_root=self.evidence_root, registry=self.registry)
        if self.ledger is None:
            raise ValueError("Archiving requires a station started with --ledger.")
        options = {"plan": self.plan, "evidence_root": self.evidence_root, "registry": self.registry}
        if action == "run":
            return save(self.ledger, document, **options)
        if action == "retest":
            if (not {"capture", "against"} <= document.keys() or document.keys() - {"capture", "against", "action"}
                    or not isinstance(document["against"], str) or not document["against"]):
                raise ValueError("A retest requires a capture and a prior record.")
            return save(self.ledger, document["capture"], against=document["against"],
                        action_note=document.get("action"), **options)
        raise ValueError("Unknown inspection action.")

    def records(self, unit):
        if not isinstance(unit, str) or not unit.strip():
            raise ValueError("Specify a unit for history.")
        if self.ledger is None or not self.ledger.exists():
            return []
        digest = quality.plan_digest(self.plan)
        return [item for item in history(self.ledger, unit) if item.get("recipe_sha256") == digest]

    def record(self, record_id):
        if not record_id or self.ledger is None:
            raise ValueError("Select a saved record from this plan.")
        record = show(self.ledger, record_id)
        if record["identity"]["recipe_sha256"] != quality.plan_digest(self.plan):
            raise ValueError("Record does not belong to the selected plan.")
        return record
