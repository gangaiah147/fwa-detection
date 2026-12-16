"""Shared pytest fixtures for the FWA Detection POC tests.

Thresholds are always read from config/thresholds.json (Constitution Article V); tests never copy numbers.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES_DIR = ROOT / "tests" / "fixtures"
CONFIG_PATH = ROOT / "config" / "thresholds.json"
CONTRACTS_DIR = ROOT / "specs" / "001-fwa-detection-agent" / "contracts"

# Fixture helper scripts (build_fixtures.py, oversize.py) live in tests/fixtures and are imported by tests.
if str(FIXTURES_DIR) not in sys.path:
    sys.path.insert(0, str(FIXTURES_DIR))


def load_config() -> dict:
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="session")
def root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def config() -> dict:
    return load_config()


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    return FIXTURES_DIR


@pytest.fixture(scope="session")
def contracts_dir() -> Path:
    return CONTRACTS_DIR


@pytest.fixture(scope="session")
def fixture_config(config) -> dict:
    """Config copy whose population.reference_dir is tests/fixtures/reference (thresholds unchanged)."""
    from fwa_test_support import fixture_reference_config

    return fixture_reference_config(config)


@pytest.fixture()
def fixture_reference_db():
    """A fresh Database(":memory:") holding the mock reference set in tests/fixtures/reference (spec 006)."""
    from fwa_test_support import fixture_reference_db as build

    return build()


@pytest.fixture(scope="session")
def fixture_reference():
    """The mock reference set, loaded into an in-memory DB and read back with reference_repo.load (spec 006:
    the agent reads reference data only from the database)."""
    from fwa_test_support import fixture_reference_db as build

    from fwa_agent import reference_repo

    return reference_repo.load(build())


@pytest.fixture(scope="session")
def agent_result_validator(contracts_dir):
    from jsonschema import Draft202012Validator

    with open(contracts_dir / "agent-result.schema.json", encoding="utf-8") as f:
        schema = json.load(f)
    return Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
