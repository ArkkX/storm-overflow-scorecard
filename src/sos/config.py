"""Project paths and source configuration."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "sources.yaml"


@dataclass
class Settings:
    raw: dict
    data_dir: Path = field(default_factory=lambda: ROOT / "data")
    companies: list[str] = field(default_factory=list)

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def parquet_dir(self) -> Path:
        return self.data_dir / "parquet"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "warehouse.duckdb"

    def section(self, name: str) -> dict:
        return self.raw[name]

    def company_from_filename(self, name: str) -> str | None:
        low = name.lower()
        for needle, code in self.raw["file_name_company"].items():
            if needle in low:
                return code
        return None

    def in_scope(self, code: str | None) -> bool:
        return code is not None and (not self.companies or code in self.companies)


def load_settings(companies: str | None = None, data_dir: Path | None = None,
                  config_path: Path = CONFIG_PATH) -> Settings:
    raw = yaml.safe_load(config_path.read_text())
    s = Settings(raw=raw)
    if data_dir is not None:
        s.data_dir = Path(data_dir)
    if companies is None:
        s.companies = list(raw["companies"])
    elif companies.strip().lower() == "all":
        s.companies = list(raw["company_names"])
    else:
        s.companies = [c.strip().upper() for c in companies.split(",") if c.strip()]
    return s
