"""Live reference data and config from SQLite in the pipeline and API (spec 006 T602: AC-612-1, AC-612-2,
AC-613-1, AC-615-1; FR-611 to FR-615).

The context comes from AgentContext.from_paths on a tmp root: a copy of config/thresholds.json whose
population.reference_dir points at a tmp copy of the small mock set in tests/fixtures/reference, with the
DB and audit log under tmp. Scenario rows are picked from the reference the context loaded from its DB.
Thresholds are read from config/thresholds.json (Constitution Article V). Synthetic data only.
"""

from __future__ import annotations

import copy
import json
import re
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from fwa_test_support import FIXTURE_REFERENCE_DIR, read_rows, rows_to_csv_bytes, with_reference_dir

R5 = "R5_EXCLUDED_PROVIDER"


def _today() -> date:
    return datetime.now(UTC).date()


@pytest.fixture()
def live_root(tmp_path, config) -> Path:
    """tmp root holding ref/<table>.csv (mock set) and config/thresholds.json pointing at it."""
    shutil.copytree(FIXTURE_REFERENCE_DIR, tmp_path / "ref")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "thresholds.json").write_text(json.dumps(with_reference_dir(config, "ref")),
                                                          encoding="utf-8")
    return tmp_path


@pytest.fixture()
def context(live_root):
    from fwa_agent.pipeline import AgentContext

    return AgentContext.from_paths(config_path=live_root / "config" / "thresholds.json",
                                   db_path=live_root / "data" / "fwa.db",
                                   audit_path=live_root / "logs" / "audit.jsonl", root=live_root)


@pytest.fixture()
def scenario(context, config) -> dict:
    """A clean provider, an adult member alive on the DOS, and a CPT with no age/sex or pair rule."""
    ref = context.reference
    dos = _today() - timedelta(days=30)
    provider = next(p for p in sorted(ref.providers) if p not in ref.exclusions)
    member = next(mid for mid, m in sorted(ref.members.items())
                  if m.date_of_death is None and m.birth_date < dos - timedelta(days=365 * 30))
    paired = {c for pair in ref.pairs for c in pair}
    cpt = next(c for c in config["rules"]["R3_EM_UPCODING"]["em_codes"] if c not in set(ref.procedures) | paired)
    return {"provider": provider, "member": member, "cpt": cpt, "dos": dos}


def _upload(scenario: dict, claim_id: str, dos: date) -> bytes:
    row = {"claim_id": claim_id, "line_no": "1", "member_id": scenario["member"],
           "provider_id": scenario["provider"], "dos": dos.isoformat(), "cpt": scenario["cpt"],
           "billed_amount": "80.00", "modifier": "", "units": "1", "minutes": "0"}
    return rows_to_csv_bytes([row])


def _run(context, content: bytes):
    from fwa_agent.pipeline import run

    out = run(content, context)
    assert not out.rejected_lines, out.rejected_lines
    assert len(out.results) == 1
    return out.results[0].to_dict()


# ---------------------------------------------------------------------------- AC-612-1


def test_ac_612_1_new_exclusion_fires_r5_without_new_context(context, scenario):
    """AC-612-1: inserting an exclusion row for a provider makes the next upload of that provider's claim
    fire R5, with no new context."""
    before = _run(context, _upload(scenario, "C-990001", scenario["dos"]))
    assert R5 not in before["rules_fired"]

    exclusion_date = scenario["dos"] - timedelta(days=10)
    context.store.db.execute(
        "INSERT INTO exclusions (provider_id, exclusion_date, reinstatement_date) VALUES (?, ?, ?)",
        (scenario["provider"], exclusion_date.isoformat(), None))

    after = _run(context, _upload(scenario, "C-990002", scenario["dos"] + timedelta(days=1)))
    assert R5 in after["rules_fired"]
    hit = next(h for h in after["rule_hits"] if h["rule_id"] == R5)
    assert exclusion_date.isoformat() in json.dumps(hit)


def test_ac_612_1_exclusion_after_dos_does_not_fire(context, scenario):
    """AC-612-1 negative case (just above): an exclusion dated the day after the DOS does not fire R5."""
    context.store.db.execute(
        "INSERT INTO exclusions (provider_id, exclusion_date, reinstatement_date) VALUES (?, ?, ?)",
        (scenario["provider"], (scenario["dos"] + timedelta(days=1)).isoformat(), None))
    result = _run(context, _upload(scenario, "C-990003", scenario["dos"]))
    assert R5 not in result["rules_fired"]


def test_ac_612_1_exclusion_on_dos_fires(context, scenario):
    """AC-612-1 edge (exactly at the threshold): an exclusion dated on the DOS fires R5 on the next upload."""
    context.store.db.execute(
        "INSERT INTO exclusions (provider_id, exclusion_date, reinstatement_date) VALUES (?, ?, ?)",
        (scenario["provider"], scenario["dos"].isoformat(), None))
    result = _run(context, _upload(scenario, "C-990004", scenario["dos"]))
    assert R5 in result["rules_fired"]


def test_ac_612_1_static_context_does_not_reload(context, scenario, config):
    """AC-612-1 / FR-612 negative case: a context built directly (file_config None) keeps its static values."""
    from fwa_agent import reference_repo
    from fwa_agent.pipeline import AgentContext

    static = AgentContext(config=config, reference=reference_repo.load(context.db), store=context.store,
                          audit=context.audit)
    assert static.file_config is None
    context.store.db.execute(
        "INSERT INTO exclusions (provider_id, exclusion_date, reinstatement_date) VALUES (?, ?, ?)",
        (scenario["provider"], (scenario["dos"] - timedelta(days=10)).isoformat(), None))
    result = _run(static, _upload(scenario, "C-990005", scenario["dos"]))
    assert R5 not in result["rules_fired"]


# ---------------------------------------------------------------------------- AC-612-2


def test_ac_612_2_bands_change_gives_db_version(context, scenario, config):
    """AC-612-2: after a bands.high change, the next upload's results carry the +db.N version."""
    first = _run(context, _upload(scenario, "C-990011", scenario["dos"]))
    assert first["config_version"] == config["version"]

    new_high = config["bands"]["high"] + 5
    assert context.store.db.execute("UPDATE config_values SET value_json = ? WHERE path = 'bands.high'",
                                    (json.dumps(new_high),)) == 1
    second = _run(context, _upload(scenario, "C-990012", scenario["dos"]))
    assert re.fullmatch(re.escape(config["version"]) + r"\+db\.\d+", second["config_version"])
    stored = context.store.latest_result("C-990012")
    assert stored["config_version"] == second["config_version"]


def test_ac_612_2_result_matches_contract(context, scenario, config, agent_result_validator):
    """AC-612-2 / FR-614: a result under a +db.N version still validates against agent-result.schema.json."""
    context.store.db.execute("UPDATE config_values SET value_json = ? WHERE path = 'bands.high'",
                             (json.dumps(config["bands"]["high"] + 5),))
    result = _run(context, _upload(scenario, "C-990013", scenario["dos"]))
    errors = [e.message for e in agent_result_validator.iter_errors(result)]
    assert not errors, errors


# ---------------------------------------------------------------------------- AC-613-1


def test_ac_613_1_invalid_db_config_rejects_upload(context, scenario, config):
    """AC-613-1: an invalid DB config makes POST /upload return 400 CONFIG_INVALID, and the audit log has a
    REJECTED_FILE entry with that reason."""
    from fastapi.testclient import TestClient

    from fwa_agent.api import create_app

    context.store.db.execute("UPDATE config_values SET value_json = ? WHERE path = 'bands.medium'",
                             (json.dumps(config["bands"]["high"] + 1),))
    client = TestClient(create_app(context))
    lines_before = context.store.count_lines()
    resp = client.post("/upload", files={"file": ("claims.csv", _upload(scenario, "C-990021", scenario["dos"]),
                                                  "text/csv")})
    assert resp.status_code == 400, resp.text
    body = resp.json()
    assert body["reason"] == "CONFIG_INVALID"
    assert "bands." in body.get("detail", ""), body
    assert context.store.count_lines() == lines_before  # nothing ingested under an invalid config
    rejected = [e for e in context.audit.read_all() if e.get("event") == "REJECTED_FILE"]
    assert any(e.get("reason") == "CONFIG_INVALID" for e in rejected), rejected


def test_ac_613_1_pipeline_raises_file_rejected(context, scenario, config):
    """AC-613-1 / FR-613: run() raises FileRejected("CONFIG_INVALID") with the key path in the detail."""
    from fwa_agent.pipeline import FileRejected, run

    context.store.db.execute("UPDATE config_values SET value_json = ? WHERE path = 'bands.medium'",
                             (json.dumps(config["bands"]["high"] + 1),))
    with pytest.raises(FileRejected) as info:
        run(_upload(scenario, "C-990022", scenario["dos"]), context)
    assert info.value.reason == "CONFIG_INVALID"
    assert "bands." in info.value.detail


def test_ac_613_1_fixed_config_accepts_again(context, scenario, config):
    """AC-613-1 negative case: once the value is fixed in the DB, the next upload succeeds with no restart."""
    from fwa_agent.pipeline import FileRejected, run

    db = context.store.db
    db.execute("UPDATE config_values SET value_json = ? WHERE path = 'bands.medium'",
               (json.dumps(config["bands"]["high"] + 1),))
    with pytest.raises(FileRejected):
        run(_upload(scenario, "C-990023", scenario["dos"]), context)
    db.execute("UPDATE config_values SET value_json = ? WHERE path = 'bands.medium'",
               (json.dumps(config["bands"]["medium"]),))
    result = _run(context, _upload(scenario, "C-990024", scenario["dos"]))
    assert result["config_version"] == config["version"]


# ---------------------------------------------------------------------------- AC-615-1 POST /reference/reload


@pytest.fixture()
def client(context):
    from fastapi.testclient import TestClient

    from fwa_agent.api import create_app

    return TestClient(create_app(context))


def _csv_counts(directory: Path) -> dict[str, int]:
    from fwa_agent.schemas import REFERENCE_TABLES

    return {t: len(read_rows(directory / f"{t}.csv")) for t in REFERENCE_TABLES}


def test_ac_615_1_db_reload_returns_counts_and_version(client, context, live_root, config):
    """AC-615-1: POST /reference/reload (default source=db) returns source, imported {}, row counts per table
    and the config version."""
    resp = client.post("/reference/reload")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source"] == "db"
    assert body["imported"] == {}
    assert body["tables"] == _csv_counts(live_root / "ref")
    assert body["config_version"] == config["version"]


def test_ac_615_1_db_reload_picks_up_console_edits(client, context, config, scenario):
    """AC-615-1: after a console edit (new exclusion, bands.high change), source=db loads both into the
    context and reports the +db.N version."""
    context.db.execute("INSERT INTO exclusions (provider_id, exclusion_date, reinstatement_date) VALUES (?, ?, ?)",
                       (scenario["provider"], scenario["dos"].isoformat(), None))
    context.db.execute("UPDATE config_values SET value_json = ? WHERE path = 'bands.high'",
                       (json.dumps(config["bands"]["high"] + 5),))
    resp = client.post("/reference/reload", params={"source": "db"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert re.fullmatch(re.escape(config["version"]) + r"\+db\.\d+", body["config_version"])
    assert scenario["provider"] in context.reference.exclusions
    assert context.config["bands"]["high"] == config["bands"]["high"] + 5
    assert body["tables"]["exclusions"] == _csv_counts(FIXTURE_REFERENCE_DIR)["exclusions"] + 1


def test_ac_615_1_files_reload_brings_csv_change_in(client, context, live_root):
    """AC-615-1: source=files replaces the tables with the CSVs in population.reference_dir, so a changed CSV
    reaches the context with no restart."""
    path = live_root / "ref" / "providers.csv"
    with open(path, "a", encoding="utf-8", newline="") as f:
        f.write("P-99950,CARDIOLOGY\n")
    assert "P-99950" not in context.reference.providers
    resp = client.post("/reference/reload", params={"source": "files"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    expected = _csv_counts(live_root / "ref")
    assert body["source"] == "files"
    assert body["imported"] == expected
    assert body["tables"] == expected
    assert context.reference.providers["P-99950"] == "CARDIOLOGY"


def test_ac_615_1_files_reload_drops_console_only_rows(client, context, live_root):
    """AC-615-1 negative case: source=files makes the tables equal to the files; a console-only row goes away."""
    context.db.execute("INSERT INTO providers (provider_id, specialty) VALUES (?, ?)", ("P-99951", "DERMATOLOGY"))
    assert client.post("/reference/reload").json()["tables"]["providers"] == _csv_counts(live_root / "ref")[
        "providers"] + 1
    resp = client.post("/reference/reload", params={"source": "files"})
    assert resp.status_code == 200, resp.text
    assert "P-99951" not in context.reference.providers


def test_ac_615_1_bad_csv_header_400_tables_unchanged(client, context, live_root):
    """AC-615-1: a reference CSV with a bad header gives 400 REFERENCE_INVALID, and no table changes."""
    from fwa_agent import reference_repo

    before_counts = reference_repo.counts(context.db)
    before_ref = context.reference
    path = live_root / "ref" / "exclusions.csv"
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join(["provider,excluded_on,reinstated_on", *lines[1:]]) + "\n", encoding="utf-8")
    resp = client.post("/reference/reload", params={"source": "files"})
    assert resp.status_code == 400, resp.text
    assert resp.json()["reason"] == "REFERENCE_INVALID"
    assert "exclusions.csv" in resp.json().get("detail", "")
    assert reference_repo.counts(context.db) == before_counts
    assert context.reference == before_ref
    events = [e for e in context.audit.read_all() if e.get("event") == "REFERENCE_RELOADED"]
    assert [(e["status"], e["reason"]) for e in events] == [("REJECTED", "REFERENCE_INVALID")], events
    assert "exclusions.csv" in events[0].get("detail", "")


def test_ac_615_1_bad_csv_row_400_tables_unchanged(client, context, live_root):
    """AC-615-1: a CSV row a CHECK rejects (sex X) gives 400 REFERENCE_INVALID and nothing is replaced."""
    from fwa_agent import reference_repo

    before = reference_repo.counts(context.db)
    with open(live_root / "ref" / "members.csv", "a", encoding="utf-8", newline="") as f:
        f.write("M-990051,1980-01-01,X,\n")
    resp = client.post("/reference/reload", params={"source": "files"})
    assert resp.status_code == 400, resp.text
    assert resp.json()["reason"] == "REFERENCE_INVALID"
    assert reference_repo.counts(context.db) == before


def test_ac_615_1_audit_entry_written(client, context):
    """AC-615-1: each successful reload writes a REFERENCE_RELOADED audit entry with source, tables and version."""
    client.post("/reference/reload", params={"source": "db"})
    client.post("/reference/reload", params={"source": "files"})
    entries = [e for e in context.audit.read_all() if e.get("event") == "REFERENCE_RELOADED"]
    assert [(e["source"], e["status"]) for e in entries] == [("db", "OK"), ("files", "OK")]
    for e in entries:
        assert e["tables"] and e["config_version"] == context.config["version"]


def test_ac_615_1_invalid_config_400(client, context, config):
    """AC-615-1 / FR-613: reload with an invalid DB config gives 400 CONFIG_INVALID, and the audit log has a
    REFERENCE_RELOADED entry with status REJECTED, reason CONFIG_INVALID and a detail, and no OK entry."""
    context.db.execute("UPDATE config_values SET value_json = ? WHERE path = 'bands.medium'",
                       (json.dumps(config["bands"]["high"] + 1),))
    resp = client.post("/reference/reload")
    assert resp.status_code == 400, resp.text
    assert resp.json()["reason"] == "CONFIG_INVALID"
    events = [e for e in context.audit.read_all() if e.get("event") == "REFERENCE_RELOADED"]
    assert [e["status"] for e in events] == ["REJECTED"], events
    assert events[0]["reason"] == "CONFIG_INVALID"
    assert "bands." in events[0].get("detail", "")


def test_ac_615_1_unknown_source_422(client):
    """AC-615-1 edge: a source other than db or files is refused (422) and nothing is reloaded."""
    resp = client.post("/reference/reload", params={"source": "s3"})
    assert resp.status_code == 422


# ---------------------------------------------------------------------------- AC-617 POST /thresholds/reload


def _cfg_file(live_root: Path) -> Path:
    return live_root / "config" / "thresholds.json"


def _cfg_rows(context) -> list[tuple]:
    return sorted(context.db.fetch_all("SELECT path, value_json FROM config_values"))


def _set_value(context, path: str, value) -> None:
    assert context.db.execute("UPDATE config_values SET value_json = ? WHERE path = ?",
                              (json.dumps(value), path)) == 1, path


def _thresholds_events(context) -> list[dict]:
    return [e for e in context.audit.read_all() if e.get("event") == "THRESHOLDS_RELOADED"]


def test_ac_617_1_db_reload_returns_file_version(client, context, config):
    """AC-617-1: source=db (the default) with valid rows returns 200, the config version and the row count."""
    resp = client.post("/thresholds/reload")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source"] == "db"
    assert body["config_version"] == config["version"]
    assert body["rows"] == context.db.count("config_values")


def test_ac_617_1_db_reload_after_console_edit_gives_db_version(client, context, config):
    """AC-617-1: after a console edit, source=db returns <version>+db.N and the running config uses the value."""
    new_high = config["bands"]["high"] + 5
    _set_value(context, "bands.high", new_high)
    resp = client.post("/thresholds/reload", params={"source": "db"})
    assert resp.status_code == 200, resp.text
    assert re.fullmatch(re.escape(config["version"]) + r"\+db\.\d+", resp.json()["config_version"])
    assert context.config["bands"]["high"] == new_high
    assert context.config["version"] == resp.json()["config_version"]


@pytest.mark.parametrize("case", ["wrong_type", "medium_above_high", "non_table_pair_table"])
def test_ac_617_2_db_invalid_value_400_names_key(client, context, config, case):
    """AC-617-2: source=db with an invalid value returns 400 CONFIG_INVALID with the key path in detail."""
    path, value = {
        "wrong_type": ("peer.min_group_size", str(config["peer"]["min_group_size"])),
        "medium_above_high": ("bands.medium", config["bands"]["high"] + 1),
        "non_table_pair_table": ("rules.R2_UNBUNDLING.pair_table", "not_a_reference_table"),
    }[case]
    _set_value(context, path, value)
    resp = client.post("/thresholds/reload", params={"source": "db"})
    assert resp.status_code == 400, resp.text
    assert resp.json()["reason"] == "CONFIG_INVALID"
    assert path in resp.json().get("detail", "")


@pytest.mark.parametrize("path", ["runtime.database", "version", "population.extra_key"])
def test_ac_617_2_db_path_outside_tunable_sections_400(client, context, path):
    """AC-617-2 / FR-620: a config_values path whose first segment is not a tunable section returns 400
    CONFIG_INVALID naming the path."""
    context.db.execute("INSERT INTO config_values (path, value_json) VALUES (?, ?)", (path, json.dumps("synthetic")))
    resp = client.post("/thresholds/reload")
    assert resp.status_code == 400, resp.text
    assert resp.json()["reason"] == "CONFIG_INVALID"
    assert path in resp.json().get("detail", "")


def test_ac_617_2_db_invalid_keeps_running_config(client, context, config):
    """AC-617-2: a rejected source=db reload leaves the running config as it was."""
    before = copy.deepcopy(context.config)
    _set_value(context, "bands.medium", config["bands"]["high"] + 1)
    assert client.post("/thresholds/reload").status_code == 400
    assert context.config == before


def test_ac_617_3_file_reload_replaces_rows_and_drops_console_edits(client, context, live_root, config):
    """AC-617-3: source=file after a valid file edit returns 200; DB rows equal the file's values, console
    edits are gone, and the version is the file's."""
    from fwa_agent import config_repo

    _set_value(context, "bands.medium", config["bands"]["medium"] + 1)            # console edit
    edited = json.loads(_cfg_file(live_root).read_text(encoding="utf-8"))
    edited["bands"]["high"] = config["bands"]["high"] + 5                          # file edit
    _cfg_file(live_root).write_text(json.dumps(edited), encoding="utf-8")

    resp = client.post("/thresholds/reload", params={"source": "file"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source"] == "file"
    assert body["config_version"] == edited["version"]
    assert body["rows"] == context.db.count("config_values")
    rows = {p: json.loads(v) for p, v in context.db.fetch_all("SELECT path, value_json FROM config_values")}
    assert rows == config_repo.flatten(edited)
    assert rows["bands.medium"] == config["bands"]["medium"]
    assert context.config["bands"]["high"] == edited["bands"]["high"]
    # The edited file is the new base: a db reload now reports the file version, not +db.N.
    assert client.post("/thresholds/reload").json()["config_version"] == edited["version"]


def test_ac_617_3_file_reload_unchanged_file(client, context, config):
    """AC-617-3 edge: source=file with the file unchanged returns 200 and the file version."""
    resp = client.post("/thresholds/reload", params={"source": "file"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["config_version"] == config["version"]


def test_ac_617_4_file_malformed_json_400_line_column(client, context, live_root):
    """AC-617-4: source=file with malformed JSON returns 400 CONFIG_INVALID whose detail has the line and
    column; config_values and the running config are unchanged."""
    rows_before, version_before, config_before = _cfg_rows(context), context.config["version"], copy.deepcopy(
        context.config)
    text = json.dumps(json.loads(_cfg_file(live_root).read_text(encoding="utf-8")), indent=2)
    _cfg_file(live_root).write_text(text.replace(",", "", 1), encoding="utf-8")   # drop the first comma
    resp = client.post("/thresholds/reload", params={"source": "file"})
    assert resp.status_code == 400, resp.text
    body = resp.json()
    assert body["reason"] == "CONFIG_INVALID"
    assert re.search(r"line \d+", body["detail"]) and re.search(r"column \d+", body["detail"]), body
    assert _cfg_rows(context) == rows_before
    assert context.config["version"] == version_before
    assert context.config == config_before


@pytest.mark.parametrize("case", ["medium_above_high", "missing_key", "non_table_name"])
def test_ac_617_4_file_invalid_value_400_names_key(client, context, live_root, config, case):
    """AC-617-4: source=file with an invalid value returns 400 naming the key; config_values and the running
    config are unchanged."""
    rows_before, config_before = _cfg_rows(context), copy.deepcopy(context.config)
    bad = json.loads(_cfg_file(live_root).read_text(encoding="utf-8"))
    if case == "medium_above_high":
        bad["bands"]["medium"], key = config["bands"]["high"] + 1, "bands.medium"
    elif case == "missing_key":
        del bad["bands"]["high"]
        key = "bands.high"
    else:
        bad["rules"]["R5_EXCLUDED_PROVIDER"]["exclusion_list"] = "not_a_reference_table"
        key = "rules.R5_EXCLUDED_PROVIDER.exclusion_list"
    _cfg_file(live_root).write_text(json.dumps(bad), encoding="utf-8")
    resp = client.post("/thresholds/reload", params={"source": "file"})
    assert resp.status_code == 400, resp.text
    assert resp.json()["reason"] == "CONFIG_INVALID"
    assert key in resp.json().get("detail", "")
    assert _cfg_rows(context) == rows_before
    assert context.config == config_before


def test_ac_617_4_unknown_source_422(client):
    """AC-617-4 edge: a source other than db or file is refused with 422."""
    assert client.post("/thresholds/reload", params={"source": "files"}).status_code == 422


def test_ac_617_5_every_call_audited(client, context, live_root, config):
    """AC-617-5: every call writes THRESHOLDS_RELOADED with status OK or REJECTED (with detail when rejected)."""
    assert client.post("/thresholds/reload").status_code == 200
    assert client.post("/thresholds/reload", params={"source": "file"}).status_code == 200
    _set_value(context, "bands.medium", config["bands"]["high"] + 1)
    assert client.post("/thresholds/reload").status_code == 400
    _cfg_file(live_root).write_text("{ not json", encoding="utf-8")
    assert client.post("/thresholds/reload", params={"source": "file"}).status_code == 400

    events = _thresholds_events(context)
    assert [(e["source"], e["status"]) for e in events] == [
        ("db", "OK"), ("file", "OK"), ("db", "REJECTED"), ("file", "REJECTED")]
    for e in events:
        assert "config_version" in e
    for e in events[2:]:
        assert e.get("detail"), e


# ---------------------------------------------------------------------------- AC-618-1 start with invalid DB config


def test_ac_618_1_start_with_invalid_db_config(live_root, context, scenario, config):
    """AC-618-1: from_paths on a DB with an invalid value succeeds, /health returns 200, the audit log has a
    CONFIG_INVALID entry, and an upload returns 400 CONFIG_INVALID."""
    from fastapi.testclient import TestClient

    from fwa_agent.api import create_app
    from fwa_agent.pipeline import AgentContext

    _set_value(context, "bands.medium", config["bands"]["high"] + 1)
    audit_path = live_root / "logs" / "audit_restart.jsonl"
    restarted = AgentContext.from_paths(config_path=_cfg_file(live_root), db_path=live_root / "data" / "fwa.db",
                                        audit_path=audit_path, root=live_root)
    client = TestClient(create_app(restarted))
    assert client.get("/health").status_code == 200
    assert any(e.get("event") == "CONFIG_INVALID" and e.get("detail") for e in restarted.audit.read_all())
    resp = client.post("/upload", files={"file": ("claims.csv", _upload(scenario, "C-990031", scenario["dos"]),
                                                  "text/csv")})
    assert resp.status_code == 400, resp.text
    assert resp.json()["reason"] == "CONFIG_INVALID"


def test_ac_618_1_fixing_value_accepts_uploads(live_root, context, scenario, config):
    """AC-618-1 negative case: after the value is fixed in the DB, the started agent accepts uploads again."""
    from fastapi.testclient import TestClient

    from fwa_agent.api import create_app
    from fwa_agent.pipeline import AgentContext

    _set_value(context, "bands.medium", config["bands"]["high"] + 1)
    restarted = AgentContext.from_paths(config_path=_cfg_file(live_root), db_path=live_root / "data" / "fwa.db",
                                        audit_path=live_root / "logs" / "audit_restart.jsonl", root=live_root)
    _set_value(restarted, "bands.medium", config["bands"]["medium"])
    client = TestClient(create_app(restarted))
    resp = client.post("/upload", files={"file": ("claims.csv", _upload(scenario, "C-990032", scenario["dos"]),
                                                  "text/csv")})
    assert resp.status_code == 200, resp.text


# ---------------------------------------------------------------------------- AC-620-1 conflicting config paths


@pytest.mark.parametrize(("path", "named"), [("bands.high.x", "bands.high"),
                                             ("rules.R4_IMPOSSIBLE_DAY", "rules.R4_IMPOSSIBLE_DAY")],
                         ids=["child_under_leaf", "leaf_over_children"])
def test_ac_620_1_thresholds_reload_400_and_audit(client, context, path, named):
    """AC-620-1: a conflicting config_values path makes /thresholds/reload return 400 CONFIG_INVALID naming
    the path, with a THRESHOLDS_RELOADED REJECTED audit entry."""
    context.db.execute("INSERT INTO config_values (path, value_json) VALUES (?, ?)", (path, json.dumps("synthetic")))
    resp = client.post("/thresholds/reload")
    assert resp.status_code == 400, resp.text
    assert resp.json()["reason"] == "CONFIG_INVALID"
    assert named in resp.json().get("detail", "")
    events = _thresholds_events(context)
    assert [e["status"] for e in events] == ["REJECTED"], events


def test_ac_620_1_start_with_conflict_then_upload_400(live_root, context, scenario):
    """AC-620-1: from_paths on a DB with a conflicting path starts (audit CONFIG_INVALID), /health is 200,
    and an upload returns 400 CONFIG_INVALID."""
    from fastapi.testclient import TestClient

    from fwa_agent.api import create_app
    from fwa_agent.pipeline import AgentContext

    context.db.execute("INSERT INTO config_values (path, value_json) VALUES (?, ?)", ("bands.high.x", json.dumps(1)))
    restarted = AgentContext.from_paths(config_path=_cfg_file(live_root), db_path=live_root / "data" / "fwa.db",
                                        audit_path=live_root / "logs" / "audit_conflict.jsonl", root=live_root)
    client = TestClient(create_app(restarted))
    assert client.get("/health").status_code == 200
    assert any(e.get("event") == "CONFIG_INVALID" for e in restarted.audit.read_all())
    resp = client.post("/upload", files={"file": ("claims.csv", _upload(scenario, "C-990041", scenario["dos"]),
                                                  "text/csv")})
    assert resp.status_code == 400, resp.text
    assert resp.json()["reason"] == "CONFIG_INVALID"


# ---------------------------------------------------------------------------- AC-625-1 locked database

BUSY_MS = 200  # test-only busy timeout so a locked DB fails fast; not a product threshold


@pytest.fixture()
def busy_context(live_root, monkeypatch):
    """A live context whose Database uses a short busy timeout (patched before from_paths opens it)."""
    import fwa_agent.db
    from fwa_agent.pipeline import AgentContext

    monkeypatch.setattr(fwa_agent.db, "BUSY_TIMEOUT_MS", BUSY_MS)
    return AgentContext.from_paths(config_path=_cfg_file(live_root), db_path=live_root / "data" / "fwa.db",
                                   audit_path=live_root / "logs" / "audit.jsonl", root=live_root)


@pytest.fixture()
def busy_client(busy_context):
    from fastapi.testclient import TestClient

    from fwa_agent.api import create_app

    return TestClient(create_app(busy_context))


@contextmanager
def _write_lock(db_path: Path):
    """A second raw connection (like the console) holding the write lock until the block ends."""
    conn = sqlite3.connect(str(db_path), timeout=0, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
    finally:
        conn.execute("ROLLBACK")
        conn.close()


def test_ac_625_1_upload_after_live_edit_503(busy_client, busy_context, live_root, scenario, config):
    """AC-625-1: with another connection holding the write lock, an upload after a live edit whose snapshot
    does not exist yet returns 503 DATABASE_BUSY and writes a REJECTED_FILE audit entry with that reason."""
    _set_value(busy_context, "bands.high", config["bands"]["high"] + 5)
    lines_before = busy_context.store.count_lines()
    with _write_lock(live_root / "data" / "fwa.db"):
        resp = busy_client.post("/upload", files={"file": (
            "claims.csv", _upload(scenario, "C-990051", scenario["dos"]), "text/csv")})
    assert resp.status_code == 503, resp.text
    assert resp.json()["reason"] == "DATABASE_BUSY"
    rejected = [e for e in busy_context.audit.read_all() if e.get("event") == "REJECTED_FILE"]
    assert any(e.get("reason") == "DATABASE_BUSY" for e in rejected), rejected
    assert busy_context.store.count_lines() == lines_before


def test_ac_625_1_thresholds_reload_503(busy_client, busy_context, live_root, config):
    """AC-625-1: /thresholds/reload needing a new snapshot under a held write lock returns 503 DATABASE_BUSY
    and a THRESHOLDS_RELOADED REJECTED entry."""
    _set_value(busy_context, "bands.high", config["bands"]["high"] + 5)
    with _write_lock(live_root / "data" / "fwa.db"):
        resp = busy_client.post("/thresholds/reload")
    assert resp.status_code == 503, resp.text
    assert resp.json()["reason"] == "DATABASE_BUSY"
    events = _thresholds_events(busy_context)
    assert [e["status"] for e in events] == ["REJECTED"], events


def test_ac_625_1_reference_reload_files_503(busy_client, busy_context, live_root):
    """AC-625-1: /reference/reload?source=files (a write) under a held write lock returns 503 DATABASE_BUSY,
    a REFERENCE_RELOADED REJECTED entry with that reason, and the tables are unchanged."""
    from fwa_agent import reference_repo

    before = reference_repo.counts(busy_context.db)
    with _write_lock(live_root / "data" / "fwa.db"):
        resp = busy_client.post("/reference/reload", params={"source": "files"})
    assert resp.status_code == 503, resp.text
    assert resp.json()["reason"] == "DATABASE_BUSY"
    events = [e for e in busy_context.audit.read_all() if e.get("event") == "REFERENCE_RELOADED"]
    assert [(e["status"], e.get("reason")) for e in events] == [("REJECTED", "DATABASE_BUSY")], events
    assert reference_repo.counts(busy_context.db) == before


def test_ac_625_1_reference_reload_db_after_edit_503(busy_client, busy_context, live_root, config):
    """AC-625-1: /reference/reload?source=db reloads config too; with a live edit needing a new snapshot under
    a held write lock it returns 503 DATABASE_BUSY."""
    _set_value(busy_context, "bands.high", config["bands"]["high"] + 5)
    with _write_lock(live_root / "data" / "fwa.db"):
        resp = busy_client.post("/reference/reload")
    assert resp.status_code == 503, resp.text
    assert resp.json()["reason"] == "DATABASE_BUSY"


def test_ac_625_1_existing_snapshot_read_without_write_lock(busy_client, busy_context, live_root, config):
    """AC-625-1: when the live edit's snapshot already exists, loading the config while another connection
    holds the write lock succeeds (the lookup takes no write lock; WAL readers are not blocked)."""
    from fwa_agent import config_repo

    _set_value(busy_context, "bands.high", config["bands"]["high"] + 5)
    first = busy_client.post("/thresholds/reload")
    assert first.status_code == 200, first.text
    version = first.json()["config_version"]
    with _write_lock(live_root / "data" / "fwa.db"):
        loaded = config_repo.load(busy_context.db, busy_context.file_config)
        assert loaded["version"] == version
        resp = busy_client.post("/thresholds/reload")
        assert resp.status_code == 200, resp.text
        assert resp.json()["config_version"] == version


def test_ac_625_1_unchanged_values_read_under_lock(busy_context, live_root, config):
    """AC-625-1 negative case: with live values equal to the file, loading under a held write lock gives the
    file version and needs no write."""
    from fwa_agent import config_repo

    with _write_lock(live_root / "data" / "fwa.db"):
        assert config_repo.load(busy_context.db, busy_context.file_config)["version"] == config["version"]


# ---------------------------------------------------------------------------- AC-620-2 category shapes on /thresholds/reload


@pytest.fixture()
def safe_client(context):
    """A client that turns an unhandled server exception into a 500 response, so a crash is asserted on."""
    from fastapi.testclient import TestClient

    from fwa_agent.api import create_app

    return TestClient(create_app(context), raise_server_exceptions=False)


def _category_rows(case: str, config: dict) -> tuple[dict, list[str], str]:
    """(rows to upsert, paths to delete, path the error must name) for a bad category shape, from the config."""
    cmap, prec = config["category_map"], config["category_precedence"]
    home = next(c for c, rules in cmap.items() if "R1_DUPLICATE_EXACT" in rules)
    first = next(iter(cmap))
    children = [f"category_map.{c}" for c in cmap]
    return {
        "map_value_string": ({f"category_map.{home}": "R1_DUPLICATE_EXACT"}, [], f"category_map.{home}"),
        "map_value_int": ({f"category_map.{first}": 5}, [], f"category_map.{first}"),
        "map_not_object": ({"category_map": 5}, children, "category_map"),
        "precedence_mixed_list": ({"category_precedence": [prec[0], 1]}, [], "category_precedence"),
    }[case]


@pytest.mark.parametrize("case", ["map_value_string", "map_value_int", "map_not_object", "precedence_mixed_list"])
def test_ac_620_2_thresholds_reload_bad_category_shape_400(safe_client, context, config, case):
    """AC-620-2: a bad category_map or category_precedence shape in config_values makes /thresholds/reload
    return 400 CONFIG_INVALID naming the path (no 500), with a THRESHOLDS_RELOADED REJECTED entry, and the
    running config is unchanged."""
    upserts, deletes, path = _category_rows(case, config)
    for p in [*deletes, *upserts]:
        context.db.execute("DELETE FROM config_values WHERE path = ?", (p,))
    for p, value in upserts.items():
        context.db.execute("INSERT INTO config_values (path, value_json) VALUES (?, ?)", (p, json.dumps(value)))
    before = copy.deepcopy(context.config)
    resp = safe_client.post("/thresholds/reload")
    assert resp.status_code == 400, resp.text
    assert resp.json()["reason"] == "CONFIG_INVALID"
    assert re.search(re.escape(path) + r"(?![.\w])", resp.json().get("detail", "")), resp.json()
    assert [e["status"] for e in _thresholds_events(context)] == ["REJECTED"]
    assert context.config == before


def test_ac_620_2_upload_bad_category_shape_400(safe_client, context, scenario, config):
    """AC-620-2: with category_precedence ["<first>", 1] in config_values, an upload returns 400 CONFIG_INVALID
    (not 500) and nothing is stored."""
    _set_value(context, "category_precedence", [config["category_precedence"][0], 1])
    lines_before = context.store.count_lines()
    resp = safe_client.post("/upload", files={"file": (
        "claims.csv", _upload(scenario, "C-990061", scenario["dos"]), "text/csv")})
    assert resp.status_code == 400, resp.text
    assert resp.json()["reason"] == "CONFIG_INVALID"
    assert context.store.count_lines() == lines_before


# ---------------------------------------------------------------------------- AC-625-2 store writes under a held lock


@pytest.fixture()
def busy_safe_client(busy_context):
    from fastapi.testclient import TestClient

    from fwa_agent.api import create_app

    return TestClient(create_app(busy_context), raise_server_exceptions=False)


def test_ac_625_2_upload_new_lines_unchanged_values_503(busy_safe_client, busy_context, live_root, scenario):
    """AC-625-2: with unchanged live values and another connection holding the write lock past the busy
    timeout, an upload with new claim lines returns 503 DATABASE_BUSY (not 500), writes a REJECTED_FILE audit
    entry with reason DATABASE_BUSY, and stores no line."""
    lines_before = busy_context.store.count_lines()
    with _write_lock(live_root / "data" / "fwa.db"):
        resp = busy_safe_client.post("/upload", files={"file": (
            "claims.csv", _upload(scenario, "C-990071", scenario["dos"]), "text/csv")})
    assert resp.status_code == 503, resp.text
    assert resp.json()["reason"] == "DATABASE_BUSY"
    rejected = [e for e in busy_context.audit.read_all() if e.get("event") == "REJECTED_FILE"]
    assert any(e.get("reason") == "DATABASE_BUSY" for e in rejected), rejected
    assert busy_context.store.count_lines() == lines_before


def test_ac_625_2_pipeline_raises_file_rejected_database_busy(busy_context, live_root, scenario):
    """AC-625-2: run() turns the locked store write into FileRejected("DATABASE_BUSY"), not OperationalError."""
    from fwa_agent.pipeline import FileRejected, run

    with _write_lock(live_root / "data" / "fwa.db"), pytest.raises(FileRejected) as info:
        run(_upload(scenario, "C-990072", scenario["dos"]), busy_context)
    assert info.value.reason == "DATABASE_BUSY"


def test_ac_625_2_upload_after_lock_released_succeeds(busy_safe_client, busy_context, live_root, scenario, config):
    """AC-625-2 negative case: once the other connection releases the lock, the same upload returns 200
    under the file version and stores the line."""
    with _write_lock(live_root / "data" / "fwa.db"):
        busy_safe_client.post("/upload", files={"file": (
            "claims.csv", _upload(scenario, "C-990073", scenario["dos"]), "text/csv")})
    lines_before = busy_context.store.count_lines()
    resp = busy_safe_client.post("/upload", files={"file": (
        "claims.csv", _upload(scenario, "C-990073", scenario["dos"]), "text/csv")})
    assert resp.status_code == 200, resp.text
    assert resp.json()["results"][0]["config_version"] == config["version"]
    assert busy_context.store.count_lines() == lines_before + 1
