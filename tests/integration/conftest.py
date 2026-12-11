"""Integration fixtures (spec 001 T057, T070, T071). Scenario code lives in tests/fixtures/fwa_world.py."""

from __future__ import annotations

import pytest
from fwa_world import World, build_world


@pytest.fixture(scope="module")
def world(tmp_path_factory, config) -> World:
    return build_world(tmp_path_factory.mktemp("fwa_world"), config)
