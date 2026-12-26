"""Peer-signal ground truth for the synthetic generator (task T011; AC-R3-1, AC-R3-2, AC-R7-1, AC-R7-2,
AC-P1-1, AC-P1-2, AC-P1-3, AC-004-1, AC-004-3).

Agreed peer definition (plan.md section 5), computed here independently of the generator:
- Leave-one-out by provider, population std (statistics.pstdev).
- Peers are the OTHER providers of the same specialty that meet the rule's volume minimum.
- Fewer than peer.min_group_size peers, or peer std == 0, means z is undefined and the rule cannot fire.
- R3 feature: high_level_codes lines / em_codes lines; volume = E/M line count >= min_em_lines.
- R7 feature per modifier m: lines with modifier m / all lines; volume = all lines >= min_lines.
- P1 units, per line: peers = units of same-specialty, same-CPT lines of OTHER providers (>= min_lines lines).
- P1 frequency, per line: count = distinct DOS for the same member and provider in
  [dos - (frequency_window_days - 1), dos]; peers = counts of same-specialty lines of OTHER providers
  (>= min_lines lines).

Planted outliers must clear their threshold by GeneratorSettings().z_margin, and clean data must stay
below threshold - z_margin, so the eval is not decided by noise. Every number comes from
config/thresholds.json or GeneratorSettings. Expected to FAIL until the generator implements this.
"""

from __future__ import annotations

import copy
import dataclasses
import statistics
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

import pytest

from fwa_agent import generate

SMALL = generate.GeneratorSettings(providers_per_specialty=6, members=200, claims_per_provider=30,
                                   planted_claims_per_scheme=3)
SMALL_SEEDS = (1, 7, 24, 29, 42)
DATASETS = [pytest.param(dataclasses.replace(SMALL, seed=s), id=f"small-seed{s}") for s in SMALL_SEEDS]
DATASETS.append(pytest.param(generate.GeneratorSettings(seed=42), id="default-seed42"))

R3 = "R3_EM_UPCODING"
R7 = "R7_MODIFIER_OVERUSE"
P1 = "P1_EXCESS_UNITS"
R1_SCHEMES = ("R1_DUPLICATE_EXACT", "R1_DUPLICATE_ALTERED")


# ---------------------------------------------------------------------------- independent peer maths

def loo_z(value: float, peers: list[float], min_peers: int) -> float | None:
    """z of value against peers (population std). None when too few peers or zero variance."""
    if len(peers) < min_peers or len(peers) == 0:
        return None
    sd = statistics.pstdev(peers)
    if sd == 0:
        return None
    return (value - statistics.fmean(peers)) / sd


def provider_z(features: dict[str, float | None], specialty: dict[str, str], min_group: int) -> dict[str, float | None]:
    """Leave-one-out z per provider. A None feature means the provider is below the volume minimum."""
    out: dict[str, float | None] = {}
    for p, value in features.items():
        if value is None:
            out[p] = None
            continue
        peers = [v for q, v in features.items() if q != p and specialty[q] == specialty[p] and v is not None]
        out[p] = loo_z(value, peers, min_group)
    return out


def lkey(line: dict) -> tuple[str, int]:
    return (line["claim_id"], line["line_no"])


@dataclass
class Truth:
    settings: generate.GeneratorSettings
    lines: list[dict]
    scheme: dict[tuple[str, int], str]
    specialty: dict[str, str]
    r3_z: dict[str, float | None]
    r7_z: dict[tuple[str, str], float | None]
    units_z: dict[tuple[str, int], float | None]
    freq_z: dict[tuple[str, int], float | None]

    def labelled(self, rule_id: str) -> list[dict]:
        return [ln for ln in self.lines if self.scheme[lkey(ln)] == rule_id]

    def providers_with(self, rule_id: str) -> set[str]:
        return {ln["provider_id"] for ln in self.labelled(rule_id)}


def _r3_z(lines, providers, specialty, config) -> dict[str, float | None]:
    cfg = config["rules"][R3]
    em: dict[str, int] = defaultdict(int)
    high: dict[str, int] = defaultdict(int)
    for ln in lines:
        if ln["cpt"] in cfg["em_codes"]:
            em[ln["provider_id"]] += 1
            high[ln["provider_id"]] += ln["cpt"] in cfg["high_level_codes"]
    features = {p: (high[p] / em[p] if em[p] >= cfg["min_em_lines"] else None) for p in providers}
    return provider_z(features, specialty, config["peer"]["min_group_size"])


def _r7_z(lines, providers, specialty, config) -> dict[tuple[str, str], float | None]:
    cfg = config["rules"][R7]
    total: dict[str, int] = defaultdict(int)
    with_mod: dict[tuple[str, str], int] = defaultdict(int)
    for ln in lines:
        total[ln["provider_id"]] += 1
        with_mod[(ln["provider_id"], ln["modifier"])] += 1
    out: dict[tuple[str, str], float | None] = {}
    for m in cfg["modifiers"]:
        features = {p: (with_mod[(p, m)] / total[p] if total[p] >= cfg["min_lines"] else None) for p in providers}
        for p, z in provider_z(features, specialty, config["peer"]["min_group_size"]).items():
            out[(p, m)] = z
    return out


def _line_z(lines, values: dict, group_of, specialty, config) -> dict[tuple[str, int], float | None]:
    """Per-line z of values[line] against the same group's lines from OTHER providers (P1)."""
    min_lines = config["rules"][P1]["min_lines"]
    min_group = config["peer"]["min_group_size"]
    by_group: dict[tuple, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for ln in lines:
        by_group[group_of(ln)][ln["provider_id"]].append(values[lkey(ln)])
    peer_cache: dict[tuple, list[float] | None] = {}
    out: dict[tuple[str, int], float | None] = {}
    for ln in lines:
        g, p = group_of(ln), ln["provider_id"]
        if (g, p) not in peer_cache:
            others = {q: vs for q, vs in by_group[g].items() if q != p}
            peers = [v for vs in others.values() for v in vs]
            peer_cache[(g, p)] = peers if len(peers) >= min_lines and len(others) >= min_group else None
        peers = peer_cache[(g, p)]
        out[lkey(ln)] = None if peers is None else loo_z(values[lkey(ln)], peers, 1)
    return out


def _visit_counts(lines, window: int) -> dict[tuple[str, int], int]:
    pair_days: dict[tuple[str, str], set[date]] = defaultdict(set)
    for ln in lines:
        pair_days[(ln["member_id"], ln["provider_id"])].add(date.fromisoformat(ln["dos"]))
    ordered = {k: sorted(v) for k, v in pair_days.items()}
    counts: dict[tuple[str, int], int] = {}
    for ln in lines:
        days = ordered[(ln["member_id"], ln["provider_id"])]
        dos = date.fromisoformat(ln["dos"])
        counts[lkey(ln)] = bisect_right(days, dos) - bisect_left(days, dos - timedelta(days=window - 1))
    return counts


@pytest.fixture(scope="module", params=DATASETS)
def truth(request, config) -> Truth:
    settings = request.param
    reference = generate.build_reference(settings)
    lines, labels = generate.generate_claims(reference, config, settings)
    specialty = {p["provider_id"]: p["specialty"] for p in reference["providers"]}
    providers = sorted(specialty)
    units = {lkey(ln): ln["units"] for ln in lines}
    visits = _visit_counts(lines, config["rules"][P1]["frequency_window_days"])
    return Truth(
        settings=settings,
        lines=lines,
        scheme={(lab["claim_id"], lab["line_no"]): lab["scheme"] for lab in labels},
        specialty=specialty,
        r3_z=_r3_z(lines, providers, specialty, config),
        r7_z=_r7_z(lines, providers, specialty, config),
        units_z=_line_z(lines, units, lambda ln: (specialty[ln["provider_id"]], ln["cpt"]), specialty, config),
        freq_z=_line_z(lines, visits, lambda ln: (specialty[ln["provider_id"]],), specialty, config),
    )


@pytest.fixture(scope="module")
def margin() -> float:
    return generate.GeneratorSettings().z_margin


def at_or_above(z: float | None, limit: float) -> bool:
    return z is not None and z >= limit


def below(z: float | None, limit: float) -> bool:
    """Undefined z counts as below: the rule cannot fire on it."""
    return z is None or z < limit


def test_t011_settings_has_z_margin():
    """T011: GeneratorSettings carries a positive float z_margin used to separate planted from clean data."""
    m = generate.GeneratorSettings().z_margin
    assert isinstance(m, float) and m > 0


# ---------------------------------------------------------------------------- R3

def test_ac_r3_1_planted_provider_crosses_threshold_with_margin(truth, config, margin):
    """AC-R3-1: every provider owning R3-labelled lines has high-level E/M share z >= z_threshold + margin."""
    thr = config["rules"][R3]["z_threshold"]
    outliers = truth.providers_with(R3)
    assert outliers, "no R3 lines planted"
    for p in outliers:
        assert at_or_above(truth.r3_z[p], thr + margin), (p, truth.r3_z[p])


def test_ac_r3_2_clean_providers_below_threshold(truth, config, margin):
    """AC-R3-2: every provider with no R3-labelled line has z undefined or < z_threshold - margin."""
    thr = config["rules"][R3]["z_threshold"]
    outliers = truth.providers_with(R3)
    for p, z in truth.r3_z.items():
        if p not in outliers:
            assert below(z, thr - margin), (p, z)


def test_ac_r3_1_labels_only_high_level_lines(truth, config):
    """AC-R3-1, AC-R3-4: R3 labels sit only on high_level_codes lines, and every high-level line of an R3 provider is labelled."""
    high = set(config["rules"][R3]["high_level_codes"])
    hits = truth.labelled(R3)
    assert hits
    for ln in hits:
        assert ln["cpt"] in high, ln
    outliers = truth.providers_with(R3)
    for ln in truth.lines:
        if ln["provider_id"] in outliers and ln["cpt"] in high:
            assert truth.scheme[lkey(ln)] == R3, ln


# ---------------------------------------------------------------------------- R7

def test_ac_r7_1_planted_provider_crosses_threshold_with_margin(truth, config, margin):
    """AC-R7-1: for every R7 provider, each modifier on its R7-labelled lines has rate z >= z_threshold + margin."""
    thr = config["rules"][R7]["z_threshold"]
    hits = truth.labelled(R7)
    assert hits, "no R7 lines planted"
    for p, m in {(ln["provider_id"], ln["modifier"]) for ln in hits}:
        assert m in config["rules"][R7]["modifiers"], (p, m)
        assert at_or_above(truth.r7_z[(p, m)], thr + margin), (p, m, truth.r7_z[(p, m)])


def test_ac_r7_2_clean_providers_below_threshold(truth, config, margin):
    """AC-R7-2: every provider with no R7-labelled line has z undefined or < z_threshold - margin for every modifier."""
    thr = config["rules"][R7]["z_threshold"]
    outliers = truth.providers_with(R7)
    for (p, m), z in truth.r7_z.items():
        if p not in outliers:
            assert below(z, thr - margin), (p, m, z)


def test_ac_r7_1_labels_only_overused_modifier_lines(truth, config):
    """AC-R7-1: R7 labels sit only on lines carrying an over-used modifier, and every line of an R7 provider carrying a modifier with z >= z_threshold is labelled."""
    thr = config["rules"][R7]["z_threshold"]
    hits = truth.labelled(R7)
    assert hits
    for ln in hits:
        assert at_or_above(truth.r7_z.get((ln["provider_id"], ln["modifier"])), thr), ln
    outliers = truth.providers_with(R7)
    for ln in truth.lines:
        p = ln["provider_id"]
        if p in outliers and at_or_above(truth.r7_z.get((p, ln["modifier"])), thr):
            assert truth.scheme[lkey(ln)] == R7, ln


# ---------------------------------------------------------------------------- P1

def test_ac_p1_1_units(truth, config, margin):
    """AC-P1-1, AC-P1-3: some P1 line crosses units_z_threshold; no line without a P1 label reaches units_z_threshold - margin."""
    thr = config["rules"][P1]["units_z_threshold"]
    assert any(at_or_above(truth.units_z[lkey(ln)], thr) for ln in truth.labelled(P1)), "no units outlier planted"
    for ln in truth.lines:
        if truth.scheme[lkey(ln)] != P1:
            assert below(truth.units_z[lkey(ln)], thr - margin), (ln, truth.units_z[lkey(ln)])


def test_ac_p1_2_frequency(truth, config, margin):
    """AC-P1-2, AC-P1-3: every P1 line crosses a P1 threshold; clean pairs stay below frequency_z_threshold - margin; unlabelled lines on planted pairs stay below frequency_z_threshold."""
    cfg = config["rules"][P1]
    u_thr, f_thr = cfg["units_z_threshold"], cfg["frequency_z_threshold"]
    hits = truth.labelled(P1)
    assert hits
    assert any(at_or_above(truth.freq_z[lkey(ln)], f_thr) for ln in hits), "no frequency outlier planted"
    for ln in hits:
        k = lkey(ln)
        assert at_or_above(truth.units_z[k], u_thr) or at_or_above(truth.freq_z[k], f_thr), \
            (ln, truth.units_z[k], truth.freq_z[k])
    planted_pairs = {(ln["member_id"], ln["provider_id"]) for ln in hits}
    for ln in truth.lines:
        k = lkey(ln)
        if truth.scheme[k] == P1:
            continue
        if (ln["member_id"], ln["provider_id"]) in planted_pairs:
            assert below(truth.freq_z[k], f_thr), (ln, truth.freq_z[k])
        else:
            assert below(truth.freq_z[k], f_thr - margin), (ln, truth.freq_z[k])


def test_t011_no_scheme_overlap(truth, config):
    """T011 / AC-P1-1: R1 duplicate lines (exact or altered) never reach units_z_threshold, so they cannot trip P1."""
    thr = config["rules"][P1]["units_z_threshold"]
    dups = [ln for ln in truth.lines if truth.scheme[lkey(ln)] in R1_SCHEMES]
    assert dups
    for ln in dups:
        assert below(truth.units_z[lkey(ln)], thr), (ln, truth.units_z[lkey(ln)])


# ---------------------------------------------------------------------------- settings and reference checks

def test_t011_check_uses_loaded_reference(config):
    """T011 / AC-004-1: a reference with only min_group_size providers per specialty raises ValueError, even when settings claim more."""
    min_group = config["peer"]["min_group_size"]
    reference = generate.build_reference(generate.GeneratorSettings(providers_per_specialty=min_group))
    settings = generate.GeneratorSettings()
    assert settings.providers_per_specialty > min_group  # precondition: settings alone would pass
    with pytest.raises(ValueError):
        generate.generate_claims(reference, config, settings)


def _empty_table(table: str):
    def apply(reference: dict) -> None:
        reference[table] = []
    return apply


def _no_deaths(reference: dict) -> None:
    for m in reference["members"]:
        m["date_of_death"] = ""


@pytest.mark.parametrize("mutate", [
    pytest.param(_empty_table("unbundling_pairs"), id="unbundling_pairs"),
    pytest.param(_empty_table("exclusions"), id="exclusions"),
    pytest.param(_empty_table("procedure_age_sex"), id="procedure_age_sex"),
    pytest.param(_no_deaths, id="date_of_death"),
])
def test_t011_empty_reference_tables_raise_value_error(mutate, config):
    """T011 / FR-R2, FR-R5, FR-R6, FR-R8: a reference with nothing to plant a scheme on raises ValueError (not ZeroDivisionError or StopIteration)."""
    reference = copy.deepcopy(generate.build_reference(SMALL))
    mutate(reference)
    with pytest.raises(ValueError):
        generate.generate_claims(reference, config, SMALL)


def test_t011_r2_respects_csv_modifier_allowed(config):
    """T011 / FR-R2: with modifier_allowed = "1" on every pair in the reference CSV, no R2 pair is left, so ValueError."""
    reference = copy.deepcopy(generate.build_reference(SMALL))
    assert reference["unbundling_pairs"]
    for pair in reference["unbundling_pairs"]:
        pair["modifier_allowed"] = "1"
    with pytest.raises(ValueError):
        generate.generate_claims(reference, config, SMALL)


# ---------------------------------------------------------------------------- seed sweep and robustness (T011)

R5 = "R5_EXCLUDED_PROVIDER"
SWEEP_SEEDS = range(1, 61)


@dataclass
class SweepRun:
    seed: int
    reference: dict
    lines: list[dict]
    scheme: dict[tuple[str, int], str]
    error: str = ""


@pytest.fixture(scope="module")
def seed_sweep(config) -> list[SweepRun]:
    """SMALL settings, seeds 1..60, each generated once and shared by the sweep tests."""
    runs: list[SweepRun] = []
    for s in SWEEP_SEEDS:
        settings = dataclasses.replace(SMALL, seed=s)
        reference = generate.build_reference(settings)
        try:
            lines, labels = generate.generate_claims(reference, config, settings)
        except Exception as exc:  # noqa: BLE001 - recorded so the sweep reports every failing seed, not just the first
            runs.append(SweepRun(s, reference, [], {}, f"{type(exc).__name__}: {exc}"))
            continue
        scheme = {(lab["claim_id"], lab["line_no"]): lab["scheme"] for lab in labels}
        runs.append(SweepRun(s, reference, lines, scheme))
    return runs


def _r5_after_death(lines: list[dict], scheme: dict[tuple[str, int], str], reference: dict) -> list[dict]:
    death = {m["member_id"]: date.fromisoformat(m["date_of_death"])
             for m in reference["members"] if m["date_of_death"]}
    return [ln for ln in lines if scheme[lkey(ln)] == R5 and ln["member_id"] in death
            and date.fromisoformat(ln["dos"]) > death[ln["member_id"]]]


def test_t011_r5_lines_not_after_death(truth):
    """T011 / AC-R5-1: no R5_EXCLUDED_PROVIDER line has dos after its member's date_of_death, so R5 never overlaps R6 (existing datasets)."""
    reference = generate.build_reference(truth.settings)
    assert truth.labelled(R5), "no R5 lines planted"
    bad = _r5_after_death(truth.lines, truth.scheme, reference)
    assert not bad, bad[:3]


def test_t011_r5_lines_not_after_death_seed_sweep(seed_sweep):
    """T011 / AC-R5-1: for SMALL settings seeds 1..60, no R5_EXCLUDED_PROVIDER line has dos after the member's date_of_death."""
    errors = [(r.seed, r.error) for r in seed_sweep if r.error]
    assert not errors, errors[:3]
    bad = {r.seed: _r5_after_death(r.lines, r.scheme, r.reference)[:1] for r in seed_sweep}
    bad = {s: v for s, v in bad.items() if v}
    assert not bad, bad


def test_ac_p1_2_frequency_outlier_present_every_seed(seed_sweep, config):
    """AC-P1-2: for SMALL settings seeds 1..60, at least one P1-labelled line reaches frequency_z_threshold."""
    cfg = config["rules"][P1]
    errors = [(r.seed, r.error) for r in seed_sweep if r.error]
    assert not errors, errors[:3]
    missing: list[int] = []
    for r in seed_sweep:
        specialty = {p["provider_id"]: p["specialty"] for p in r.reference["providers"]}
        visits = _visit_counts(r.lines, cfg["frequency_window_days"])
        freq_z = _line_z(r.lines, visits, lambda ln, sp=specialty: (sp[ln["provider_id"]],), specialty, config)
        if not any(r.scheme[lkey(ln)] == P1 and at_or_above(freq_z[lkey(ln)], cfg["frequency_z_threshold"])
                   for ln in r.lines):
            missing.append(r.seed)
    assert not missing, f"no P1 frequency outlier for seeds {missing}"


def test_t011_only_known_schemes(truth, config):
    """T011 / NFR-006: every label scheme is "" or a rule_id in risk_score.rule_weights; no internal candidate label leaks."""
    known = set(config["risk_score"]["rule_weights"]) | {""}
    unknown = {s for s in truth.scheme.values() if s not in known}
    assert not unknown, unknown


def _forcing(original, forced_calls: int | None):
    """Wrap _peer_problems: return ["forced"] for the first forced_calls calls (all calls if None), then delegate."""
    calls = {"n": 0}

    def wrapper(*args, **kwargs):
        calls["n"] += 1
        if forced_calls is None or calls["n"] <= forced_calls:
            return ["forced"]
        return original(*args, **kwargs)

    return wrapper, calls


def test_t011_retry_is_deterministic_and_bounded(monkeypatch, config):
    """T011: retries use derived seeds deterministically (same output twice, different from the unforced run) and stop after max_seed_attempts with ValueError."""
    settings = dataclasses.replace(SMALL, seed=SMALL_SEEDS[0])
    reference = generate.build_reference(settings)
    original = generate._peer_problems

    unpatched = generate.generate_claims(copy.deepcopy(reference), config, settings)
    runs = []
    for _ in range(2):
        wrapper, calls = _forcing(original, forced_calls=2)
        monkeypatch.setattr(generate, "_peer_problems", wrapper)
        runs.append(generate.generate_claims(copy.deepcopy(reference), config, settings))
        assert calls["n"] >= 3, calls
    assert runs[0] == runs[1]
    assert runs[0] != unpatched, "forced retries should build from a different derived seed"

    bounded = dataclasses.replace(settings, max_seed_attempts=3)
    wrapper, calls = _forcing(original, forced_calls=None)
    monkeypatch.setattr(generate, "_peer_problems", wrapper)
    with pytest.raises(ValueError, match=rf"\b{bounded.max_seed_attempts}\b"):
        generate.generate_claims(copy.deepcopy(reference), config, bounded)
    assert calls["n"] == bounded.max_seed_attempts


def test_t011_watched_altered_modifiers_raise_value_error(config):
    """T011 / FR-R7: when R7 watches every altered-duplicate modifier choice, generate_claims raises ValueError (not StopIteration)."""
    cfg = copy.deepcopy(config)
    cfg["rules"][R7]["modifiers"] = ["25", "59", "76", "77", "91"]
    with pytest.raises(ValueError):
        generate.generate_claims(generate.build_reference(SMALL), cfg, SMALL)


def test_t011_all_providers_excluded_raises_value_error(config):
    """T011 / FR-R3, FR-R5: when every FAMILY_MEDICINE provider is excluded from start_date with no reinstatement, ValueError (not StopIteration)."""
    reference = copy.deepcopy(generate.build_reference(SMALL))
    family = [p["provider_id"] for p in reference["providers"] if p["specialty"] == "FAMILY_MEDICINE"]
    assert family
    kept = [e for e in reference["exclusions"] if e["provider_id"] not in family]
    reference["exclusions"] = kept + [
        {"provider_id": p, "exclusion_date": SMALL.start_date.isoformat(), "reinstatement_date": ""} for p in family]
    with pytest.raises(ValueError):
        generate.generate_claims(reference, config, SMALL)
