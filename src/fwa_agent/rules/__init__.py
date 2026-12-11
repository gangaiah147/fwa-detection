"""Rule registry in spec 001 section 4 order (task T027). Disabled rules are skipped (AC-003-4)."""

from __future__ import annotations

from fwa_agent.rules.base import Rule, RuleEnv
from fwa_agent.rules.p1_excess_units import ExcessUnits
from fwa_agent.rules.r1_duplicates import DuplicateAltered, DuplicateExact
from fwa_agent.rules.r2_unbundling import Unbundling
from fwa_agent.rules.r3_em_upcoding import EmUpcoding
from fwa_agent.rules.r4_impossible_day import ImpossibleDay
from fwa_agent.rules.r5_excluded_provider import ExcludedProvider
from fwa_agent.rules.r6_service_after_death import ServiceAfterDeath
from fwa_agent.rules.r7_modifier_overuse import ModifierOveruse
from fwa_agent.rules.r8_age_sex_mismatch import AgeSexMismatch

__all__ = ["Rule", "RuleEnv", "enabled_rules", "registry"]

_REGISTRY: tuple[type[Rule], ...] = (
    DuplicateExact, DuplicateAltered, Unbundling, EmUpcoding, ImpossibleDay,
    ExcludedProvider, ServiceAfterDeath, ModifierOveruse, AgeSexMismatch, ExcessUnits,
)


def registry() -> list[type[Rule]]:
    return list(_REGISTRY)


def enabled_rules(config: dict) -> list[Rule]:
    return [cls() for cls in _REGISTRY if config["rules"][cls.RULE_ID]["enabled"]]
