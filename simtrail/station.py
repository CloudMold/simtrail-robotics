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

    @classmethod
    def open(cls, plan_path, evidence_root=None, ledger=None):
        if plan_path is None:
            if evidence_root is not None or ledger is not None:
                raise ValueError("--evidence-root and --ledger require --plan.")
            return None
        from .server import WEB
        plan_path = Path(plan_path).resolve(strict=True)
        root = Path(evidence_root or plan_path.parent).resolve(strict=True)
        db = None if ledger is None else Path(ledger).resolve()
        if not root.is_dir():
            raise ValueError("Evidence root must be a directory.")
        if any(path.is_relative_to(WEB.resolve()) for path in (plan_path, root, db) if path):
            raise ValueError("Keep station inputs and the ledger outside the static site directory.")
        if db == plan_path or (db and db.exists() and not db.is_file()):
            raise ValueError("Select a separate ledger file.")
        plan = read_input(plan_path)
        quality.template(plan)  # validate before accepting connections
        return cls(plan, root, db)

    def describe(self):
        return {"configured": True, "writable": self.ledger is not None,
                "plan": self.plan, "template": quality.template(self.plan)}

    def inspect(self, action, document):
        if not isinstance(document, dict):
            raise ValueError("Expected a JSON object.")
        if action == "evaluate":
            return quality.evaluate(self.plan, document, evidence_root=self.evidence_root)
        if self.ledger is None:
            raise ValueError("Archiving requires a station started with --ledger.")
        options = {"plan": self.plan, "evidence_root": self.evidence_root}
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
