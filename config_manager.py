from __future__ import annotations

import json
from pathlib import Path
from typing import Any


DEFAULT_CONFIG = {
    "dummy_keywords": ["test", "duplicate"],
    "last_excel_path": "",
    "default_dry_run": True,
    "preserve_existing_second_phone_on_update": True,
}


class ConfigManager:
    def __init__(self, path: str | Path = "config.json") -> None:
        self.path = Path(path)

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            self.save(DEFAULT_CONFIG)
            return dict(DEFAULT_CONFIG)
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            merged = dict(DEFAULT_CONFIG)
            merged.update(data or {})
            # Normalize type safety
            if not isinstance(merged.get("dummy_keywords"), list):
                merged["dummy_keywords"] = list(DEFAULT_CONFIG["dummy_keywords"])
            return merged
        except Exception:
            # Fall back if corrupted
            self.save(DEFAULT_CONFIG)
            return dict(DEFAULT_CONFIG)

    def save(self, data: dict[str, Any]) -> None:
        self.path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
