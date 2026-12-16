"""Config loading and validation (spec 001 T026: AC-NFR-003-2, AC-CAT-4, AC-007-5).

Each invalid config is a mutated copy of config/thresholds.json written to tmp_path, so the numbers under
test always come from the real config (Article V). Expected to FAIL until src/fwa_agent/config.py exists.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "thresholds.json"


def write_cfg(tmp_path: Path, cfg: dict, name: str = "thresholds.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(cfg), encoding="utf-8")
    return path


def config_module():
    from fwa_agent import config as cfg_mod

    return cfg_mod


def assert_refused(tmp_path: Path, cfg: dict, *key_parts: str) -> None:
    mod = config_module()
    with pytest.raises(mod.ConfigError) as exc:
        mod.load_config(write_cfg(tmp_path, cfg))
    msg = str(exc.value)
    for part in key_parts:
        assert part in msg, f"ConfigError should name {part!r}; got {msg!r}"
    # The in-memory check refuses the same dict.
    with pytest.raises(mod.ConfigError):
        mod.validate_config(copy.deepcopy(cfg))


# ---------------------------------------------------------------------------- valid config


def test_ac_nfr_003_2_current_config_loads(config):
    """AC-NFR-003-2: the committed config/thresholds.json loads and validates."""
    mod = config_module()
    loaded = mod.load_config(CONFIG_PATH)
    assert loaded["version"] == config["version"]
    assert loaded["bands"] == config["bands"]


def test_ac_nfr_003_2_default_path_is_repo_config(config):
    """AC-NFR-003-2: load_config() with no argument reads config/thresholds.json."""
    mod = config_module()
    assert mod.load_config() == mod.load_config(CONFIG_PATH)


def test_ac_nfr_003_2_validate_config_returns_dict(config):
    """AC-NFR-003-2: validate_config accepts the committed config and returns it."""
    mod = config_module()
    cfg = copy.deepcopy(config)
    assert mod.validate_config(cfg) == config


def test_ac_nfr_003_2_config_error_is_value_error():
    """AC-NFR-003-2: ConfigError is a ValueError subclass (module-interfaces.md)."""
    assert issubclass(config_module().ConfigError, ValueError)


def test_ac_nfr_003_2_pipeline_load_config_still_works(config):
    """AC-NFR-003-2: pipeline.load_config stays importable and returns the validated config."""
    from fwa_agent import pipeline

    loaded = pipeline.load_config()
    assert loaded["version"] == config["version"]
    assert loaded == config_module().load_config(CONFIG_PATH)


def test_ac_nfr_003_2_pipeline_load_config_delegates_validation(config, tmp_path):
    """AC-NFR-003-2: pipeline.load_config delegates to config.load_config, so it refuses a bad config too."""
    from fwa_agent import pipeline

    cfg = copy.deepcopy(config)
    del cfg["bands"]["medium"]
    with pytest.raises(config_module().ConfigError) as exc:
        pipeline.load_config(write_cfg(tmp_path, cfg))
    assert "bands.medium" in str(exc.value)


# ---------------------------------------------------------------------------- missing and wrong-typed keys


def test_ac_nfr_003_2_missing_bands_medium(config, tmp_path):
    """AC-NFR-003-2: a missing bands.medium is refused and the key is named."""
    cfg = copy.deepcopy(config)
    del cfg["bands"]["medium"]
    assert_refused(tmp_path, cfg, "bands.medium")


def test_ac_nfr_003_2_wrong_type_bands_medium(config, tmp_path):
    """AC-NFR-003-2: a string where bands.medium must be a number is refused and the key is named."""
    cfg = copy.deepcopy(config)
    cfg["bands"]["medium"] = str(cfg["bands"]["medium"])
    assert_refused(tmp_path, cfg, "bands.medium")


def test_ac_nfr_003_2_missing_version(config, tmp_path):
    """AC-NFR-003-2: a missing version is refused (every result records it, AC-010-1)."""
    cfg = copy.deepcopy(config)
    del cfg["version"]
    assert_refused(tmp_path, cfg, "version")


def test_ac_nfr_003_2_missing_rule_threshold(config, tmp_path):
    """AC-NFR-003-2 / AC-003-3: a missing rules.R3_EM_UPCODING.z_threshold is refused with its key path."""
    cfg = copy.deepcopy(config)
    del cfg["rules"]["R3_EM_UPCODING"]["z_threshold"]
    assert_refused(tmp_path, cfg, "rules.R3_EM_UPCODING.z_threshold")


def test_ac_nfr_003_2_missing_anomaly_weight(config, tmp_path):
    """AC-NFR-003-2: a missing risk_score.anomaly_weight is refused with its key path."""
    cfg = copy.deepcopy(config)
    del cfg["risk_score"]["anomaly_weight"]
    assert_refused(tmp_path, cfg, "risk_score.anomaly_weight")


def test_ac_nfr_003_2_missing_intake_max_lines(config, tmp_path):
    """AC-NFR-003-2: a missing intake.max_lines is refused with its key path."""
    cfg = copy.deepcopy(config)
    del cfg["intake"]["max_lines"]
    assert_refused(tmp_path, cfg, "intake.max_lines")


def test_ac_nfr_003_2_missing_peer_min_group_size(config, tmp_path):
    """AC-NFR-003-2: a missing peer.min_group_size is refused with its key path."""
    cfg = copy.deepcopy(config)
    del cfg["peer"]["min_group_size"]
    assert_refused(tmp_path, cfg, "peer.min_group_size")


# ---------------------------------------------------------------------------- bands


def test_ac_nfr_003_2_bands_high_equal_medium(config, tmp_path):
    """AC-NFR-003-2: bands.high == bands.medium (boundary) is refused and the bands are named."""
    cfg = copy.deepcopy(config)
    cfg["bands"]["high"] = cfg["bands"]["medium"]
    assert_refused(tmp_path, cfg, "bands.")


def test_ac_nfr_003_2_bands_high_below_medium(config, tmp_path):
    """AC-NFR-003-2: bands.high < bands.medium is refused."""
    cfg = copy.deepcopy(config)
    cfg["bands"]["high"], cfg["bands"]["medium"] = cfg["bands"]["medium"], cfg["bands"]["high"]
    assert_refused(tmp_path, cfg, "bands.")


# ---------------------------------------------------------------------------- AC-007-5 invariant


def test_ac_007_5_anomaly_weight_equal_high_refused(config, tmp_path):
    """AC-007-5: risk_score.anomaly_weight == bands.high (exactly at the limit) is refused."""
    cfg = copy.deepcopy(config)
    cfg["risk_score"]["anomaly_weight"] = cfg["bands"]["high"]
    assert_refused(tmp_path, cfg, "risk_score.anomaly_weight")


def test_ac_007_5_anomaly_weight_above_high_refused(config, tmp_path):
    """AC-007-5: risk_score.anomaly_weight > bands.high (just above) is refused."""
    cfg = copy.deepcopy(config)
    cfg["risk_score"]["anomaly_weight"] = cfg["bands"]["high"] + 1
    assert_refused(tmp_path, cfg, "risk_score.anomaly_weight")


def test_ac_007_5_anomaly_weight_just_below_high_accepted(config, tmp_path):
    """AC-007-5: risk_score.anomaly_weight == bands.high - 1 (just below) is accepted."""
    cfg = copy.deepcopy(config)
    cfg["risk_score"]["anomaly_weight"] = cfg["bands"]["high"] - 1
    loaded = config_module().load_config(write_cfg(tmp_path, cfg))
    assert loaded["risk_score"]["anomaly_weight"] == cfg["bands"]["high"] - 1


# ---------------------------------------------------------------------------- AC-CAT-4


def test_ac_cat_4_weighted_rule_missing_from_rules(config, tmp_path):
    """AC-CAT-4: a rule in risk_score.rule_weights but not under rules is refused and named."""
    cfg = copy.deepcopy(config)
    rule_id = min(cfg["risk_score"]["rule_weights"])
    del cfg["rules"][rule_id]
    assert_refused(tmp_path, cfg, rule_id)


def test_ac_cat_4_weighted_rule_missing_from_category_map(config, tmp_path):
    """AC-CAT-4: a weighted rule in no category_map list is refused and named."""
    cfg = copy.deepcopy(config)
    category = min(cfg["category_map"])
    rule_id = cfg["category_map"][category].pop(0)
    assert_refused(tmp_path, cfg, rule_id)


def test_ac_cat_4_rule_in_two_category_lists(config, tmp_path):
    """AC-CAT-4: a rule listed under two categories is refused and named."""
    cfg = copy.deepcopy(config)
    first, second = sorted(cfg["category_map"])[:2]
    rule_id = cfg["category_map"][first][0]
    cfg["category_map"][second].append(rule_id)
    assert_refused(tmp_path, cfg, rule_id)


def test_ac_cat_4_category_precedence_not_permutation(config, tmp_path):
    """AC-CAT-4 / AC-CAT-1: category_precedence missing a category_map key is refused."""
    cfg = copy.deepcopy(config)
    cfg["category_precedence"] = cfg["category_precedence"][:-1]
    assert_refused(tmp_path, cfg, "category_precedence")


def test_ac_cat_4_category_precedence_with_repeat(config, tmp_path):
    """AC-CAT-4 / AC-CAT-1: category_precedence with a repeated category is refused."""
    cfg = copy.deepcopy(config)
    cfg["category_precedence"] = cfg["category_precedence"][:-1] + cfg["category_precedence"][:1]
    assert_refused(tmp_path, cfg, "category_precedence")


# ---------------------------------------------------------------------------- anomaly.contamination


@pytest.mark.parametrize("bad", [0, 0.0, -0.1, 0.5000001, 0.6, 1, "high", None], ids=repr)
def test_ac_nfr_003_2_bad_contamination_refused(config, tmp_path, bad):
    """AC-NFR-003-2: anomaly.contamination not "auto" and not in (0, 0.5] is refused and named."""
    cfg = copy.deepcopy(config)
    cfg["anomaly"]["contamination"] = bad
    assert_refused(tmp_path, cfg, "anomaly.contamination")


@pytest.mark.parametrize("good", ["auto", 0.5, 0.01], ids=repr)
def test_ac_nfr_003_2_good_contamination_accepted(config, tmp_path, good):
    """AC-NFR-003-2: anomaly.contamination "auto" or in (0, 0.5] (0.5 inclusive) is accepted."""
    cfg = copy.deepcopy(config)
    cfg["anomaly"]["contamination"] = good
    assert config_module().load_config(write_cfg(tmp_path, cfg))["anomaly"]["contamination"] == good


# ---------------------------------------------------------------------------- review regressions (AC-NFR-003-2)


@pytest.mark.parametrize(
    "section,key",
    [("population", "seed_history"), ("runtime", "database"), ("runtime", "audit_log")],
    ids=["population.seed_history", "runtime.database", "runtime.audit_log"],
)
def test_ac_nfr_003_2_missing_runtime_and_seed_keys(config, tmp_path, section, key):
    """AC-NFR-003-2: a missing population.seed_history, runtime.database or runtime.audit_log is refused
    and the key path is named (each is read at startup by AgentContext.from_paths or the API)."""
    cfg = copy.deepcopy(config)
    del cfg[section][key]
    assert_refused(tmp_path, cfg, f"{section}.{key}")


@pytest.mark.parametrize(
    "rule_id,key",
    [("R1_DUPLICATE_EXACT", "match_fields"), ("R1_DUPLICATE_ALTERED", "changed_fields"),
     ("R1_DUPLICATE_ALTERED", "match_fields")],
    ids=["exact.match_fields", "altered.changed_fields", "altered.match_fields"],
)
def test_ac_nfr_003_2_r1_field_not_a_claim_line_column(config, tmp_path, rule_id, key):
    """AC-NFR-003-2: an R1 field list naming something that is not a claim-line column (e.g. "dos_typo")
    is refused and the key path is named."""
    from fwa_agent.schemas import CLAIM_LINE_COLUMNS

    assert "dos_typo" not in CLAIM_LINE_COLUMNS
    cfg = copy.deepcopy(config)
    cfg["rules"][rule_id][key] = [*cfg["rules"][rule_id][key], "dos_typo"]
    assert_refused(tmp_path, cfg, f"rules.{rule_id}.{key}")


# ---------------------------------------------------------------------------- spec 006: reference_dir and table names


def test_spec_006_required_has_reference_dir_not_csv_paths():
    """Spec 006 FR-605: population.reference_dir is required; population.members/providers are gone."""
    required = config_module().REQUIRED
    assert "population.reference_dir" in required
    assert "population.members" not in required
    assert "population.providers" not in required


def test_spec_006_missing_reference_dir_refused(config, tmp_path):
    """Spec 006 / AC-NFR-003-2: a config without population.reference_dir is refused and the key is named."""
    cfg = copy.deepcopy(config)
    del cfg["population"]["reference_dir"]
    assert_refused(tmp_path, cfg, "population.reference_dir")


def test_spec_006_reference_table_keys_name_tables(config):
    """Spec 006: the three rule reference keys in thresholds.json each name a reference table."""
    from fwa_agent.config import REFERENCE_TABLE_KEYS, get
    from fwa_agent.schemas import REFERENCE_TABLES

    assert set(REFERENCE_TABLE_KEYS) == {"rules.R2_UNBUNDLING.pair_table", "rules.R5_EXCLUDED_PROVIDER.exclusion_list",
                                         "rules.R8_AGE_SEX_MISMATCH.procedure_table"}
    for path in REFERENCE_TABLE_KEYS:
        assert get(config, path) in REFERENCE_TABLES, path


@pytest.mark.parametrize("path", ["rules.R2_UNBUNDLING.pair_table", "rules.R5_EXCLUDED_PROVIDER.exclusion_list",
                                  "rules.R8_AGE_SEX_MISMATCH.procedure_table"])
@pytest.mark.parametrize("value", ["old_csv_path", "not_a_table", "claim_lines"],
                         ids=["csv_path", "unknown", "non_reference_table"])
def test_spec_006_non_table_name_refused(config, tmp_path, path, value):
    """Spec 006: a rule reference key that is not a reference table name (an old CSV path, an unknown name,
    or a non-reference table) is refused and the key path is named."""
    from fwa_agent.config import get

    cfg = copy.deepcopy(config)
    *parents, leaf = path.split(".")
    node = cfg
    for k in parents:
        node = node[k]
    node[leaf] = f"{get(config, 'population.reference_dir')}/{get(config, path)}.csv" if value == "old_csv_path" \
        else value
    assert_refused(tmp_path, cfg, path)
