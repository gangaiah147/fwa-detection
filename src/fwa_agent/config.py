"""Load and validate config/thresholds.json (spec 001 AC-NFR-003-2, AC-CAT-4, AC-007-5; task T026).

Every threshold, weight and band the agent uses starts in this file (Constitution Article V). The file seeds
the runtime database, where the values can be tuned live (spec 006, config_repo.py).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fwa_agent.schemas import CLAIM_LINE_COLUMNS, REFERENCE_TABLES

ROOT = Path(os.environ.get("FWA_ROOT", Path(__file__).resolve().parents[2]))
CONFIG_PATH = ROOT / "config" / "thresholds.json"

NUM = (int, float)

# Key path -> accepted types. Lists are checked for being lists.
REQUIRED: dict[str, tuple[type, ...]] = {
    "version": (str,),
    "intake.max_file_mb": NUM,
    "intake.max_lines": (int,),
    "population.reference_dir": (str,),
    "population.seed_history": (str,),
    "runtime.database": (str,),
    "runtime.audit_log": (str,),
    "peer.min_group_size": (int,),
    "anomaly.min_signal": NUM,
    "anomaly.random_state": (int,),
    "anomaly.n_estimators": (int,),
    "bands.high": NUM,
    "bands.medium": NUM,
    "risk_score.rule_weights": (dict,),
    "risk_score.anomaly_weight": NUM,
    "category_map": (dict,),
    "category_precedence": (list,),
}

RULE_KEYS: dict[str, dict[str, tuple[type, ...]]] = {
    "R1_DUPLICATE_EXACT": {"match_fields": (list,)},
    "R1_DUPLICATE_ALTERED": {"match_fields": (list,), "changed_fields": (list,)},
    "R2_UNBUNDLING": {"pair_table": (str,), "bypass_modifiers": (list,)},
    "R3_EM_UPCODING": {"em_codes": (list,), "high_level_codes": (list,), "z_threshold": NUM, "min_em_lines": (int,)},
    "R4_IMPOSSIBLE_DAY": {"max_minutes_per_day": NUM},
    "R5_EXCLUDED_PROVIDER": {"exclusion_list": (str,)},
    "R6_SERVICE_AFTER_DEATH": {"grace_days": (int,)},
    "R7_MODIFIER_OVERUSE": {"modifiers": (list,), "z_threshold": NUM, "min_lines": (int,)},
    "R8_AGE_SEX_MISMATCH": {"procedure_table": (str,)},
    "P1_EXCESS_UNITS": {"units_z_threshold": NUM, "frequency_z_threshold": NUM,
                        "frequency_window_days": (int,), "min_lines": (int,)},
}


# Rule keys whose value is the name of the reference table the rule reads.
REFERENCE_TABLE_KEYS: tuple[str, ...] = (
    "rules.R2_UNBUNDLING.pair_table",
    "rules.R5_EXCLUDED_PROVIDER.exclusion_list",
    "rules.R8_AGE_SEX_MISMATCH.procedure_table",
)


class ConfigError(ValueError):
    """Config is missing a key or breaks an invariant. The message names the key path."""


def get(cfg: dict, path: str) -> Any:
    node: Any = cfg
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            raise ConfigError(f"{path}: missing")
        node = node[part]
    return node


def _typed(cfg: dict, path: str, types: tuple[type, ...]) -> Any:
    value = get(cfg, path)
    if (isinstance(value, bool) and bool not in types) or not isinstance(value, types):
        raise ConfigError(f"{path}: expected {'/'.join(t.__name__ for t in types)}, got {type(value).__name__}")
    return value


def validate_config(cfg: dict) -> dict:
    for path, types in REQUIRED.items():
        _typed(cfg, path, types)

    if cfg["bands"]["high"] <= cfg["bands"]["medium"] or cfg["bands"]["medium"] <= 0:
        raise ConfigError("bands.medium: must be > 0 and below bands.high")
    if cfg["risk_score"]["anomaly_weight"] >= cfg["bands"]["high"]:
        raise ConfigError("risk_score.anomaly_weight: must be below bands.high (AC-007-5)")
    if not 0 <= cfg["anomaly"]["min_signal"] < 1:
        raise ConfigError("anomaly.min_signal: must be in [0, 1)")
    contamination = get(cfg, "anomaly.contamination")
    if contamination != "auto" and (isinstance(contamination, bool) or not isinstance(contamination, NUM)
                                    or not 0 < contamination <= 0.5):
        raise ConfigError("anomaly.contamination: must be \"auto\" or in (0, 0.5]")

    for category, rules in cfg["category_map"].items():  # shape first, so later checks cannot raise TypeError
        if not isinstance(rules, list) or not all(isinstance(r, str) for r in rules):
            raise ConfigError(f"category_map.{category}: must be a list of rule IDs")
    precedence = cfg["category_precedence"]
    if not isinstance(precedence, list) or not all(isinstance(c, str) for c in precedence):
        raise ConfigError("category_precedence: must be a list of category names")

    weights = cfg["risk_score"]["rule_weights"]
    for rule_id, weight in weights.items():
        if isinstance(weight, bool) or not isinstance(weight, NUM) or weight < 0:
            raise ConfigError(f"risk_score.rule_weights.{rule_id}: must be a number >= 0")
        _typed(cfg, f"rules.{rule_id}.enabled", (bool,))
        for key, types in RULE_KEYS.get(rule_id, {}).items():
            _typed(cfg, f"rules.{rule_id}.{key}", types)
        homes = [c for c, rules in cfg["category_map"].items() if rule_id in rules]
        if len(homes) != 1:
            raise ConfigError(f"category_map: {rule_id} must be in exactly one category, found {homes}")
    for path in ("R1_DUPLICATE_EXACT.match_fields", "R1_DUPLICATE_ALTERED.match_fields",
                 "R1_DUPLICATE_ALTERED.changed_fields"):
        unknown = [f for f in get(cfg, f"rules.{path}") if f not in CLAIM_LINE_COLUMNS]
        if unknown:
            raise ConfigError(f"rules.{path}: not claim-line columns: {unknown}")
    for rule_id in RULE_KEYS:
        if rule_id not in weights:
            raise ConfigError(f"risk_score.rule_weights.{rule_id}: missing")
    for path in REFERENCE_TABLE_KEYS:  # these name the database table the rule reads (spec 006)
        if get(cfg, path) not in REFERENCE_TABLES:
            raise ConfigError(f"{path}: must name a reference table, one of {sorted(REFERENCE_TABLES)}")
    if sorted(cfg["category_precedence"]) != sorted(cfg["category_map"]):
        raise ConfigError("category_precedence: must list every category_map key once")
    return cfg


def load_config(path: Path = CONFIG_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        return validate_config(json.load(f))
