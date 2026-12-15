"""Runtime configuration. Defaults enforce Phase 2.0 restrictions."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path


class InsecureConfigError(RuntimeError):
    pass


@dataclass
class Config:
    db_path: str = "data/pharma_vision.sqlite3"
    storage_dir: str = "data/private-images"  # never web-served directly
    secret: str = ""  # HMAC key for signed URLs; PHARMA_SECRET, persistent in prod
    environment: str = "development"  # PHARMA_ENV; 'production' enforces secrets
    signed_url_ttl_seconds: int = 300
    session_ttl_seconds: int = 8 * 3600
    retention_days: int = 30
    retention_sweep_seconds: int = 3600  # scheduled retention mechanism
    max_image_bytes: int = 10 * 1024 * 1024
    max_request_bytes: int = 16 * 1024 * 1024  # strict HTTP body limit
    max_image_dimension: int = 8000  # px per side
    max_image_pixels: int = 40_000_000
    synthetic_only: bool = True
    external_providers_enabled: bool = False
    # Phase 2.3.1: optional path to the full drug name index JSON
    # (not bundled; absent/unreadable -> seed catalog fallback).
    name_index_path: str | None = None

    def validate(self) -> None:
        if self.environment == "production":
            if not self.secret or len(self.secret) < 32:
                raise InsecureConfigError(
                    "PHARMA_ENV=production requires a persistent PHARMA_SECRET "
                    "of at least 32 characters; refusing to start insecurely.")
            if self.secret in ("change-me", "secret", "test-secret"):
                raise InsecureConfigError("PHARMA_SECRET is a known placeholder.")

    @classmethod
    def from_env(cls) -> "Config":
        cfg = cls(
            db_path=os.environ.get("PHARMA_DB", cls.db_path),
            storage_dir=os.environ.get("PHARMA_STORAGE", cls.storage_dir),
            secret=os.environ.get("PHARMA_SECRET", ""),
            environment=os.environ.get("PHARMA_ENV", "development"),
            signed_url_ttl_seconds=int(os.environ.get("PHARMA_SIGNED_TTL", "300")),
            retention_days=int(os.environ.get("PHARMA_RETENTION_DAYS", "30")),
            retention_sweep_seconds=int(os.environ.get("PHARMA_RETENTION_SWEEP_SECONDS", "3600")),
            max_request_bytes=int(os.environ.get("PHARMA_MAX_REQUEST_BYTES", str(16 * 1024 * 1024))),
            max_image_bytes=int(os.environ.get("PHARMA_MAX_IMAGE_BYTES", str(10 * 1024 * 1024))),
            name_index_path=os.environ.get("PHARMA_NAME_INDEX") or "data/name-index-egypt.json.gz",
        )
        cfg.validate()  # fail safely before generating any ephemeral secret
        if not cfg.secret:
            # Development only: ephemeral per-process secret.
            cfg.secret = secrets.token_hex(32)
        Path(cfg.db_path).parent.mkdir(parents=True, exist_ok=True)
        Path(cfg.storage_dir).mkdir(parents=True, exist_ok=True)
        return cfg
