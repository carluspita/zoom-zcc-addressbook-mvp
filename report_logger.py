from __future__ import annotations

import csv
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any


class CsvRunLogger:
    def __init__(self, logs_dir: str | Path = "logs") -> None:
        self.logs_dir = Path(logs_dir)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.rows: list[dict[str, Any]] = []
        self.last_file: Path | None = None

    def add(self, **kwargs: Any) -> None:
        self.rows.append(kwargs)

    def save(self, prefix: str = "run") -> Path:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = self.logs_dir / f"{prefix}_{ts}.csv"
        all_keys: list[str] = []
        for row in self.rows:
            for k in row.keys():
                if k not in all_keys:
                    all_keys.append(k)
        if not all_keys:
            all_keys = ["message"]

        with path.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=all_keys)
            writer.writeheader()
            for row in self.rows:
                writer.writerow(row)
        self.last_file = path
        return path
