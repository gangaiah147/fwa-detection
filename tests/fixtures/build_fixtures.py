"""Build the synthetic test fixtures in tests/fixtures/ (spec 001, task T013).

All data is synthetic (Constitution Article VI): fake IDs with C-/M-/P- prefixes, no names, no NPIs.
Every value that depends on config (thresholds, match fields, bypass modifiers, peer sizes) is read from
config/thresholds.json here, so fixtures cannot drift from config. test_fixtures_wellformed.py rebuilds the
fixtures in memory and fails if the committed files differ: rerun this script after a config change.

Usage (from the repo root):
    python tests/fixtures/build_fixtures.py
"""

from __future__ import annotations

import csv
import io
import json
import statistics
import sys
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from fwa_agent import schemas

COLS = schemas.CLAIM_LINE_COLUMNS
AS_OF_DATE = "2026-12-10"

# Specialties (synthetic labels).
SPEC_EM = "FAMILY_MEDICINE"          # R3/R7 peer population
SPEC_CLAIM = "INTERNAL_MEDICINE"     # claim-level rule files
SPEC_UNITS = "PHYSICAL_THERAPY"      # P1 peer population
SPEC_EXCLUDED = "GENERAL_SURGERY"    # R5

# Claim-level providers.
P_MAIN = "P-2001"
P_OTHER = "P-2002"
P_TIMED = "P-2003"
P_EXCLUDED = "P-5001"
P_REINSTATED = "P-5002"
EXCLUSION_DATE = date(2025, 3, 1)
REINSTATED_EXCLUSION_DATE = date(2025, 2, 1)
REINSTATEMENT_DATE = date(2025, 8, 1)

# Named members (synthetic).
M_ADULT_F = "M-900001"
M_ADULT_M = "M-900002"
M_DECEASED = "M-900003"
M_SEX_U = "M-900004"
M_AGE_18 = "M-900005"   # 18 on 2025-03-01
M_AGE_19 = "M-900006"   # 19 on 2025-03-01, 18 on 2025-02-28
M_CHILD = "M-900007"
M_INFANT = "M-900008"   # 0 on 2025-03-01, 1 on 2025-09-01
DEATH_DATE = date(2025, 6, 15)

NAMED_MEMBERS = [
    (M_ADULT_F, "1980-05-15", "F", ""),
    (M_ADULT_M, "1975-03-02", "M", ""),
    (M_DECEASED, "1950-01-10", "F", DEATH_DATE.isoformat()),
    (M_SEX_U, "1990-01-01", "U", ""),
    (M_AGE_18, "2007-03-01", "F", ""),
    (M_AGE_19, "2006-03-01", "M", ""),
    (M_CHILD, "2020-06-01", "M", ""),
    (M_INFANT, "2024-09-01", "F", ""),
]

# Synthetic pair and procedure tables (invented for training; not a real edit list).
UNBUNDLING_PAIRS = [("80053", "80048", "0"), ("93000", "93010", "1")]
PROCEDURE_AGE_SEX = [("59400", "F", "12", "55"), ("55700", "M", "18", ""), ("90633", "", "1", "18")]
AGE_CPT = "90633"
AGE_MIN, AGE_MAX = 1, 18
UNITS_CPT = "97110"
TIMED_CPT = "97110"

EM_AMOUNT_BASE = 30.0
EM_AMOUNT_STEP = 40.0


# ---------------------------------------------------------------------------- helpers

def line(claim_id: str, line_no: int, member_id: str, provider_id: str, dos: date | str, cpt: str,
         billed_amount: float | str, modifier: str = "", units: int | str = 1, minutes: int | str = 0) -> dict:
    """One claim line with every value as the string written to CSV."""
    amount = billed_amount if isinstance(billed_amount, str) else f"{billed_amount:.2f}"
    return {
        "claim_id": claim_id, "line_no": str(line_no), "member_id": member_id, "provider_id": provider_id,
        "dos": dos if isinstance(dos, str) else dos.isoformat(), "cpt": cpt, "billed_amount": amount,
        "modifier": modifier, "units": str(units), "minutes": str(minutes),
    }


def to_csv(columns: tuple[str, ...], rows: list[dict]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(columns), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return buf.getvalue()


def loo_z(values: dict[str, float], key: str) -> float | None:
    """Leave-one-out z-score with population std (ddof=0); None when peer std is 0."""
    others = [v for k, v in values.items() if k != key]
    sd = statistics.pstdev(others)
    if sd == 0:
        return None
    return (values[key] - statistics.fmean(others)) / sd


def z_against(value: float, peers: list[float]) -> float | None:
    sd = statistics.pstdev(peers)
    if sd == 0:
        return None
    return (value - statistics.fmean(peers)) / sd


def visits_in_window(dates: list[date], window_days: int) -> int:
    """Max over the pair's DOS of distinct DOS in the window_days days ending on that DOS."""
    distinct = sorted(set(dates))
    best = 0
    for d in distinct:
        start = d - timedelta(days=window_days - 1)
        best = max(best, sum(1 for x in distinct if start <= x <= d))
    return best


def _check_2025(rows: list[dict], name: str) -> None:
    for r in rows:
        if not r["dos"].startswith("2025-"):
            raise ValueError(f"{name}: DOS {r['dos']} outside 2025; config values do not fit the fixture design")


class _Ids:
    def __init__(self, start: int) -> None:
        self.n = start

    def next(self) -> str:
        cid = f"C-{self.n:06d}"
        self.n += 1
        return cid


# ---------------------------------------------------------------------------- sizes from config

def peer_sizes(config: dict) -> dict[str, int]:
    min_group = int(config["peer"]["min_group_size"])
    r3 = config["rules"]["R3_EM_UPCODING"]
    r7 = config["rules"]["R7_MODIFIER_OVERUSE"]
    p1 = config["rules"]["P1_EXCESS_UNITS"]
    return {
        "providers": min_group + 1,  # the scored provider plus exactly min_group_size peers (AC-004-1 boundary)
        "em_lines": max(int(r3["min_em_lines"]), int(r7["min_lines"])),
        "p1_lines": int(p1["min_lines"]),
    }


def em_provider_ids(config: dict) -> list[str]:
    return [f"P-{1001 + i}" for i in range(peer_sizes(config)["providers"])]


def units_provider_ids(config: dict) -> list[str]:
    return [f"P-{3001 + i}" for i in range(peer_sizes(config)["providers"])]


def pool_member_ids(config: dict) -> list[str]:
    sizes = peer_sizes(config)
    n = max(60, sizes["em_lines"] + 10, sizes["p1_lines"] + 10)
    return [f"M-{910001 + i}" for i in range(n)]


# ---------------------------------------------------------------------------- reference

def build_reference(config: dict) -> dict[str, list[dict]]:
    members = [dict(zip(schemas.MEMBER_COLUMNS, m)) for m in NAMED_MEMBERS]
    for i, mid in enumerate(pool_member_ids(config)):
        members.append({"member_id": mid, "birth_date": date(1960 + i % 30, 1 + i % 12, 1 + i % 28).isoformat(),
                        "sex": "F" if i % 2 == 0 else "M", "date_of_death": ""})
    providers = [{"provider_id": p, "specialty": SPEC_EM} for p in em_provider_ids(config)]
    providers += [{"provider_id": p, "specialty": SPEC_CLAIM} for p in (P_MAIN, P_OTHER, P_TIMED)]
    providers += [{"provider_id": p, "specialty": SPEC_UNITS} for p in units_provider_ids(config)]
    providers += [{"provider_id": p, "specialty": SPEC_EXCLUDED} for p in (P_EXCLUDED, P_REINSTATED)]
    exclusions = [
        {"provider_id": P_EXCLUDED, "exclusion_date": EXCLUSION_DATE.isoformat(), "reinstatement_date": ""},
        {"provider_id": P_REINSTATED, "exclusion_date": REINSTATED_EXCLUSION_DATE.isoformat(),
         "reinstatement_date": REINSTATEMENT_DATE.isoformat()},
    ]
    pairs = [dict(zip(schemas.UNBUNDLING_PAIR_COLUMNS, p)) for p in UNBUNDLING_PAIRS]
    procs = [dict(zip(schemas.PROCEDURE_AGE_SEX_COLUMNS, p)) for p in PROCEDURE_AGE_SEX]
    return {"members": members, "providers": providers, "exclusions": exclusions,
            "unbundling_pairs": pairs, "procedure_age_sex": procs}


# ---------------------------------------------------------------------------- claim-level rule files

def r1_files(config: dict) -> dict[str, list[dict]]:
    d = date(2025, 4, 10)
    exact_hit = [
        line("C-110001", 1, M_ADULT_F, P_MAIN, d, "99213", 120.0),
        line("C-110002", 1, M_ADULT_F, P_MAIN, d, "99213", 120.0),
    ]
    exact_near = [  # AC-R1-4: same member, provider, CPT; DOS one day apart
        line("C-111001", 1, M_ADULT_F, P_MAIN, d, "99213", 120.0),
        line("C-111002", 1, M_ADULT_F, P_MAIN, d + timedelta(days=1), "99213", 120.0),
    ]
    d2 = date(2025, 4, 15)
    altered_hit = [
        line("C-120001", 1, M_ADULT_M, P_MAIN, d2, "99214", 175.0),
        line("C-120002", 1, M_ADULT_M, P_MAIN, d2, "99214", 175.0, modifier="25"),
        line("C-120003", 1, M_ADULT_F, P_OTHER, date(2025, 5, 20), "99213", 120.0),
        line("C-120004", 1, M_ADULT_F, P_OTHER, date(2025, 5, 20), "99213", 135.0),
    ]
    altered_near = [  # AC-R1-4: altered values but DOS one day apart
        line("C-121001", 1, M_ADULT_M, P_MAIN, d2, "99214", 175.0),
        line("C-121002", 1, M_ADULT_M, P_MAIN, d2 + timedelta(days=1), "99214", 175.0, modifier="25"),
    ]
    return {"claims_r1_exact_hit.csv": exact_hit, "claims_r1_exact_near_miss.csv": exact_near,
            "claims_r1_altered_hit.csv": altered_hit, "claims_r1_altered_near_miss.csv": altered_near}


def r2_files(config: dict) -> dict[str, list[dict]]:
    bypass = config["rules"]["R2_UNBUNDLING"]["bypass_modifiers"][0]
    (comp_a, part_a, _), (comp_b, part_b, allowed_b) = UNBUNDLING_PAIRS
    if allowed_b != "1":
        raise ValueError("second fixture pair must be modifier-allowed")
    hit = [
        line("C-130001", 1, M_ADULT_F, P_MAIN, date(2025, 5, 5), comp_a, 48.0),
        line("C-130001", 2, M_ADULT_F, P_MAIN, date(2025, 5, 5), part_a, 36.0),
        # pair split across two claims, same member/provider/DOS
        line("C-130002", 1, M_ADULT_M, P_MAIN, date(2025, 5, 6), comp_b, 40.0),
        line("C-130003", 1, M_ADULT_M, P_MAIN, date(2025, 5, 6), part_b, 22.0),
    ]
    near = [
        # AC-R2-3: different DOS
        line("C-131001", 1, M_ADULT_F, P_MAIN, date(2025, 5, 5), comp_a, 48.0),
        line("C-131002", 1, M_ADULT_F, P_MAIN, date(2025, 5, 6), part_a, 36.0),
        # AC-R2-2: bypass modifier on a modifier-allowed pair
        line("C-131003", 1, M_ADULT_M, P_MAIN, date(2025, 5, 7), comp_b, 40.0),
        line("C-131003", 2, M_ADULT_M, P_MAIN, date(2025, 5, 7), part_b, 22.0, modifier=bypass),
        # AC-R2-3: different providers
        line("C-131004", 1, M_ADULT_F, P_MAIN, date(2025, 5, 8), comp_a, 48.0),
        line("C-131005", 1, M_ADULT_F, P_OTHER, date(2025, 5, 8), part_a, 36.0),
    ]
    return {"claims_r2_hit.csv": hit, "claims_r2_near_miss.csv": near}


def _minutes_split(total: int, parts: int) -> list[int]:
    parts = max(1, min(parts, total)) if total > 0 else 1
    base = total // parts
    out = [base] * parts
    out[-1] += total - base * parts
    return out


def r4_files(config: dict, pool: list[str]) -> dict[str, list[dict]]:
    limit = int(config["rules"]["R4_IMPOSSIBLE_DAY"]["max_minutes_per_day"])
    d = date(2025, 6, 2)

    def day(start: int, total: int, prefix: int) -> list[dict]:
        rows = []
        for i, mins in enumerate(_minutes_split(total, 4)):
            rows.append(line(f"C-{prefix + i:06d}", 1, pool[start + i], P_TIMED, d, TIMED_CPT, 60.0, minutes=mins))
        return rows

    hit = day(0, limit + 1, 140001)                # just above: total = max + 1
    near = day(0, limit, 141001)                   # exactly at max: R4 shall not fire (AC-R4-2)
    near.append(line("C-141100", 1, pool[10], P_TIMED, d, "99213", 95.0, minutes=0))  # AC-R4-3
    return {"claims_r4_hit.csv": hit, "claims_r4_near_miss.csv": near}


def r5_files(config: dict) -> dict[str, list[dict]]:
    one = timedelta(days=1)
    hit = [
        line("C-150001", 1, M_ADULT_F, P_EXCLUDED, EXCLUSION_DATE, "99213", 95.0),            # on exclusion date
        line("C-150002", 1, M_ADULT_M, P_EXCLUDED, EXCLUSION_DATE + timedelta(days=30), "99213", 95.0),
        line("C-150003", 1, M_ADULT_F, P_REINSTATED, REINSTATEMENT_DATE - one, "99213", 95.0),  # day before reinstated
    ]
    near = [
        line("C-151001", 1, M_ADULT_F, P_EXCLUDED, EXCLUSION_DATE - one, "99213", 95.0),        # AC-R5-2
        line("C-151002", 1, M_ADULT_M, P_REINSTATED, REINSTATEMENT_DATE, "99213", 95.0),        # AC-R5-3
        line("C-151003", 1, M_ADULT_F, P_REINSTATED, REINSTATED_EXCLUSION_DATE - one, "99213", 95.0),
    ]
    return {"claims_r5_hit.csv": hit, "claims_r5_near_miss.csv": near}


def r6_files(config: dict) -> dict[str, list[dict]]:
    grace = int(config["rules"]["R6_SERVICE_AFTER_DEATH"]["grace_days"])
    hit = [
        line("C-160001", 1, M_DECEASED, P_MAIN, DEATH_DATE + timedelta(days=grace + 1), "99213", 95.0),
        line("C-160002", 1, M_DECEASED, P_MAIN, DEATH_DATE + timedelta(days=grace + 30), "99214", 140.0),
    ]
    near = [
        line("C-161001", 1, M_DECEASED, P_MAIN, DEATH_DATE, "99213", 95.0),                    # AC-R6-2 on death date
        line("C-161003", 1, M_DECEASED, P_MAIN, DEATH_DATE - timedelta(days=10), "99213", 95.0),
        line("C-161004", 1, M_ADULT_F, P_MAIN, DEATH_DATE + timedelta(days=30), "99213", 95.0),  # AC-R6-3
    ]
    if grace > 0:  # last day of grace (AC-R6-2)
        near.insert(1, line("C-161002", 1, M_DECEASED, P_MAIN, DEATH_DATE + timedelta(days=grace), "99212", 60.0))
    return {"claims_r6_hit.csv": hit, "claims_r6_near_miss.csv": near}


def r8_files(config: dict) -> dict[str, list[dict]]:
    hit = [
        line("C-180001", 1, M_ADULT_M, P_MAIN, date(2025, 3, 10), "59400", 900.0),   # sex mismatch (F-only code)
        line("C-180002", 1, M_AGE_19, P_MAIN, date(2025, 3, 1), AGE_CPT, 80.0),      # age 19 > max 18
        line("C-180003", 1, M_ADULT_F, P_MAIN, date(2025, 3, 11), "55700", 400.0),   # sex mismatch (M-only code)
        line("C-180004", 1, M_INFANT, P_MAIN, date(2025, 3, 1), AGE_CPT, 80.0),      # age 0 < min 1
    ]
    near = [
        line("C-181001", 1, M_ADULT_F, P_MAIN, date(2025, 3, 10), "59400", 900.0),   # sex matches, age in range
        line("C-181002", 1, M_AGE_18, P_MAIN, date(2025, 3, 1), AGE_CPT, 80.0),      # age exactly max
        line("C-181003", 1, M_INFANT, P_MAIN, date(2025, 9, 1), AGE_CPT, 80.0),      # age exactly min
        line("C-181004", 1, M_ADULT_M, P_MAIN, date(2025, 3, 11), "55700", 400.0),   # sex matches, age >= min
        line("C-181005", 1, M_ADULT_M, P_MAIN, date(2025, 3, 12), "99213", 95.0),    # AC-R8-3 not in table
        line("C-181006", 1, M_AGE_19, P_MAIN, date(2025, 2, 28), AGE_CPT, 80.0),     # AC-R8-4 age 18 on DOS
    ]
    return {"claims_r8_hit.csv": hit, "claims_r8_near_miss.csv": near}


# ---------------------------------------------------------------------------- peer populations

def r3_r7_file(config: dict, pool: list[str]) -> list[dict]:
    r3 = config["rules"]["R3_EM_UPCODING"]
    r7 = config["rules"]["R7_MODIFIER_OVERUSE"]
    high = list(r3["high_level_codes"])
    low = [c for c in r3["em_codes"] if c not in high]
    if not high or not low:
        raise ValueError("R3 fixture needs both high-level and low-level E/M codes in config")
    mod = "25" if "25" in r7["modifiers"] else r7["modifiers"][0]
    amount = {c: EM_AMOUNT_BASE + EM_AMOUNT_STEP * i for i, c in enumerate(r3["em_codes"])}
    n_lines = peer_sizes(config)["em_lines"]
    step = max(1, min(3, 330 // n_lines))
    ids = _Ids(300001)
    rows: list[dict] = []
    for k, pid in enumerate(em_provider_ids(config)):
        outlier = k == 0
        n_high = n_lines - 2 if outlier else 2 + (k % 3)
        n_mod = n_lines - 2 if outlier else 1 + (k % 2)
        for i in range(n_lines):
            cpt = high[i % len(high)] if i < n_high else low[i % len(low)]
            modifier = mod if (i < n_mod if outlier else i >= n_lines - n_mod) else ""
            dos = date(2025, 1, 6) + timedelta(days=i * step)
            rows.append(line(ids.next(), 1, pool[(k * 7 + i) % len(pool)], pid, dos, cpt, amount[cpt], modifier))
    _check_peer_outlier(config, rows)
    return rows


def _check_peer_outlier(config: dict, rows: list[dict]) -> None:
    r3 = config["rules"]["R3_EM_UPCODING"]
    r7 = config["rules"]["R7_MODIFIER_OVERUSE"]
    mod = "25" if "25" in r7["modifiers"] else r7["modifiers"][0]
    by_p: dict[str, list[dict]] = {}
    for r in rows:
        by_p.setdefault(r["provider_id"], []).append(r)
    share = {p: sum(r["cpt"] in r3["high_level_codes"] for r in ls) / sum(r["cpt"] in r3["em_codes"] for r in ls)
             for p, ls in by_p.items()}
    rate = {p: sum(r["modifier"] == mod for r in ls) / len(ls) for p, ls in by_p.items()}
    outlier = em_provider_ids(config)[0]
    for name, values, thr in (("share", share, r3["z_threshold"]), ("rate", rate, r7["z_threshold"])):
        z = loo_z(values, outlier)
        if z is None or z < thr:
            raise ValueError(f"R3/R7 fixture: outlier {name} z={z} below threshold {thr}")
        for p in values:
            zp = loo_z(values, p)
            if p != outlier and zp is not None and zp >= thr:
                raise ValueError(f"R3/R7 fixture: peer {p} {name} z={zp} reaches threshold {thr}")


def p1_file(config: dict, pool: list[str]) -> list[dict]:
    p1 = config["rules"]["P1_EXCESS_UNITS"]
    window = int(p1["frequency_window_days"])
    n_lines = peer_sizes(config)["p1_lines"]
    step = max(1, min(5, 300 // n_lines))
    providers = units_provider_ids(config)
    ids = _Ids(400001)
    rows: list[dict] = []
    for k, pid in enumerate(providers):
        for i in range(n_lines):
            member = pool[i // 2] if i < n_lines // 2 else pool[i]  # first half: 2 visits per member, then 1
            units = 1 + (i + k) % 3
            dos = date(2025, 2, 3) + timedelta(days=i * step)
            rows.append(line(ids.next(), 1, member, pid, dos, UNITS_CPT, 35.0 * units, units=units))

    # Frequency outlier: one member-provider pair of the outlier provider with many distinct DOS in one window.
    outlier = providers[0]
    peer_pairs: dict[tuple[str, str], list[date]] = {}
    for r in rows:
        if r["provider_id"] != outlier:
            peer_pairs.setdefault((r["member_id"], r["provider_id"]), []).append(date.fromisoformat(r["dos"]))
    peer_visits = [visits_in_window(v, window) for v in peer_pairs.values()]
    visits = max(peer_visits) + 1
    while (z_against(visits, peer_visits) or 0) < p1["frequency_z_threshold"]:
        visits += 1
    if visits > window or z_against(visits, peer_visits) is None:
        raise ValueError("P1 fixture: frequency outlier does not fit in frequency_window_days")
    freq_member = pool[-1]
    for i in range(visits):
        rows.append(line(f"C-{409001 + i:06d}", 1, freq_member, outlier, date(2025, 9, 1) + timedelta(days=i),
                         UNITS_CPT, 35.0))

    # Units outlier: one line of the outlier provider with units far above every other line of this CPT.
    others = [int(r["units"]) for r in rows]
    units = max(others) + 1
    while True:
        z_excl = z_against(units, others)
        z_incl = z_against(units, others + [units])
        if z_excl is not None and z_incl is not None and min(z_excl, z_incl) >= p1["units_z_threshold"]:
            break
        units += 1
        if units > 10_000:
            raise ValueError("P1 fixture: cannot reach units_z_threshold")
    rows.append(line("C-408001", 1, pool[0], outlier, date(2025, 11, 3), UNITS_CPT, 35.0 * units, units=units))
    return rows


# ---------------------------------------------------------------------------- invalid lines

def invalid_files(config: dict) -> tuple[list[dict], dict]:
    d = date(2025, 7, 1)
    as_of = date.fromisoformat(AS_OF_DATE)
    rows: list[dict] = []
    rejections: dict[str, str] = {}
    valid: list[str] = []

    def add(row: dict, reason: str | None) -> None:
        rows.append(row)
        key = f"{row['claim_id']}:{row['line_no']}"
        if reason is None:
            valid.append(key)
        else:
            rejections[key] = reason

    base = {"member_id": M_ADULT_F, "provider_id": P_MAIN}
    add(line("C-190001", 1, "", P_MAIN, d, "99213", 95.0), "MISSING_FIELD:member_id")
    add(line("C-190002", 1, M_ADULT_F, P_MAIN, d, "99213", ""), "MISSING_FIELD:billed_amount")
    add(line("C-190003", 1, M_ADULT_F, P_MAIN, "", "99213", 95.0), "MISSING_FIELD:dos")
    add(line("C-190004", 1, M_ADULT_F, P_MAIN, d, "", 95.0), "MISSING_FIELD:cpt")
    add(line("C-190005", 1, M_ADULT_F, P_MAIN, d, "99213", -10.0), "INVALID_VALUE:billed_amount")
    add(line("C-190006", 1, M_ADULT_F, P_MAIN, as_of + timedelta(days=1), "99213", 95.0), "FUTURE_DOS")
    add(line("C-190006", 2, M_ADULT_F, P_MAIN, as_of, "99212", 60.0), None)  # DOS exactly as_of_date: valid
    add(line("C-190007", 1, "M-999999", P_MAIN, d, "99213", 95.0), "UNKNOWN_REFERENCE:member_id")
    add(line("C-190008", 1, M_ADULT_F, "P-9999", d, "99213", 95.0), "UNKNOWN_REFERENCE:provider_id")
    add(line("C-190009", 1, M_ADULT_F, P_MAIN, d, "99213", 95.0), None)  # first occurrence is valid
    rows.append(line("C-190009", 1, M_ADULT_F, P_MAIN, d, "99214", 140.0))  # second occurrence
    rejections["C-190009:1"] = "DUPLICATE_LINE_KEY"
    add(line("C-190009", 2, M_ADULT_F, P_MAIN, d, "80053", 48.0), None)
    add(line("C-190010", 1, base["member_id"], base["provider_id"], d, "99213", 95.0), None)
    add(line("C-190010", 2, M_ADULT_M, P_MAIN, d, "99212", 60.0), "INCONSISTENT_CLAIM:member_id")
    add(line("C-190010", 3, M_ADULT_F, P_OTHER, d, "80053", 48.0), "INCONSISTENT_CLAIM:provider_id")
    # Line 1 fails AC-002-1, so line 2 is the lowest-numbered valid line and sets the claim's member (AC-002-6).
    add(line("C-190011", 1, "", P_MAIN, d, "99213", 95.0), "MISSING_FIELD:member_id")
    add(line("C-190011", 2, M_ADULT_M, P_MAIN, d, "99213", 95.0), None)
    add(line("C-190011", 3, M_ADULT_F, P_MAIN, d, "99212", 60.0), "INCONSISTENT_CLAIM:member_id")
    # Every line rejected: no result for this claim (AC-002-5).
    add(line("C-190012", 1, M_ADULT_F, P_MAIN, d, "99213", -1.0), "INVALID_VALUE:billed_amount")
    add(line("C-190012", 2, M_ADULT_F, P_MAIN, as_of + timedelta(days=30), "99213", 95.0), "FUTURE_DOS")

    valid_claims = {k.split(":")[0] for k in valid}
    all_claims = sorted({r["claim_id"] for r in rows})
    expected = {
        "as_of_date": AS_OF_DATE,
        "note": ("Synthetic. Keys are claim_id:line_no. Run validation with as_of_date above. For "
                 "DUPLICATE_LINE_KEY the first occurrence of the key is valid and the reason applies to the "
                 "second and later occurrences (AC-002-4)."),
        "rejections": rejections,
        "valid": valid,
        "claims_without_result": [c for c in all_claims if c not in valid_claims],
    }
    return rows, expected


# ---------------------------------------------------------------------------- assemble

def build_all(config: dict) -> dict[str, str]:
    """Return {relative posix path under tests/fixtures: file content} for every committed fixture."""
    ref = build_reference(config)
    pool = pool_member_ids(config)
    out: dict[str, str] = {}
    for table, columns in schemas.REFERENCE_TABLES.items():
        out[f"reference/{table}.csv"] = to_csv(columns, ref[table])

    claim_files: dict[str, list[dict]] = {}
    claim_files.update(r1_files(config))
    claim_files.update(r2_files(config))
    claim_files.update(r4_files(config, pool))
    claim_files.update(r5_files(config))
    claim_files.update(r6_files(config))
    claim_files.update(r8_files(config))
    claim_files["claims_r3_r7_hit.csv"] = r3_r7_file(config, pool)
    claim_files["claims_p1_hit.csv"] = p1_file(config, pool)
    for name, rows in claim_files.items():
        _check_2025(rows, name)
        out[name] = to_csv(COLS, rows)

    invalid_rows, expected = invalid_files(config)
    out["invalid_lines.csv"] = to_csv(COLS, invalid_rows)
    out["invalid_lines.expected.json"] = json.dumps(expected, indent=2) + "\n"
    return out


def write_all(config: dict, out_dir: Path = HERE) -> list[Path]:
    written = []
    for rel, content in build_all(config).items():
        path = out_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        written.append(path)
    return written


def main() -> int:
    with open(ROOT / "config" / "thresholds.json", encoding="utf-8") as f:
        config = json.load(f)
    for path in write_all(config):
        sys.stdout.write(f"wrote {path.relative_to(ROOT).as_posix()}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
