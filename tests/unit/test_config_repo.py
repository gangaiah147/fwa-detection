"""Tunable config in SQLite and the +db.N config version (spec 006 T602: AC-606-1, AC-606-2, AC-608-1,
AC-608-2; FR-606 to FR-608; plus the agent-result contract pattern for config_version).

Every value comes from config/thresholds.json (Constitution Article V); new values are derived from it.
Expected to FAIL until src/fwa_agent/db.py and src/fwa_agent/config_repo.py exist (tasks T603, T605).
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "thresholds.json"
SCHEMA_PATH = ROOT / "specs" / "001-fwa-detection-agent" / "contracts" / "agent-result.schema.json"
DB_VERSION = re.compile(r"^\d+\.\d+\.\d+\+db\.(\d+)$")
FILE_ONLY = ("version", "runtime", "population", "_note")
SPEC_TUNABLE = {"intake", "peer", "anomaly", "bands", "risk_score", "rules", "category_map", "category_precedence"}


@pytest.fixture()
def file_config() -> dict:
    from fwa_agent.config import load_config

    return load_config(CONFIG_PATH)


@pytest.fixture()
def db():
    from fwa_agent.db import Database

    return Database(":memory:")


@pytest.fixture()
def seeded(db, file_config):
    from fwa_agent import config_repo

    config_repo.seed_from_file(db, file_config)
    return db


def _set(db, path: str, value: Any) -> None:
    assert db.execute("UPDATE config_values SET value_json = ? WHERE path = ?", (json.dumps(value), path)) == 1, path


def _load(db, file_config: dict) -> dict:
    from fwa_agent import config_repo

    return config_repo.load(db, copy.deepcopy(file_config))


def _version_n(version: str) -> int:
    m = DB_VERSION.match(version)
    assert m, f"config_version {version!r} does not match <version>+db.<N>"
    return int(m.group(1))


def _snapshot_holds(row: tuple, path: str, value: Any) -> bool:
    """True if any JSON cell of a config_versions row holds `path` = value (flat or nested)."""
    for cell in row:
        if not isinstance(cell, str):
            continue
        try:
            doc = json.loads(cell)
        except ValueError:
            continue
        if not isinstance(doc, dict):
            continue
        if doc.get(path) == value:
            return True
        node: Any = doc
        for part in path.split("."):
            node = node.get(part) if isinstance(node, dict) else None
        if node == value:
            return True
    return False


# ---------------------------------------------------------------------------- AC-606-1


def test_ac_606_1_seed_then_load_equals_file(seeded, file_config):
    """AC-606-1: after seed_from_file, config_repo.load equals the file config (same version)."""
    loaded = _load(seeded, file_config)
    assert loaded == file_config
    assert loaded["version"] == file_config["version"]


def test_ac_606_1_seed_returns_row_count(db, file_config):
    """AC-606-1 / FR-607: seed_from_file returns the rows inserted (one per tunable leaf)."""
    from fwa_agent import config_repo

    n = config_repo.seed_from_file(db, file_config)
    assert n > 0
    assert n == db.fetch_one("SELECT COUNT(*) FROM config_values")[0]


def test_ac_606_1_second_seed_inserts_nothing(seeded, file_config):
    """AC-606-1 edge: seed_from_file on a seeded table inserts nothing and keeps live edits."""
    from fwa_agent import config_repo

    tuned = file_config["bands"]["high"] + 1
    _set(seeded, "bands.high", tuned)
    assert config_repo.seed_from_file(seeded, file_config) == 0
    assert _load(seeded, file_config)["bands"]["high"] == tuned


def test_ac_606_1_lists_and_types_kept(seeded, file_config):
    """AC-606-1 / plan flatten: lists are stored whole; numbers, strings and booleans keep their type."""
    from fwa_agent import config_repo

    flat = config_repo.flatten(file_config)
    assert flat["bands.high"] == file_config["bands"]["high"]
    assert flat["category_precedence"] == file_config["category_precedence"]
    em = file_config["rules"]["R3_EM_UPCODING"]["em_codes"]
    assert flat["rules.R3_EM_UPCODING.em_codes"] == em
    rows = dict(seeded.fetch_all("SELECT path, value_json FROM config_values"))
    assert json.loads(rows["rules.R3_EM_UPCODING.em_codes"]) == em
    assert json.loads(rows["rules.R5_EXCLUDED_PROVIDER.enabled"]) is file_config["rules"]["R5_EXCLUDED_PROVIDER"][
        "enabled"]
    assert json.loads(rows["anomaly.contamination"]) == file_config["anomaly"]["contamination"]


# ---------------------------------------------------------------------------- AC-606-2


def test_ac_606_2_file_only_keys_not_in_config_values(seeded):
    """AC-606-2: version, runtime, population and _note are not in config_values."""
    paths = [r[0] for r in seeded.fetch_all("SELECT path FROM config_values")]
    leaked = [p for p in paths if p.split(".")[0] in FILE_ONLY]
    assert not leaked, f"file-only keys in config_values: {leaked}"


def test_ac_606_2_every_tunable_leaf_present(seeded, file_config):
    """AC-606-2 / FR-606: one row per leaf of the tunable sections, and nothing else."""
    from fwa_agent import config_repo

    assert set(config_repo.TUNABLE_SECTIONS) == SPEC_TUNABLE
    expected = {p for p in config_repo.flatten(file_config) if p.split(".")[0] in SPEC_TUNABLE}
    paths = {r[0] for r in seeded.fetch_all("SELECT path FROM config_values")}
    assert paths == expected
    for rule_id in file_config["risk_score"]["rule_weights"]:
        assert f"risk_score.rule_weights.{rule_id}" in paths


def test_ac_606_2_file_only_values_come_from_file(seeded, file_config):
    """AC-606-2 / FR-607: file-only keys in the loaded config are the file's, even if the file changes."""
    other = copy.deepcopy(file_config)
    other["runtime"]["database"] = "data/runtime/other.db"
    loaded = _load(seeded, other)
    assert loaded["runtime"] == other["runtime"]
    assert loaded["population"] == file_config["population"]


# ---------------------------------------------------------------------------- AC-608-1


def test_ac_608_1_changed_value_gets_db_version(seeded, file_config):
    """AC-608-1: changing bands.high gives <version>+db.N and a config_versions row with that content."""
    new_high = file_config["bands"]["high"] + 5
    _set(seeded, "bands.high", new_high)
    loaded = _load(seeded, file_config)
    assert loaded["bands"]["high"] == new_high
    assert loaded["version"].startswith(file_config["version"] + "+db.")
    n = _version_n(loaded["version"])
    row = seeded.fetch_one("SELECT * FROM config_versions WHERE id = ?", (n,))
    assert row is not None, f"no config_versions row with id {n}"
    assert _snapshot_holds(row, "bands.high", new_high)


def test_ac_608_1_change_back_gives_file_version(seeded, file_config):
    """AC-608-1: changing bands.high back to the file value gives the file version."""
    original = file_config["bands"]["high"]
    _set(seeded, "bands.high", original + 5)
    _load(seeded, file_config)
    _set(seeded, "bands.high", original)
    assert _load(seeded, file_config)["version"] == file_config["version"]


def test_ac_608_1_same_content_same_n(seeded, file_config):
    """AC-608-1: changing it again to the first value gives the same N, and no new snapshot row."""
    original = file_config["bands"]["high"]
    _set(seeded, "bands.high", original + 5)
    first = _version_n(_load(seeded, file_config)["version"])
    rows_after_first = seeded.fetch_one("SELECT COUNT(*) FROM config_versions")[0]
    _set(seeded, "bands.high", original)
    _load(seeded, file_config)
    _set(seeded, "bands.high", original + 5)
    again = _version_n(_load(seeded, file_config)["version"])
    assert again == first
    assert _version_n(_load(seeded, file_config)["version"]) == first  # repeated load is stable
    assert seeded.fetch_one("SELECT COUNT(*) FROM config_versions")[0] == rows_after_first


def test_ac_608_1_different_content_different_n(seeded, file_config):
    """AC-608-1 edge: two different sets of values get two different N."""
    original = file_config["bands"]["high"]
    _set(seeded, "bands.high", original + 5)
    first = _version_n(_load(seeded, file_config)["version"])
    _set(seeded, "bands.high", original + 6)
    second = _version_n(_load(seeded, file_config)["version"])
    assert first != second


def test_ac_608_1_unchanged_db_writes_no_snapshot(seeded, file_config):
    """AC-608-1 negative case: values equal to the file's give the file version, with no +db suffix."""
    version = _load(seeded, file_config)["version"]
    assert version == file_config["version"]
    assert not DB_VERSION.match(version)


# ---------------------------------------------------------------------------- AC-608-2


def test_ac_608_2_medium_above_high_raises_naming_key(seeded, file_config):
    """AC-608-2: bands.medium above bands.high makes load raise ConfigError naming the key."""
    from fwa_agent.config import ConfigError

    _set(seeded, "bands.medium", file_config["bands"]["high"] + 1)
    with pytest.raises(ConfigError, match=r"bands\.(medium|high)"):
        _load(seeded, file_config)


def test_ac_608_2_medium_equal_high_raises(seeded, file_config):
    """AC-608-2 edge (exactly at the boundary): bands.medium equal to bands.high is invalid."""
    from fwa_agent.config import ConfigError

    _set(seeded, "bands.medium", file_config["bands"]["high"])
    with pytest.raises(ConfigError, match=r"bands\."):
        _load(seeded, file_config)


def test_ac_608_2_medium_just_below_high_is_valid(seeded, file_config):
    """AC-608-2 negative case (just below): bands.medium one below bands.high still loads."""
    _set(seeded, "bands.medium", file_config["bands"]["high"] - 1)
    assert _load(seeded, file_config)["bands"]["medium"] == file_config["bands"]["high"] - 1


def test_ac_608_2_wrong_type_raises_naming_key(seeded, file_config):
    """AC-608-2: a value of the wrong type (string threshold) raises ConfigError naming its key path."""
    from fwa_agent.config import ConfigError

    _set(seeded, "peer.min_group_size", "five")
    with pytest.raises(ConfigError, match=r"peer\.min_group_size"):
        _load(seeded, file_config)


def test_ac_608_2_missing_row_raises_naming_key(seeded, file_config):
    """AC-608-2 edge (missing field): a deleted tunable row makes load raise ConfigError naming the key."""
    from fwa_agent.config import ConfigError

    assert seeded.execute("DELETE FROM config_values WHERE path = 'bands.high'") == 1
    with pytest.raises(ConfigError, match=r"bands\.high"):
        _load(seeded, file_config)


def test_ac_608_2_invalid_value_writes_no_snapshot(seeded, file_config):
    """AC-608-2: an invalid set of values is never given a config version."""
    from fwa_agent.config import ConfigError

    _set(seeded, "bands.medium", file_config["bands"]["high"] + 1)
    with pytest.raises(ConfigError):
        _load(seeded, file_config)
    assert seeded.fetch_one("SELECT COUNT(*) FROM config_versions")[0] == 0


# ---------------------------------------------------------------------------- contract: config_version pattern


@pytest.fixture(scope="module")
def config_version_validator():
    from jsonschema import Draft202012Validator

    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    sub = {"$defs": schema.get("$defs", {}), **schema["properties"]["config_version"]}
    return Draft202012Validator(sub)


@pytest.mark.parametrize("version", ["0.2.0", "0.2.0+db.3", "1.10.0+db.42"])
def test_ac_608_1_contract_accepts_db_version(config_version_validator, version):
    """AC-608-1 / FR-614: agent-result.schema.json config_version accepts the file version and +db.N."""
    assert config_version_validator.is_valid(version), version


@pytest.mark.parametrize("version", ["0.2.0+x", "0.2.0+db.", "0.2.0+db.x", "0.2+db.3", "0.2.0+db.3.1"])
def test_ac_608_1_contract_rejects_other_suffixes(config_version_validator, version):
    """AC-608-1 / FR-614: config_version rejects any suffix other than +db.<N>."""
    assert not config_version_validator.is_valid(version), version


# ---------------------------------------------------------------------------- AC-617-2 / FR-620 path outside tunable sections


@pytest.mark.parametrize("path", ["runtime.database", "version", "population.extra_key", "_note"])
def test_ac_617_2_path_outside_tunable_sections_raises(seeded, file_config, path):
    """AC-617-2 / FR-620: a config_values path whose first segment is not a tunable section makes load raise
    ConfigError naming the path."""
    from fwa_agent.config import ConfigError

    seeded.execute("INSERT INTO config_values (path, value_json) VALUES (?, ?)", (path, json.dumps("synthetic")))
    with pytest.raises(ConfigError, match=re.escape(path)):
        _load(seeded, file_config)


def test_ac_617_2_dotless_tunable_leaf_is_valid(seeded, file_config):
    """AC-617-2 / FR-620 negative case: category_precedence is a top-level leaf with no dot, and is valid."""
    paths = {r[0] for r in seeded.fetch_all("SELECT path FROM config_values")}
    assert "category_precedence" in paths
    assert _load(seeded, file_config)["category_precedence"] == file_config["category_precedence"]


# ---------------------------------------------------------------------------- AC-617-3 / AC-617-4 read_file and reseed


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "thresholds.json"
    path.write_text(text, encoding="utf-8")
    return path


def test_ac_617_3_read_file_valid(tmp_path, file_config):
    """AC-617-3: read_file parses and validates a good file, returning the same dict as load_config."""
    from fwa_agent import config_repo

    assert config_repo.read_file(_write(tmp_path, json.dumps(file_config))) == file_config


def test_ac_617_4_read_file_malformed_json_line_column(tmp_path, file_config):
    """AC-617-4: read_file on malformed JSON raises ConfigError whose message has the line and column."""
    from fwa_agent import config_repo
    from fwa_agent.config import ConfigError

    text = json.dumps(file_config, indent=2).replace(",", "", 1)
    with pytest.raises(ConfigError) as info:
        config_repo.read_file(_write(tmp_path, text))
    assert re.search(r"line \d+", str(info.value)) and re.search(r"column \d+", str(info.value))


def test_ac_617_4_read_file_empty(tmp_path):
    """AC-617-4 edge (empty input): an empty file is malformed JSON and raises ConfigError, not ValueError only."""
    from fwa_agent import config_repo
    from fwa_agent.config import ConfigError

    with pytest.raises(ConfigError, match="line"):
        config_repo.read_file(_write(tmp_path, ""))


def test_ac_617_4_read_file_invalid_value_names_key(tmp_path, file_config):
    """AC-617-4: read_file on a file with bands.medium above bands.high raises ConfigError naming the key."""
    from fwa_agent import config_repo
    from fwa_agent.config import ConfigError

    bad = copy.deepcopy(file_config)
    bad["bands"]["medium"] = file_config["bands"]["high"] + 1
    with pytest.raises(ConfigError, match=r"bands\.medium"):
        config_repo.read_file(_write(tmp_path, json.dumps(bad)))


def test_ac_617_3_reseed_replaces_rows_and_records_version(seeded, file_config):
    """AC-617-3 / FR-617: reseed replaces config_values with the file's values (console edits gone) and
    records meta config_seed_version."""
    from fwa_agent import config_repo

    _set(seeded, "bands.high", file_config["bands"]["high"] + 5)
    n = config_repo.reseed(seeded, file_config)
    rows = {p: json.loads(v) for p, v in seeded.fetch_all("SELECT path, value_json FROM config_values")}
    assert rows == config_repo.flatten(file_config)
    assert n == len(rows)
    assert seeded.fetch_one("SELECT value FROM meta WHERE key = 'config_seed_version'") == (file_config["version"],)
    assert _load(seeded, file_config)["version"] == file_config["version"]


# ---------------------------------------------------------------------------- AC-619-1 reseed on version change


def _bumped(file_config: dict) -> dict:
    """A copy of the config with the patch number of `version` raised by one (values unchanged)."""
    major, minor, patch = file_config["version"].split(".")
    cfg = copy.deepcopy(file_config)
    cfg["version"] = f"{major}.{minor}.{int(patch) + 1}"
    return cfg


def test_ac_619_1_first_seed_records_version(db, file_config):
    """AC-619-1: the first seed records meta config_seed_version = the file's version."""
    from fwa_agent import config_repo

    assert config_repo.seed_from_file(db, file_config) > 0
    assert db.fetch_one("SELECT value FROM meta WHERE key = 'config_seed_version'") == (file_config["version"],)


def test_ac_619_1_new_file_version_reseeds(seeded, file_config):
    """AC-619-1: a seeded DB opened with a file of a different version is reseeded; live edits are replaced."""
    from fwa_agent import config_repo

    _set(seeded, "bands.high", file_config["bands"]["high"] + 5)
    new_file = _bumped(file_config)
    n = config_repo.seed_from_file(seeded, new_file)
    assert n == seeded.fetch_one("SELECT COUNT(*) FROM config_values")[0] > 0
    rows = {p: json.loads(v) for p, v in seeded.fetch_all("SELECT path, value_json FROM config_values")}
    assert rows == config_repo.flatten(new_file)
    assert seeded.fetch_one("SELECT value FROM meta WHERE key = 'config_seed_version'") == (new_file["version"],)
    assert _load(seeded, new_file)["version"] == new_file["version"]


def test_ac_619_1_same_version_keeps_live_edits(seeded, file_config):
    """AC-619-1 negative case: the same file version inserts nothing and keeps live edits."""
    from fwa_agent import config_repo

    tuned = file_config["bands"]["high"] + 5
    _set(seeded, "bands.high", tuned)
    assert config_repo.seed_from_file(seeded, file_config) == 0
    assert _load(seeded, file_config)["bands"]["high"] == tuned


def test_ac_619_1_seeded_db_without_meta_is_reseeded_once(db, file_config):
    """AC-619-1 edge (missing field): rows seeded before meta existed (no config_seed_version) are reseeded
    from the file, then a second open with the same version keeps edits."""
    from fwa_agent import config_repo

    db.insert_rows("config_values", ("path", "value_json"),
                   [(p, json.dumps(v)) for p, v in config_repo.flatten(file_config).items()])
    assert db.fetch_one("SELECT value FROM meta WHERE key = 'config_seed_version'") is None
    assert config_repo.seed_from_file(db, file_config) > 0
    tuned = file_config["bands"]["high"] + 5
    _set(db, "bands.high", tuned)
    assert config_repo.seed_from_file(db, file_config) == 0
    assert _load(db, file_config)["bands"]["high"] == tuned


# ---------------------------------------------------------------------------- AC-620-1 conflicting paths

CONFLICTS = [("bands.high.x", "bands.high"), ("rules.R4_IMPOSSIBLE_DAY", "rules.R4_IMPOSSIBLE_DAY")]


@pytest.mark.parametrize(("path", "named"), CONFLICTS, ids=["child_under_leaf", "leaf_over_children"])
def test_ac_620_1_conflicting_path_raises_config_error(seeded, file_config, path, named):
    """AC-620-1: a path that conflicts with another (a leaf and a path nested under it) makes load raise
    ConfigError naming the path, not TypeError or any other crash."""
    from fwa_agent.config import ConfigError

    seeded.execute("INSERT INTO config_values (path, value_json) VALUES (?, ?)", (path, json.dumps("synthetic")))
    with pytest.raises(ConfigError, match=re.escape(named)):
        _load(seeded, file_config)


def test_ac_620_1_conflict_writes_no_snapshot(seeded, file_config):
    """AC-620-1: a conflicting set of values is never given a config version."""
    from fwa_agent.config import ConfigError

    seeded.execute("INSERT INTO config_values (path, value_json) VALUES (?, ?)", ("bands.high.x", json.dumps(1)))
    with pytest.raises(ConfigError):
        _load(seeded, file_config)
    assert seeded.fetch_one("SELECT COUNT(*) FROM config_versions")[0] == 0


# ---------------------------------------------------------------------------- AC-620-2 category_map / category_precedence shapes

DELETE = object()  # marks a config_values row to remove


def _home_of(file_config: dict, rule_id: str) -> str:
    """The category_map key whose list holds rule_id in the file config."""
    return next(cat for cat, rules in file_config["category_map"].items() if rule_id in rules)


def _bad_shape(case: str, file_config: dict) -> tuple[dict[str, Any], str]:
    """Rows to set in config_values ({path: value or DELETE}) and the path the error must name.
    Built from the file config so no category name is copied into the test."""
    cmap, prec = file_config["category_map"], file_config["category_precedence"]
    rule = "R1_DUPLICATE_EXACT"
    home = _home_of(file_config, rule)
    first = next(iter(cmap))
    whole_map = {f"category_map.{c}": DELETE for c in cmap}
    cases: dict[str, tuple[dict[str, Any], str]] = {
        "map_value_string": ({f"category_map.{home}": rule}, f"category_map.{home}"),
        "map_value_int": ({f"category_map.{first}": 5}, f"category_map.{first}"),
        "map_value_list_with_non_string": ({f"category_map.{home}": [*cmap[home], 5]}, f"category_map.{home}"),
        "map_value_null": ({f"category_map.{home}": None}, f"category_map.{home}"),
        "map_not_object_int": ({**whole_map, "category_map": 5}, "category_map"),
        "map_not_object_list": ({**whole_map, "category_map": list(cmap)}, "category_map"),
        "precedence_mixed_list": ({"category_precedence": [prec[0], 1]}, "category_precedence"),
        "precedence_string": ({"category_precedence": prec[0]}, "category_precedence"),
        "precedence_object": ({"category_precedence": {c: i for i, c in enumerate(prec)}}, "category_precedence"),
    }
    return cases[case]


BAD_SHAPES = ["map_value_string", "map_value_int", "map_value_list_with_non_string", "map_value_null",
              "map_not_object_int", "map_not_object_list", "precedence_mixed_list", "precedence_string",
              "precedence_object"]


def _apply_rows(db, rows: dict[str, Any]) -> None:
    for path, value in rows.items():
        db.execute("DELETE FROM config_values WHERE path = ?", (path,))
        if value is not DELETE:
            db.execute("INSERT INTO config_values (path, value_json) VALUES (?, ?)", (path, json.dumps(value)))


def _apply_nested(cfg: dict, rows: dict[str, Any]) -> None:
    for path, value in rows.items():
        if value is DELETE:
            continue  # children of a category_map that is replaced whole
        *parents, leaf = path.split(".")
        node = cfg
        for part in parents:
            node = node[part]
        node[leaf] = value


def _named(path: str) -> str:
    """Regex: the path not followed by more segments, so 'category_map' is not met by 'category_map.X'."""
    return re.escape(path) + r"(?![.\w])"


@pytest.mark.parametrize("case", BAD_SHAPES)
def test_ac_620_2_load_bad_category_shape_raises_config_error(seeded, file_config, case):
    """AC-620-2: a category_map value that is not a list of strings, a category_map that is not an object, or a
    category_precedence that is not a list of strings makes config_repo.load raise ConfigError naming the
    path (never TypeError or AttributeError)."""
    from fwa_agent.config import ConfigError

    rows, path = _bad_shape(case, file_config)
    _apply_rows(seeded, rows)
    with pytest.raises(ConfigError, match=_named(path)):
        _load(seeded, file_config)


@pytest.mark.parametrize("case", BAD_SHAPES)
def test_ac_620_2_bad_category_shape_writes_no_snapshot(seeded, file_config, case):
    """AC-620-2: a bad category_map or category_precedence shape is never given a config version."""
    from fwa_agent.config import ConfigError

    rows, _ = _bad_shape(case, file_config)
    _apply_rows(seeded, rows)
    with pytest.raises(ConfigError):
        _load(seeded, file_config)
    assert seeded.fetch_one("SELECT COUNT(*) FROM config_versions")[0] == 0


@pytest.mark.parametrize("case", BAD_SHAPES)
def test_ac_620_2_validate_config_bad_category_shape(file_config, case):
    """AC-620-2: validate_config on a dict with a bad category_map or category_precedence shape raises
    ConfigError naming the path, not TypeError or AttributeError."""
    from fwa_agent.config import ConfigError, validate_config

    cfg = copy.deepcopy(file_config)
    rows, path = _bad_shape(case, file_config)
    _apply_nested(cfg, rows)
    with pytest.raises(ConfigError, match=_named(path)):
        validate_config(cfg)


def test_ac_620_2_valid_category_shapes_load(seeded, file_config):
    """AC-620-2 negative case: the file's category_map (lists of strings) and category_precedence load
    unchanged under the file version."""
    loaded = _load(seeded, file_config)
    assert loaded["category_map"] == file_config["category_map"]
    assert loaded["category_precedence"] == file_config["category_precedence"]
    assert loaded["version"] == file_config["version"]


def test_ac_620_2_reordered_precedence_is_valid(seeded, file_config):
    """AC-620-2 negative case (edge): category_precedence as a list of strings in another order is a valid
    shape and loads."""
    reordered = list(reversed(file_config["category_precedence"]))
    _set(seeded, "category_precedence", reordered)
    assert _load(seeded, file_config)["category_precedence"] == reordered
