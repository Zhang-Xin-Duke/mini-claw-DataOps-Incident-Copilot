"""Local JSON-backed storage for the V1 DataOps runtime.

This is intentionally boring storage: deterministic, inspectable, and replaceable.
Production Redis/Kafka/object stores should implement the same repository boundary.
"""

from __future__ import annotations

import json
from pathlib import Path
from threading import RLock
from typing import Any, Iterable

from pydantic import BaseModel


class JsonRepository:
    """Small JSON document repository keyed by a string id."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = RLock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.write_text("{}", encoding="utf-8")

    def _read_all(self) -> dict[str, Any]:
        with self._lock:
            try:
                return json.loads(self.path.read_text(encoding="utf-8") or "{}")
            except json.JSONDecodeError:
                return {}

    def _write_all(self, data: dict[str, Any]) -> None:
        with self._lock:
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
            tmp.replace(self.path)

    def get(self, key: str) -> dict[str, Any] | None:
        return self._read_all().get(key)

    def put(self, key: str, value: BaseModel | dict[str, Any]) -> None:
        data = self._read_all()
        if isinstance(value, BaseModel):
            data[key] = value.model_dump(mode="json")
        else:
            data[key] = value
        self._write_all(data)

    def all(self) -> Iterable[dict[str, Any]]:
        return self._read_all().values()

    def find_one(self, field: str, value: Any) -> dict[str, Any] | None:
        for item in self._read_all().values():
            if item.get(field) == value:
                return item
        return None


class JsonlRepository:
    """Append-only JSONL repository for audit/events."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = RLock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(exist_ok=True)

    def append(self, value: BaseModel | dict[str, Any]) -> None:
        if isinstance(value, BaseModel):
            payload = value.model_dump(mode="json")
        else:
            payload = value
        with self._lock:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(payload, ensure_ascii=False, sort_keys=True))
                f.write("\n")

    def all(self) -> list[dict[str, Any]]:
        with self._lock:
            rows: list[dict[str, Any]] = []
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    rows.append(json.loads(line))
            return rows


class DataOpsStore:
    """Repository bundle used by the incident service."""

    def __init__(self, root: Path | str = "runtime/dataops"):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.incidents = JsonRepository(self.root / "incidents.json")
        self.evidence = JsonRepository(self.root / "evidence.json")
        self.reports = JsonRepository(self.root / "reports.json")
        self.feedback = JsonRepository(self.root / "feedback.json")
        self.rule_suggestions = JsonRepository(self.root / "rule_suggestions.json")
        self.publish_ledger = JsonRepository(self.root / "publish_ledger.json")
        self.outbox = JsonRepository(self.root / "outbox.json")
        self.audit = JsonlRepository(self.root / "audit.jsonl")

