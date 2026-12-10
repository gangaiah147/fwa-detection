"""Synthetic data generator with planted schemes (spec 001 tasks T011, T012).

Everything here is invented for training (Constitution Article VI): IDs, dates, fees, code pools,
the unbundling pair table and the procedure age/sex table.

Detection thresholds are read from config/thresholds.json (Article V). Match rules (R1, R2, R4, R5,
R6, R8) are planted to cross them by construction. Peer rules (R3, R7, P1) are statistical, so after
building, `_peer_problems` recomputes every peer z-score with the plan.md section 5 definition and the
dataset is rebuilt from a derived seed until every planted signal is at or above its threshold plus
`z_margin` and every clean signal is below its threshold minus `z_margin`.

    python -m fwa_agent.generate reference --out data/reference --seed 42
    python -m fwa_agent.generate claims --reference data/reference --out data/generated --seed 42
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import statistics
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from fwa_agent.schemas import CLAIM_LINE_COLUMNS, EVAL_LABEL_COLUMNS, REFERENCE_TABLES

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = ROOT / "config" / "thresholds.json"

# Synthetic code pools per specialty (ancillary codes; E/M codes come from config).
SPECIALTY_CODES: dict[str, tuple[str, ...]] = {
    "FAMILY_MEDICINE": ("36415", "81002", "93000", "77067", "90460", "76801"),
    "INTERNAL_MEDICINE": ("36415", "81002", "93000", "93010", "55700"),
    "ORTHOPEDICS": ("73560", "20610", "20604", "29881"),
    "PHYSICAL_THERAPY": ("97110", "97112", "97140", "97530"),
}
EM_SPECIALTIES: tuple[str, ...] = ("FAMILY_MEDICINE", "INTERNAL_MEDICINE", "ORTHOPEDICS")
TIMED_SPECIALTY = "PHYSICAL_THERAPY"
MINUTES_PER_TIMED_UNIT = 15
CLEAN_MAX_TIMED_UNITS = 4
EXCESS_UNITS_ABOVE_CLEAN_MAX = 8
FREQUENCY_VISITS_ABOVE_CLEAN_MAX = 10
MAX_ATTEMPTS = 10_000
ALTERED_MODIFIER_CHOICES: tuple[str, ...] = ("76", "77", "91")  # first one not watched by R7 is used
FREQUENCY_CANDIDATE = "_P1_FREQUENCY_CANDIDATE"  # internal label, resolved before output

# Invented fee schedule (USD per unit).
FEES: dict[str, float] = {
    "99211": 25.0, "99212": 55.0, "99213": 90.0, "99214": 130.0, "99215": 185.0,
    "36415": 10.0, "81002": 8.0, "93000": 30.0, "93010": 12.0, "77067": 140.0, "90460": 25.0,
    "76801": 210.0, "55700": 300.0, "73560": 45.0, "20610": 95.0, "20604": 85.0, "29881": 900.0,
    "97110": 35.0, "97112": 38.0, "97140": 33.0, "97530": 40.0,
}

# Invented reference rows. Illustrative only; not taken from any published edit list.
UNBUNDLING_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("93000", "93010", "0"),
    ("29881", "20610", "0"),
    ("97530", "97140", "1"),
    ("20610", "20604", "1"),
)
PROCEDURE_AGE_SEX: tuple[tuple[str, str, str, str], ...] = (
    ("77067", "F", "40", "74"),
    ("76801", "F", "12", "55"),
    ("55700", "M", "", ""),
    ("90460", "", "0", "18"),
)


@dataclass(frozen=True)
class GeneratorSettings:
    """Size, date range and scheme strength of the synthetic dataset.

    These shape the generated data only. Detection thresholds live in config/thresholds.json.
    """

    seed: int = 42
    start_date: date = date(2025, 1, 1)
    end_date: date = date(2025, 12, 31)
    providers_per_specialty: int = 12
    members: int = 800
    claims_per_provider: int = 60
    planted_claims_per_scheme: int = 8
    upcoding_share: float = 0.7
    modifier_overuse_rate: float = 0.5
    clean_high_share: float = 0.22
    clean_high_spread: float = 0.24
    clean_modifier_rate: float = 0.08
    clean_modifier_spread: float = 0.12
    episode_visits: tuple[int, int] = (3, 3)
    episode_gap_days: tuple[int, int] = (5, 10)
    deceased_share: float = 0.03
    max_member_age: int = 90
    z_margin: float = 0.5
    max_seed_attempts: int = 50


# ---------------------------------------------------------------- reference data (T012)

def build_reference(settings: GeneratorSettings) -> dict[str, list[dict]]:
    """Return the five reference tables. All values are strings, as written to CSV."""
    rng = random.Random(settings.seed)
    span = (settings.end_date - settings.start_date).days

    providers: list[dict] = []
    pid = 1000
    for specialty in SPECIALTY_CODES:
        for _ in range(settings.providers_per_specialty):
            pid += 1
            providers.append({"provider_id": f"P-{pid}", "specialty": specialty})

    deceased = set(rng.sample(range(settings.members), max(1, round(settings.members * settings.deceased_share))))
    members: list[dict] = []
    for i in range(settings.members):
        age = rng.randint(0, settings.max_member_age)
        birth = settings.start_date - timedelta(days=age * 365 + rng.randint(0, 364))
        death = ""
        if i in deceased:
            death = (settings.start_date + timedelta(days=rng.randint(span // 6, span - span // 6))).isoformat()
        members.append({
            "member_id": f"M-{i + 1:06d}",
            "birth_date": birth.isoformat(),
            "sex": rng.choices(("F", "M", "U"), weights=(49, 49, 2))[0],
            "date_of_death": death,
        })

    # Last provider of two E/M specialties is excluded mid-period; the second one is reinstated.
    exclusion = settings.start_date + timedelta(days=span * 55 // 100)
    reinstated = exclusion + timedelta(days=span // 6)
    excluded = [_by_specialty(providers)[s][-1] for s in ("FAMILY_MEDICINE", "ORTHOPEDICS")]
    exclusions = [
        {"provider_id": excluded[0], "exclusion_date": exclusion.isoformat(), "reinstatement_date": ""},
        {"provider_id": excluded[1], "exclusion_date": exclusion.isoformat(),
         "reinstatement_date": reinstated.isoformat()},
    ]

    return {
        "members": members,
        "providers": providers,
        "exclusions": exclusions,
        "unbundling_pairs": [dict(zip(REFERENCE_TABLES["unbundling_pairs"], row)) for row in UNBUNDLING_PAIRS],
        "procedure_age_sex": [dict(zip(REFERENCE_TABLES["procedure_age_sex"], row)) for row in PROCEDURE_AGE_SEX],
    }


def write_reference(out_dir: Path, settings: GeneratorSettings) -> None:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, rows in build_reference(settings).items():
        _write_csv(out_dir / f"{name}.csv", REFERENCE_TABLES[name], rows)


def read_reference(ref_dir: Path) -> dict[str, list[dict]]:
    ref_dir = Path(ref_dir)
    tables: dict[str, list[dict]] = {}
    for name, columns in REFERENCE_TABLES.items():
        with open(ref_dir / f"{name}.csv", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            if tuple(reader.fieldnames or ()) != columns:
                raise ValueError(f"{name}.csv header {reader.fieldnames} != {list(columns)}")
            tables[name] = [dict(row) for row in reader]
    return tables


# ---------------------------------------------------------------- claims (T011)

def generate_claims(
    reference: dict[str, list[dict]], config: dict, settings: GeneratorSettings
) -> tuple[list[dict], list[dict]]:
    """Return (claim_lines, eval_labels). Labels are one per line; fraud_label and scheme never enter the lines.

    Raises ValueError when the settings or reference cannot support every scheme, or when no derived seed
    yields peer signals that agree with the labels within `z_margin`.
    """
    _check_inputs(reference, config, settings)
    problems: list[str] = []
    for attempt in range(settings.max_seed_attempts):
        rng = random.Random(settings.seed if attempt == 0 else f"{settings.seed}:{attempt}")
        lines, labels = _ClaimBuilder(reference, config, settings, rng).build()
        problems = _peer_problems(lines, labels, reference, config, settings.z_margin)
        if not problems:
            _check_planted_counts(labels, config, settings)
            return lines, labels
    raise ValueError(f"no seed within {settings.max_seed_attempts} attempts gave clean peer signals: {problems[:3]}")


def write_claims(ref_dir: Path, out_dir: Path, config: dict, settings: GeneratorSettings) -> None:
    lines, labels = generate_claims(read_reference(ref_dir), config, settings)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_csv(out_dir / "claims_history.csv", CLAIM_LINE_COLUMNS,
               [{**ln, "billed_amount": f"{ln['billed_amount']:.2f}"} for ln in lines])
    _write_csv(out_dir / "eval_labels.csv", EVAL_LABEL_COLUMNS,
               [{**lb, "fraud_label": "true" if lb["fraud_label"] else "false"} for lb in labels])


def _check_inputs(reference: dict[str, list[dict]], config: dict, settings: GeneratorSettings) -> None:
    """Reject settings or reference data that cannot carry every scheme, with a reason (not a crash)."""
    min_group = config["peer"]["min_group_size"]
    sizes = {s: len(p) for s, p in _by_specialty(reference["providers"]).items()}
    small = {s: n for s, n in sizes.items() if n <= min_group}
    if small or settings.providers_per_specialty <= min_group:
        raise ValueError(f"each specialty needs more than peer.min_group_size ({min_group}) providers: {small}")
    missing = set(SPECIALTY_CODES) - set(sizes)
    if missing:
        raise ValueError(f"reference has no providers for specialties {sorted(missing)}")
    rules = config["rules"]
    min_volume = max(rules["R3_EM_UPCODING"]["min_em_lines"], rules["R7_MODIFIER_OVERUSE"]["min_lines"])
    if settings.claims_per_provider < min_volume:
        raise ValueError(f"claims_per_provider must be at least {min_volume} (rule volume minimums)")
    if not _plantable_pairs(reference):
        raise ValueError("unbundling_pairs has no pair with modifier_allowed 0 and untimed codes to plant R2 on")
    if not reference["exclusions"]:
        raise ValueError("exclusions is empty; R5 cannot be planted")
    grace = rules["R6_SERVICE_AFTER_DEATH"]["grace_days"]
    if not any(m["date_of_death"] and date.fromisoformat(m["date_of_death"]) + timedelta(days=grace + 1)
               <= settings.end_date for m in reference["members"]):
        raise ValueError("no deceased member with date_of_death + grace_days before end_date; R6 cannot be planted")
    if not any(any(r["cpt"] in SPECIALTY_CODES[s] for s in EM_SPECIALTIES) for r in reference["procedure_age_sex"]):
        raise ValueError("procedure_age_sex has no code used by any specialty; R8 cannot be planted")
    if all(m in rules["R7_MODIFIER_OVERUSE"]["modifiers"] for m in ALTERED_MODIFIER_CHOICES):
        raise ValueError(f"every altered-duplicate modifier {ALTERED_MODIFIER_CHOICES} is watched by R7")
    excluded = {e["provider_id"] for e in reference["exclusions"]}
    for specialty, providers in _by_specialty(reference["providers"]).items():
        needed = 3 if specialty == TIMED_SPECIALTY else 2  # PT: units, frequency and R4 providers
        if len([p for p in providers if p not in excluded]) < needed:
            raise ValueError(f"{specialty} needs at least {needed} providers that are not excluded")
    restricted = {r["cpt"] for r in reference["procedure_age_sex"]}
    paired = {c for r in reference["unbundling_pairs"] for c in (r["comprehensive_cpt"], r["component_cpt"])}
    for specialty in EM_SPECIALTIES:
        if all(c in restricted or c in paired for c in SPECIALTY_CODES[specialty]):
            raise ValueError(f"{specialty} has no code free of pair and age/sex rules to plant R5/R6 on")


def _plantable_pairs(reference: dict[str, list[dict]]) -> list[tuple[str, str]]:
    """R2 pairs from the reference CSV (not a code constant) that are not modifier-allowed and untimed."""
    timed = set(SPECIALTY_CODES[TIMED_SPECIALTY])
    return [(r["comprehensive_cpt"], r["component_cpt"]) for r in reference["unbundling_pairs"]
            if r["modifier_allowed"] == "0" and r["comprehensive_cpt"] not in timed
            and any(r["comprehensive_cpt"] in SPECIALTY_CODES[s] or r["component_cpt"] in SPECIALTY_CODES[s]
                    for s in EM_SPECIALTIES)]


def _check_planted_counts(labels: list[dict], config: dict, settings: GeneratorSettings) -> None:
    planted: dict[str, set[str]] = defaultdict(set)
    for lb in labels:
        if lb["fraud_label"]:
            planted[lb["scheme"]].add(lb["claim_id"])
    for rule_id in config["risk_score"]["rule_weights"]:
        if len(planted[rule_id]) < settings.planted_claims_per_scheme:
            raise ValueError(f"only {len(planted[rule_id])} {rule_id} claims planted; "
                             f"need {settings.planted_claims_per_scheme}")


@dataclass
class _Claim:
    dos: date
    order: int
    lines: list[dict]
    labels: list[tuple[bool, str]]


@dataclass
class _ClaimBuilder:
    reference: dict[str, list[dict]]
    config: dict
    settings: GeneratorSettings
    rng: random.Random
    claims: list[_Claim] = field(default_factory=list)
    used_keys: set[tuple[str, str, date]] = field(default_factory=set)
    pair_dates: dict[tuple[str, str], list[date]] = field(default_factory=dict)
    day_minutes: dict[tuple[str, date], int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        rules = self.config["rules"]
        self.em_codes = tuple(rules["R3_EM_UPCODING"]["em_codes"])
        self.high_codes = tuple(rules["R3_EM_UPCODING"]["high_level_codes"])
        self.low_codes = tuple(c for c in self.em_codes if c not in self.high_codes)
        self.overuse_modifier = rules["R7_MODIFIER_OVERUSE"]["modifiers"][0]
        self.max_minutes = rules["R4_IMPOSSIBLE_DAY"]["max_minutes_per_day"]
        self.grace_days = rules["R6_SERVICE_AFTER_DEATH"]["grace_days"]
        self.window_days = rules["P1_EXCESS_UNITS"]["frequency_window_days"]
        watched = set(rules["R7_MODIFIER_OVERUSE"]["modifiers"])
        self.altered_modifier = next(m for m in ALTERED_MODIFIER_CHOICES if m not in watched)

        self.members = {m["member_id"]: m for m in self.reference["members"]}
        self.member_ids = sorted(self.members)
        self.specialty = {p["provider_id"]: p["specialty"] for p in self.reference["providers"]}
        self.by_specialty = _by_specialty(self.reference["providers"])
        self.exclusions = {e["provider_id"]: e for e in self.reference["exclusions"]}
        self.pairs = {(p["comprehensive_cpt"], p["component_cpt"]) for p in self.reference["unbundling_pairs"]}
        self.procedures = {p["cpt"]: p for p in self.reference["procedure_age_sex"]}

        def first_not_excluded(specialty: str) -> str:
            return next(p for p in self.by_specialty[specialty] if p not in self.exclusions)

        self.r3_outlier = first_not_excluded("FAMILY_MEDICINE")
        self.r7_outlier = first_not_excluded("ORTHOPEDICS")
        pt = [p for p in self.by_specialty[TIMED_SPECIALTY] if p not in self.exclusions]
        self.p1_units_provider, self.p1_freq_provider, self.r4_provider = pt[0], pt[1], pt[-1]
        self.outliers = {self.r3_outlier, self.r7_outlier}
        # Clean providers get evenly spaced, exact shares so their peer z-scores stay bounded (about 2),
        # well clear of the configured thresholds; noise-free planted outliers then stand out.
        st = self.settings
        self.clean_high = self._spread({self.r3_outlier}, st.clean_high_share, st.clean_high_spread)
        self.clean_mod = self._spread({self.r7_outlier}, st.clean_modifier_rate, st.clean_modifier_spread)

    def _spread(self, skip: set[str], centre: float, width: float) -> dict[str, float]:
        shares: dict[str, float] = {}
        for specialty in EM_SPECIALTIES:
            providers = [p for p in self.by_specialty[specialty] if p not in skip]
            steps = [centre - width / 2 + width * k / max(1, len(providers) - 1) for k in range(len(providers))]
            self.rng.shuffle(steps)
            shares.update(zip(providers, steps))
        return shares

    # ---- top level

    def build(self) -> tuple[list[dict], list[dict]]:
        for specialty, providers in self.by_specialty.items():
            for provider in providers:
                self._clean_provider(provider, specialty)
        clean_lines = [ln for c in self.claims for ln, lb in zip(c.lines, c.labels) if not lb[0]]
        self._plant_duplicates(clean_lines)
        self._plant_unbundling()
        self._plant_impossible_day()
        self._plant_excluded_provider()
        self._plant_after_death()
        self._plant_age_sex()
        self._plant_excess_units()
        self._plant_excess_frequency(clean_lines)
        return self._emit()

    def _emit(self) -> tuple[list[dict], list[dict]]:
        lines: list[dict] = []
        labels: list[dict] = []
        for n, claim in enumerate(sorted(self.claims, key=lambda c: (c.dos, c.order)), start=1):
            claim_id = f"C-{n:06d}"
            for line_no, (line, (fraud, scheme)) in enumerate(zip(claim.lines, claim.labels), start=1):
                full = {**line, "claim_id": claim_id, "line_no": line_no}
                lines.append({col: full[col] for col in CLAIM_LINE_COLUMNS})
                labels.append({"claim_id": claim_id, "line_no": line_no, "fraud_label": fraud, "scheme": scheme})
        return lines, labels

    # ---- clean claims

    def _clean_provider(self, provider: str, specialty: str) -> None:
        if specialty == TIMED_SPECIALTY:
            self._clean_episodes(provider)
            return
        n = self.settings.claims_per_provider
        high_share = self.settings.upcoding_share if provider == self.r3_outlier else self.clean_high[provider]
        mod_rate = self.settings.modifier_overuse_rate if provider == self.r7_outlier else self.clean_mod[provider]
        high_flags = _fixed_flags(self.rng, n, high_share)
        mod_flags = _fixed_flags(self.rng, n, mod_rate)
        for i in range(n):
            for _ in range(MAX_ATTEMPTS):
                dos = self._random_dos()
                member = self.rng.choice(self.member_ids)
                if not self._usable(provider, member, dos):
                    continue
                lines, labels = self._em_claim(provider, specialty, member, dos, high_flags[i], mod_flags[i])
                if lines is None or not self._fits_day(provider, dos, lines):
                    continue
                self._add(provider, member, dos, lines, labels)
                break
            else:
                raise ValueError(f"could not place clean claim for {provider}; try more members or a longer date range")

    def _clean_episodes(self, provider: str) -> None:
        """Physical therapy is billed in episodes of a few visits a week or so apart (realistic frequency peers)."""
        remaining = self.settings.claims_per_provider
        seen: set[str] = set()
        for _ in range(MAX_ATTEMPTS):
            if remaining == 0:
                return
            member = self.rng.choice(self.member_ids)
            if member in seen:  # one episode per member and provider keeps clean visit counts flat
                continue
            seen.add(member)
            dos = self._random_dos()
            for _visit in range(min(remaining, self.rng.randint(*self.settings.episode_visits))):
                if dos > self.settings.end_date:
                    break
                lines = self._timed_lines(provider, member, dos)
                if (lines is not None and self._usable(provider, member, dos, allow_repeat=True)
                        and self._fits_day(provider, dos, lines)):
                    self._add(provider, member, dos, lines, [(False, "")] * len(lines))
                    remaining -= 1
                dos += timedelta(days=self.rng.randint(*self.settings.episode_gap_days))
        raise ValueError(f"could not place clean episodes for {provider}; try more members or a longer date range")

    def _em_claim(
        self, provider: str, specialty: str, member: str, dos: date, high: bool, mod: bool
    ) -> tuple[list[dict] | None, list[tuple[bool, str]] | None]:
        em = self.rng.choice(self.high_codes if high else self.low_codes)
        modifier = self.overuse_modifier if mod else ""
        lines = [self._line(provider, member, dos, em, modifier=modifier)]
        labels = [(False, "")]
        if provider == self.r3_outlier and high:
            labels = [(True, "R3_EM_UPCODING")]
        elif provider == self.r7_outlier and mod:
            labels = [(True, "R7_MODIFIER_OVERUSE")]
        pool = [c for c in SPECIALTY_CODES[specialty] if self._eligible(member, c, dos)]
        extras = self.rng.sample(pool, k=min(len(pool), 1))  # fixed line count keeps modifier rates exact
        if self._has_pair(extras):
            return None, None
        lines += [self._line(provider, member, dos, c) for c in extras]
        labels += [(False, "")] * len(extras)
        return lines, labels

    def _timed_lines(self, provider: str, member: str, dos: date) -> list[dict] | None:
        codes = self.rng.sample(SPECIALTY_CODES[TIMED_SPECIALTY], k=self.rng.randint(1, 3))
        if self._has_pair(codes):
            return None
        return [self._line(provider, member, dos, c, units=self.rng.randint(1, CLEAN_MAX_TIMED_UNITS)) for c in codes]

    # ---- planted schemes

    def _plant_duplicates(self, clean_lines: list[dict]) -> None:
        sources = [ln for ln in clean_lines
                   if ln["minutes"] == 0 and ln["modifier"] == "" and ln["cpt"] not in self.em_codes
                   and ln["provider_id"] not in self.outliers]
        k = self.settings.planted_claims_per_scheme
        picked = self.rng.sample(sources, 2 * k)
        for src in picked[:k]:
            self._add_planted(dict(src), "R1_DUPLICATE_EXACT")
        for j, src in enumerate(picked[k:]):
            altered = dict(src)
            # Change billed amount or modifier, never units, so the line does not also trip P1.
            if j % 2 == 0:
                altered["billed_amount"] = round(src["billed_amount"] * 1.25, 2)
            else:
                altered["modifier"] = self.altered_modifier
            self._add_planted(altered, "R1_DUPLICATE_ALTERED")

    def _plant_unbundling(self) -> None:
        pairs = _plantable_pairs(self.reference)
        for i in range(self.settings.planted_claims_per_scheme):
            comprehensive, component = pairs[i % len(pairs)]
            specialty = next(s for s in EM_SPECIALTIES if comprehensive in SPECIALTY_CODES[s]
                             or component in SPECIALTY_CODES[s])  # exists: _plantable_pairs filtered on it
            provider, member, dos = self._pick(self._normal_providers(specialty))
            lines = [self._line(provider, member, dos, comprehensive), self._line(provider, member, dos, component)]
            self._add(provider, member, dos, lines, [(False, ""), (True, "R2_UNBUNDLING")])

    def _plant_impossible_day(self) -> None:
        codes = ("97110", "97112", "97530")
        units = CLEAN_MAX_TIMED_UNITS
        per_claim = len(codes) * units * MINUTES_PER_TIMED_UNIT
        needed = max(self.settings.planted_claims_per_scheme, math.ceil((self.max_minutes + 1) / per_claim))
        provider = self.r4_provider
        for _ in range(MAX_ATTEMPTS):
            dos = self._random_dos()
            members = [m for m in self.member_ids if self._usable(provider, m, dos)]
            if self.day_minutes.get((provider, dos), 0) == 0 and len(members) >= needed:
                break
        else:
            raise ValueError("could not place R4 day; try more members or a longer date range")
        for member in self.rng.sample(members, needed):
            lines = [self._line(provider, member, dos, c, units=units) for c in codes]
            self._add(provider, member, dos, lines, [(True, "R4_IMPOSSIBLE_DAY")] * len(lines))

    def _plant_excluded_provider(self) -> None:
        excluded = sorted(self.exclusions)
        for i in range(self.settings.planted_claims_per_scheme):
            provider = excluded[i % len(excluded)]
            exc = self.exclusions[provider]
            start = date.fromisoformat(exc["exclusion_date"])
            stop = date.fromisoformat(exc["reinstatement_date"]) - timedelta(days=1) \
                if exc["reinstatement_date"] else self.settings.end_date
            code = self._plain_code(self.specialty[provider])
            for _ in range(MAX_ATTEMPTS):
                dos = start + timedelta(days=self.rng.randint(0, (stop - start).days))
                member = self.rng.choice(self.member_ids)
                # Member alive on the DOS so the line is R5 only, never also R6.
                if self._alive(member, dos) and self._free_pair_day(provider, member, dos):
                    break
            else:
                raise ValueError("could not place R5 claim; try more members or a longer date range")
            self._add(provider, member, dos, [self._line(provider, member, dos, code)],
                      [(True, "R5_EXCLUDED_PROVIDER")])

    def _plant_after_death(self) -> None:
        deceased = [m for m in self.member_ids if self.members[m]["date_of_death"]
                    and self._death(m) + timedelta(days=self.grace_days + 1) <= self.settings.end_date]
        for i in range(self.settings.planted_claims_per_scheme):
            member = deceased[i % len(deceased)]
            first = self._death(member) + timedelta(days=self.grace_days + 1)
            for _ in range(MAX_ATTEMPTS):
                dos = first + timedelta(days=self.rng.randint(0, (self.settings.end_date - first).days))
                provider = self.rng.choice(self._normal_providers("INTERNAL_MEDICINE"))
                if self._active(provider, dos) and self._free_pair_day(provider, member, dos):
                    break
            else:
                raise ValueError("could not place R6 claim; try more members or a longer date range")
            code = self._plain_code("INTERNAL_MEDICINE")
            self._add(provider, member, dos, [self._line(provider, member, dos, code)],
                      [(True, "R6_SERVICE_AFTER_DEATH")])

    def _plant_age_sex(self) -> None:
        rows = sorted(c for c in self.procedures if any(c in SPECIALTY_CODES[s] for s in EM_SPECIALTIES))
        for i in range(self.settings.planted_claims_per_scheme):
            cpt = rows[i % len(rows)]  # non-empty: checked in _check_inputs
            specialty = next(s for s in EM_SPECIALTIES if cpt in SPECIALTY_CODES[s])
            for _ in range(MAX_ATTEMPTS):
                provider, member, dos = self._pick(self._normal_providers(specialty))
                if not self._eligible(member, cpt, dos):
                    break
            else:
                raise ValueError("could not place R8 claim; try more members or a longer date range")
            self._add(provider, member, dos, [self._line(provider, member, dos, cpt)],
                      [(True, "R8_AGE_SEX_MISMATCH")])

    def _plant_excess_units(self) -> None:
        units = CLEAN_MAX_TIMED_UNITS + EXCESS_UNITS_ABOVE_CLEAN_MAX
        provider = self.p1_units_provider
        for _ in range(self.settings.planted_claims_per_scheme):
            for _ in range(MAX_ATTEMPTS):
                provider, member, dos = self._pick([provider])
                line = self._line(provider, member, dos, "97110", units=units)
                if self._fits_day(provider, dos, [line]):
                    break
            else:
                raise ValueError("could not place P1 units claim; try more members or a longer date range")
            self._add(provider, member, dos, [line], [(True, "P1_EXCESS_UNITS")])

    def _plant_excess_frequency(self, clean_lines: list[dict]) -> None:
        pt = set(self.by_specialty[TIMED_SPECIALTY])
        pair_days: dict[tuple[str, str], set[date]] = {}
        # Later visits in the series cross the frequency threshold; _peer_problems labels exactly those.
        for ln in clean_lines:
            if ln["provider_id"] in pt:
                pair_days.setdefault((ln["member_id"], ln["provider_id"]), set()).add(date.fromisoformat(ln["dos"]))
        clean_max = max((_max_in_window(d, self.window_days) for d in pair_days.values()), default=0)
        visits = min(self.window_days, clean_max + FREQUENCY_VISITS_ABOVE_CLEAN_MAX)
        if visits <= clean_max:
            raise ValueError("frequency window too short to plant P1 frequency")
        provider = self.p1_freq_provider
        last_start = (self.settings.end_date - self.settings.start_date).days - self.window_days + 1
        for _ in range(MAX_ATTEMPTS):
            start = self.settings.start_date + timedelta(days=self.rng.randint(0, last_start))
            days = [start + timedelta(days=d) for d in sorted(self.rng.sample(range(self.window_days), visits))]
            member = self.rng.choice(self.member_ids)
            if (member, provider) in pair_days or not all(self._usable(provider, member, d, allow_repeat=True)
                                                          for d in days):
                continue
            claims = [(d, [self._line(provider, member, d, "97110", units=self.rng.randint(1, 2))]) for d in days]
            if all(self._fits_day(provider, d, lines) for d, lines in claims):
                for d, lines in claims:
                    self._add(provider, member, d, lines, [(True, FREQUENCY_CANDIDATE)])
                return
        raise ValueError("could not place P1 frequency visits; try more members or a longer date range")

    # ---- helpers

    def _line(self, provider: str, member: str, dos: date, cpt: str, units: int = 1, modifier: str = "") -> dict:
        timed = cpt in SPECIALTY_CODES[TIMED_SPECIALTY]
        return {
            "member_id": member, "provider_id": provider, "dos": dos.isoformat(), "cpt": cpt,
            "billed_amount": round(FEES[cpt] * units * self.rng.uniform(0.9, 1.1), 2),
            "modifier": modifier, "units": units, "minutes": units * MINUTES_PER_TIMED_UNIT if timed else 0,
        }

    def _add(self, provider: str, member: str, dos: date, lines: list[dict], labels: list[tuple[bool, str]]) -> None:
        self.used_keys.add((member, provider, dos))
        self.pair_dates.setdefault((member, provider), []).append(dos)
        self.day_minutes[(provider, dos)] = self.day_minutes.get((provider, dos), 0) + sum(ln["minutes"] for ln in lines)
        self.claims.append(_Claim(dos, len(self.claims), lines, labels))

    def _add_planted(self, line: dict, scheme: str) -> None:
        """Add a one-line claim that intentionally repeats an existing key (R1)."""
        dos = date.fromisoformat(line["dos"])
        self.claims.append(_Claim(dos, len(self.claims), [line], [(True, scheme)]))

    def _pick(self, providers: list[str]) -> tuple[str, str, date]:
        for _ in range(MAX_ATTEMPTS):
            provider = self.rng.choice(providers)
            member = self.rng.choice(self.member_ids)
            dos = self._random_dos()
            if self._usable(provider, member, dos):
                return provider, member, dos
        raise ValueError("could not find a free member-provider-day; try more members or a longer date range")

    def _usable(self, provider: str, member: str, dos: date, allow_repeat: bool = False) -> bool:
        """Free member-provider-day, provider not excluded, member alive. Unless `allow_repeat`, the member has no
        other visit with this provider within the P1 frequency window, so only episodes and the planted
        series create repeat visits (keeps clean frequency z bounded)."""
        if (member, provider, dos) in self.used_keys or not self._active(provider, dos) or not self._alive(member, dos):
            return False
        if allow_repeat:
            return True
        return all(abs((d - dos).days) >= self.window_days for d in self.pair_dates.get((member, provider), ()))

    def _free_pair_day(self, provider: str, member: str, dos: date) -> bool:
        """Day unused and no other visit of this member to this provider within the frequency window."""
        return (member, provider, dos) not in self.used_keys and all(
            abs((d - dos).days) >= self.window_days for d in self.pair_dates.get((member, provider), ()))

    def _active(self, provider: str, dos: date) -> bool:
        exc = self.exclusions.get(provider)
        if exc is None or dos < date.fromisoformat(exc["exclusion_date"]):
            return True
        return bool(exc["reinstatement_date"]) and dos >= date.fromisoformat(exc["reinstatement_date"])

    def _alive(self, member: str, dos: date) -> bool:
        return not self.members[member]["date_of_death"] or dos <= self._death(member)

    def _death(self, member: str) -> date:
        return date.fromisoformat(self.members[member]["date_of_death"])

    def _eligible(self, member: str, cpt: str, dos: date) -> bool:
        rule = self.procedures.get(cpt)
        if rule is None:
            return True
        m = self.members[member]
        if rule["allowed_sex"] and m["sex"] != rule["allowed_sex"]:
            return False
        age = age_on(date.fromisoformat(m["birth_date"]), dos)
        if rule["min_age"] and age < int(rule["min_age"]):
            return False
        return not (rule["max_age"] and age > int(rule["max_age"]))

    def _has_pair(self, codes: list[str]) -> bool:
        return any((a, b) in self.pairs for a in codes for b in codes)

    def _fits_day(self, provider: str, dos: date, lines: list[dict]) -> bool:
        return self.day_minutes.get((provider, dos), 0) + sum(ln["minutes"] for ln in lines) <= self.max_minutes

    def _normal_providers(self, specialty: str) -> list[str]:
        return [p for p in self.by_specialty[specialty] if p not in self.outliers and p not in self.exclusions]

    def _plain_code(self, specialty: str) -> str:
        """First code of the specialty that is neither timed, age/sex restricted nor in a pair."""
        paired = {c for pair in self.pairs for c in pair}
        return next(c for c in SPECIALTY_CODES[specialty] if c not in self.procedures and c not in paired)

    def _random_dos(self) -> date:
        span = (self.settings.end_date - self.settings.start_date).days
        return self.settings.start_date + timedelta(days=self.rng.randint(0, span))


# ---------------------------------------------------------------- shared helpers

def age_on(birth: date, on: date) -> int:
    """Age in whole years on a date (spec AC-R8-4)."""
    return on.year - birth.year - ((on.month, on.day) < (birth.month, birth.day))


def _by_specialty(providers: list[dict]) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    for p in providers:
        groups.setdefault(p["specialty"], []).append(p["provider_id"])
    return groups


def _fixed_flags(rng: random.Random, n: int, share: float) -> list[bool]:
    k = round(n * share)
    flags = [True] * k + [False] * (n - k)
    rng.shuffle(flags)
    return flags


def _max_in_window(days: set[date], window: int) -> int:
    ordered = sorted(days)
    best = 0
    lo = 0
    for hi, d in enumerate(ordered):
        while (d - ordered[lo]).days >= window:
            lo += 1
        best = max(best, hi - lo + 1)
    return best


def _write_csv(path: Path, columns: tuple[str, ...], rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


# ---------------------------------------------------------------- peer ground truth
# Same definition as plan.md section 5: leave-one-out by provider, population std, peers of the same
# specialty meeting the volume minimum, z undefined with fewer than peer.min_group_size peers or zero std.
# When peers.py lands (T051) this should call it, so labels and detection cannot drift apart.

def _peer_z(value: float, peers: list[float], min_peers: int) -> float | None:
    """z of a provider's value against its peers (the provider itself already left out)."""
    if len(peers) < min_peers:
        return None
    sd = statistics.pstdev(peers)
    return None if sd == 0 else (value - statistics.fmean(peers)) / sd


def _peer_problems(
    lines: list[dict], labels: list[dict], reference: dict[str, list[dict]], config: dict, margin: float
) -> list[str]:
    """Resolve P1 frequency candidates in place and list every peer signal that disagrees with its label."""
    rules = config["rules"]
    min_group = config["peer"]["min_group_size"]
    specialty = {p["provider_id"]: p["specialty"] for p in reference["providers"]}
    problems: list[str] = []

    by_provider: dict[str, list[int]] = defaultdict(list)
    for i, ln in enumerate(lines):
        by_provider[ln["provider_id"]].append(i)

    def provider_z(value_of, volume_of, minimum: int) -> dict[str, float | None]:
        values = {p: value_of(idx) for p, idx in by_provider.items() if volume_of(idx) >= minimum}
        return {p: _peer_z(v, [values[q] for q in values if q != p and specialty[q] == specialty[p]], min_group)
                for p, v in values.items()}

    def check_provider_rule(zs: list[dict[str, float | None]], threshold: float, scheme: str) -> None:
        """Planted providers cross threshold + margin on at least one feature; clean ones stay under threshold - margin."""
        for p, idx in by_provider.items():
            values = [z[p] for z in zs if z.get(p) is not None]
            top = max(values, default=None)
            planted = any(labels[i]["scheme"] == scheme for i in idx)
            if planted and (top is None or top < threshold + margin):
                problems.append(f"{scheme} planted provider {p} z={top}")
            if not planted and top is not None and top >= threshold - margin:
                problems.append(f"{scheme} clean provider {p} z={top:.2f}")

    r3 = rules["R3_EM_UPCODING"]
    em, high = set(r3["em_codes"]), set(r3["high_level_codes"])
    share = provider_z(
        lambda idx: sum(lines[i]["cpt"] in high for i in idx) / max(1, sum(lines[i]["cpt"] in em for i in idx)),
        lambda idx: sum(lines[i]["cpt"] in em for i in idx), r3["min_em_lines"])
    check_provider_rule([share], r3["z_threshold"], "R3_EM_UPCODING")
    r7 = rules["R7_MODIFIER_OVERUSE"]
    mod_z = {m: provider_z(lambda idx, m=m: sum(lines[i]["modifier"] == m for i in idx) / len(idx),
                           len, r7["min_lines"]) for m in r7["modifiers"]}
    check_provider_rule(list(mod_z.values()), r7["z_threshold"], "R7_MODIFIER_OVERUSE")
    for i, lb in enumerate(labels):
        if lb["scheme"] == "R7_MODIFIER_OVERUSE":
            z = mod_z.get(lines[i]["modifier"], {}).get(lines[i]["provider_id"])
            if z is None or z < r7["z_threshold"]:
                problems.append(f"R7 label on line {lb['claim_id']}:{lb['line_no']} without an over-used modifier")

    p1 = rules["P1_EXCESS_UNITS"]
    units_z = _line_z(lines, lambda i: lines[i]["units"], p1["min_lines"], min_group,
                      key=lambda ln: (specialty[ln["provider_id"]], ln["cpt"]))
    counts = _visit_counts(lines, p1["frequency_window_days"])
    freq_z = _line_z(lines, lambda i: counts[i], p1["min_lines"], min_group,
                     key=lambda ln: specialty[ln["provider_id"]])
    planted_pairs = set()
    candidates = hits = 0
    for i, lb in enumerate(labels):
        if lb["scheme"] == FREQUENCY_CANDIDATE:
            hit = freq_z[i] is not None and freq_z[i] >= p1["frequency_z_threshold"]
            lb["fraud_label"], lb["scheme"] = hit, "P1_EXCESS_UNITS" if hit else ""
            planted_pairs.add((lines[i]["member_id"], lines[i]["provider_id"]))
            candidates, hits = candidates + 1, hits + hit
    if candidates and not hits:
        problems.append("P1 frequency series planted but no visit crosses frequency_z_threshold")
    for i, lb in enumerate(labels):
        uz, fz = units_z[i], freq_z[i]
        if lb["scheme"] == "P1_EXCESS_UNITS":
            if not ((uz is not None and uz >= p1["units_z_threshold"])
                    or (fz is not None and fz >= p1["frequency_z_threshold"])):
                problems.append(f"P1 planted line {lb['claim_id']}:{lb['line_no']} below thresholds")
            continue
        if uz is not None and uz >= p1["units_z_threshold"] - margin:
            problems.append(f"P1 units on unlabelled line {lb['claim_id']}:{lb['line_no']} z={uz:.2f}")
        on_series = (lines[i]["member_id"], lines[i]["provider_id"]) in planted_pairs
        limit = p1["frequency_z_threshold"] - (0 if on_series else margin)
        if fz is not None and fz >= limit:
            problems.append(f"P1 frequency on unlabelled line {lb['claim_id']}:{lb['line_no']} z={fz:.2f}")
    return problems


def _line_z(lines: list[dict], value_of, min_lines: int, min_peers: int, key) -> list[float | None]:
    """Line-level leave-one-provider-out z within peer groups given by `key`, using running sums.

    Undefined with fewer than `min_lines` peer lines or fewer than `min_peers` other providers (AC-004-1).
    """
    group_sum: dict = defaultdict(lambda: [0, 0.0, 0.0])
    own_sum: dict = defaultdict(lambda: [0, 0.0, 0.0])
    group_providers: dict = defaultdict(set)
    for i, ln in enumerate(lines):
        v = float(value_of(i))
        group_providers[key(ln)].add(ln["provider_id"])
        for acc in (group_sum[key(ln)], own_sum[(key(ln), ln["provider_id"])]):
            acc[0] += 1
            acc[1] += v
            acc[2] += v * v
    out: list[float | None] = []
    for i, ln in enumerate(lines):
        g, o = group_sum[key(ln)], own_sum[(key(ln), ln["provider_id"])]
        n, s, ss = g[0] - o[0], g[1] - o[1], g[2] - o[2]
        if n < min_lines or len(group_providers[key(ln)] - {ln["provider_id"]}) < min_peers:
            out.append(None)
            continue
        mean = s / n
        var = max(0.0, ss / n - mean * mean)
        out.append(None if var < 1e-12 else (float(value_of(i)) - mean) / math.sqrt(var))
    return out


def _visit_counts(lines: list[dict], window_days: int) -> list[int]:
    """Distinct DOS for the line's member and provider in [dos - (window - 1), dos] (spec AC-P1-2)."""
    days: dict[tuple[str, str], list[date]] = defaultdict(list)
    for ln in lines:
        days[(ln["member_id"], ln["provider_id"])].append(date.fromisoformat(ln["dos"]))
    distinct = {k: sorted(set(v)) for k, v in days.items()}
    counts = []
    for ln in lines:
        ds = distinct[(ln["member_id"], ln["provider_id"])]
        d = date.fromisoformat(ln["dos"])
        counts.append(bisect_right(ds, d) - bisect_left(ds, d - timedelta(days=window_days - 1)))
    return counts


# ---------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m fwa_agent.generate", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("reference", "claims"):
        p = sub.add_parser(name)
        p.add_argument("--out", type=Path, required=True)
        p.add_argument("--seed", type=int, default=GeneratorSettings.seed)
        if name == "reference":
            p.add_argument("--providers-per-specialty", type=int, default=GeneratorSettings.providers_per_specialty)
            p.add_argument("--members", type=int, default=GeneratorSettings.members)
        else:
            p.add_argument("--reference", type=Path, required=True)
            p.add_argument("--claims-per-provider", type=int, default=GeneratorSettings.claims_per_provider)
            p.add_argument("--planted-per-scheme", type=int, default=GeneratorSettings.planted_claims_per_scheme)
            p.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
            # Accepted for backward compatibility; the loaded reference decides provider counts.
            p.add_argument("--providers-per-specialty", type=int, default=GeneratorSettings.providers_per_specialty)
            p.add_argument("--members", type=int, default=GeneratorSettings.members)
    args = parser.parse_args(argv)
    settings = GeneratorSettings(
        seed=args.seed,
        providers_per_specialty=args.providers_per_specialty,
        members=args.members,
        claims_per_provider=getattr(args, "claims_per_provider", GeneratorSettings.claims_per_provider),
        planted_claims_per_scheme=getattr(args, "planted_per_scheme", GeneratorSettings.planted_claims_per_scheme),
    )
    if args.command == "reference":
        write_reference(args.out, settings)
    else:
        with open(args.config, encoding="utf-8") as f:
            config = json.load(f)
        write_claims(args.reference, args.out, config, settings)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
