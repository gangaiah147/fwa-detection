"""Live thresholds in the database (spec 006 FR-606 to FR-608).

`config/thresholds.json` is the reviewed default in Git. Its tunable sections are copied into
`config_values`, one row per leaf, on first start and whenever the file's `version` changes (FR-619):

    path                               value_json
    bands.high                         70
    rules.R3_EM_UPCODING.z_threshold   3.0
    category_map.FRAUD                 ["R1_DUPLICATE_ALTERED", ...]

`load` rebuilds the nested config from those rows plus the file-only keys (`version`, `runtime`,
`population`), validates it, and sets `version`:
    - the file's version when the rows equal the file, or
    - `<file version>+db.<N>`, where N is the `config_versions` row holding a snapshot of these values.
"""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fwa_agent.config import ConfigError, validate_config
from fwa_agent.db import Database

TUNABLE_SECTIONS: tuple[str, ...] = (
    "intake", "peer", "anomaly", "bands", "risk_score", "rules", "category_map", "category_precedence",
)


# ---- nested dict <-> flat rows

def flatten(config: dict) -> dict[str, Any]:
    """Leaves of the tunable sections keyed by dotted path. Lists are leaves, kept whole."""
    flat: dict[str, Any] = {}

    def walk(prefix: str, node: Any) -> None:
        if isinstance(node, dict):
            for key, child in node.items():
                walk(f"{prefix}.{key}", child)
        else:
            flat[prefix] = node

    for section in TUNABLE_SECTIONS:
        if section in config:
            walk(section, config[section])
    return flat


def unflatten(flat: dict[str, Any]) -> dict[str, Any]:
    """Nested dict from dotted paths. Raises ConfigError when one path is a leaf and another nests
    under it, for example `bands.high` and `bands.high.x` (FR-620)."""
    nested: dict[str, Any] = {}
    for path in sorted(flat):
        *parents, leaf = path.split(".")
        node = nested
        for depth, key in enumerate(parents, start=1):
            child = node.setdefault(key, {})
            if not isinstance(child, dict):
                leaf_path = ".".join(parents[:depth])
                raise ConfigError(f"{path}: conflicts with {leaf_path}, which holds a value, not nested keys")
            node = child
        if isinstance(node.get(leaf), dict):
            raise ConfigError(f"{path}: conflicts with the keys nested under it")
        node[leaf] = flat[path]
    return nested


# ---- the file

def read_file(path: Path | str) -> dict:
    """Parse and validate a thresholds file. Raises ConfigError with the JSON position or the bad key."""
    try:
        with open(path, encoding="utf-8") as f:
            config = json.load(f)
    except OSError as exc:
        raise ConfigError(f"config file: cannot read {Path(path).name}: {exc.strerror}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"config file: {exc.msg}: line {exc.lineno} column {exc.colno}") from exc
    if not isinstance(config, dict):
        raise ConfigError("config file: top level must be a JSON object")
    return validate_config(config)


# ---- database

SEED_VERSION_KEY = "config_seed_version"


def seeded_version(db: Database) -> str | None:
    row = db.fetch_one("SELECT value FROM meta WHERE key = ?", (SEED_VERSION_KEY,))
    return row[0] if row else None


def seed_from_file(db: Database, file_config: dict) -> int:
    """Seed `config_values` from the file unless the file's version already seeded it (FR-619).

    Returns rows written, or 0 when the database already holds this file version (live edits kept).
    """
    if db.count("config_values") and seeded_version(db) == file_config["version"]:
        return 0
    return reseed(db, file_config)


def reseed(db: Database, file_config: dict) -> int:
    """Replace every live value with the file's, and record the file version. One transaction."""
    rows = [(path, json.dumps(value)) for path, value in flatten(file_config).items()]
    with db.transaction() as conn:
        db.replace_rows("config_values", ("path", "value_json"), rows)
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (SEED_VERSION_KEY, file_config["version"]))
    return len(rows)


def live_values(db: Database) -> dict[str, Any]:
    """The rows of `config_values`. Raises ConfigError for a path outside the tunable sections (FR-620)."""
    values = {path: json.loads(value) for path, value in db.fetch_all("SELECT path, value_json FROM config_values")}
    for path in sorted(values):
        if path.split(".")[0] not in TUNABLE_SECTIONS:
            raise ConfigError(f"{path}: not a tunable config path (sections: {', '.join(TUNABLE_SECTIONS)})")
    return values


def load(db: Database, file_config: dict) -> dict:
    """The validated config the pipeline runs with. Raises ConfigError naming the bad key."""
    values = live_values(db)
    config = {key: copy.deepcopy(value) for key, value in file_config.items() if key not in TUNABLE_SECTIONS}
    config.update(unflatten(values))
    validate_config(config)
    config["version"] = _version(db, file_config, values, config)
    return config


def _version(db: Database, file_config: dict, values: dict[str, Any], config: dict) -> str:
    base = file_config["version"]
    if values == flatten(file_config):
        return base
    sha = _sha({"base_version": base, "values": values})
    row = db.fetch_one("SELECT id FROM config_versions WHERE content_sha = ?", (sha,))
    if row is not None:  # known values: a plain read, no write lock (FR-625)
        return f"{base}+db.{row[0]}"
    with db.transaction() as conn:  # new values: look up again and add the snapshot atomically
        row = conn.execute("SELECT id FROM config_versions WHERE content_sha = ?", (sha,)).fetchone()
        if row is None:
            next_id = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM config_versions").fetchone()[0]
            snapshot = json.dumps({**config, "version": f"{base}+db.{next_id}"}, sort_keys=True)
            conn.execute(
                "INSERT INTO config_versions (id, content_sha, version, config_json, created_at) VALUES (?, ?, ?, ?, ?)",
                (next_id, sha, f"{base}+db.{next_id}", snapshot, datetime.now(UTC).isoformat(timespec="seconds")))
            row = (next_id,)
    return f"{base}+db.{row[0]}"


def _sha(values: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode("utf-8")).hexdigest()
