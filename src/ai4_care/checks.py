"""Deterministic cross-document checks and the draft daily schedule. No model is used here.

The checks only compare what the documents say with each other. They never say
what anyone should take, change or stop.
"""
from __future__ import annotations

import re
from typing import Any

# Brand names that appear on the synthetic labels, mapped to the generic name.
# Used only to notice that two documents name the same medicine differently.
BRAND_TO_GENERIC = {
    "prinivil": "lisinopril",
    "zestril": "lisinopril",
    "qbrelis": "lisinopril",
    "lipitor": "atorvastatin",
    "glucophage": "metformin",
    "lasix": "furosemide",
    "amoxil": "amoxicillin",
    "toprol": "metoprolol",
    "toprol xl": "metoprolol",
    "lopressor": "metoprolol",
    "norvasc": "amlodipine",
    "zocor": "simvastatin",
    "coumadin": "warfarin",
    "jantoven": "warfarin",
    "synthroid": "levothyroxine",
}

FORM_WORDS = {
    "tablet", "tablets", "tab", "tabs", "capsule", "capsules", "cap", "caps", "er", "xr",
    "extended", "release", "extended-release", "oral", "hcl", "succinate", "tartrate",
    "mg", "mcg", "ml", "g", "iu", "unit", "units",
}

UNCLEAR_PATTERNS = [
    (re.compile(r"\bas directed\b", re.I), "'as directed'"),
    (re.compile(r"\bas needed\b|\bprn\b", re.I), "'as needed' / PRN"),
    (re.compile(r"\bper instructions\b|\bsee instructions\b|\bas instructed\b", re.I), "'as instructed'"),
    (re.compile(r"\buse as directed\b", re.I), "'use as directed'"),
]

FREQ_WORDS = {
    "once daily": 1, "once a day": 1, "one time daily": 1, "daily": 1, "every day": 1, "every morning": 1,
    "at bedtime": 1, "nightly": 1, "every night": 1,
    "twice daily": 2, "twice a day": 2, "two times daily": 2, "two times a day": 2,
    "three times daily": 3, "three times a day": 3,
    "four times daily": 4, "four times a day": 4,
    "every 12 hours": 2, "every 8 hours": 3, "every 6 hours": 4,
}

KIND_LABEL = {
    "discharge_summary": "Discharge summary",
    "medicine_label": "Bottle label",
    "home_care_plan": "Home care plan",
    "other": "Document",
}


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def ingredient_key(line: dict[str, Any]) -> str:
    """Canonical ingredient name for matching lines across documents."""
    name = _clean(line.get("name_as_written", "")).lower()
    generic = _clean(line.get("generic_name_as_written", "")).lower()
    name = re.sub(r"\(.*?\)", " ", name)
    words = [w for w in re.split(r"[^a-z\-]+", name)
             if w and w not in FORM_WORDS and not w.isdigit() and not re.fullmatch(r"\d+(mg|mcg|ml|g)", w)]
    base = " ".join(words).strip()
    if base in BRAND_TO_GENERIC:
        return BRAND_TO_GENERIC[base]
    if words and words[0] in BRAND_TO_GENERIC:
        return BRAND_TO_GENERIC[words[0]]
    gwords = [w for w in re.split(r"[^a-z\-]+", re.sub(r"\(.*?\)", " ", generic)) if w and w not in FORM_WORDS]
    if gwords:
        g = " ".join(gwords)
        if g in BRAND_TO_GENERIC:
            return BRAND_TO_GENERIC[g]
        # Only trust the stated generic when it is a different word from the name
        # (a label that says "Generic for: <brand>" names a brand, not a generic).
        if g != base and g not in BRAND_TO_GENERIC and base not in BRAND_TO_GENERIC.values():
            return g
        if base in BRAND_TO_GENERIC.values():
            return base
    return base or name


def base_written_name(line: dict[str, Any]) -> str:
    """The written name without strength, dosage form or parenthetical generic, lowercased."""
    name = _clean(line.get("name_as_written", "")).lower()
    name = re.sub(r"\(.*?\)", " ", name)
    words = [w for w in re.split(r"[^a-z\-]+", name)
             if w and w not in FORM_WORDS and not w.isdigit() and not re.fullmatch(r"\d+(mg|mcg|ml|g)", w)]
    return " ".join(words) or name


def display_name(key: str) -> str:
    return key[:1].upper() + key[1:] if key else "Unnamed medicine"


def strength_mg(text: str) -> str:
    m = re.search(r"(\d+(?:\.\d+)?)\s*(mg|mcg|g|units?|iu|ml)\b", text or "", re.I)
    if not m:
        return ""
    value = m.group(1)
    if "." in value:
        value = value.rstrip("0").rstrip(".")
    return f"{value} {m.group(2).lower()}"


def frequency_count(line: dict[str, Any]) -> int | None:
    text = " ".join([line.get("frequency_as_written", ""), line.get("directions_as_written", "")]).lower()
    for phrase in sorted(FREQ_WORDS, key=len, reverse=True):
        if phrase in text:
            # "once daily at bedtime" contains both "once daily" and "at bedtime"; longest first handles it.
            if phrase == "daily" and re.search(r"twice daily|three times daily|four times daily", text):
                continue
            return FREQ_WORDS[phrase]
    return None


def dose_count(line: dict[str, Any]) -> str:
    m = re.search(r"(\d+(?:\.\d+)?|one|two|half)\s*(tablet|capsule|pill|ml|puff)s?", line.get("dose_as_written", "") or line.get("directions_as_written", ""), re.I)
    if not m:
        return ""
    words = {"one": "1", "two": "2", "half": "0.5"}
    n = words.get(m.group(1).lower(), m.group(1))
    return f"{n} {m.group(2).lower()}"


def time_bucket(line: dict[str, Any]) -> str:
    text = " ".join([line.get("timing_as_written", ""), line.get("directions_as_written", "")]).lower()
    if re.search(r"bedtime|night", text):
        return "bedtime"
    if re.search(r"morning|breakfast|\b([6-9]|10|11)(:\d\d)?\s*am\b", text):
        return "morning"
    if re.search(r"afternoon|lunch|\b(12|[1-4])(:\d\d)?\s*pm\b", text):
        return "afternoon"
    if re.search(r"evening|dinner|supper|\b([5-9]|10|11)(:\d\d)?\s*pm\b", text):
        return "evening"
    return ""


def _ref(doc: dict[str, Any], line: dict[str, Any], index: int) -> dict[str, Any]:
    return {
        "doc_id": doc["doc_id"],
        "filename": doc["filename"],
        "kind": doc["kind"],
        "kind_label": KIND_LABEL.get(doc["kind"], "Document"),
        "page": line.get("page", 1),
        "line_index": index,
        "name_as_written": line.get("name_as_written", ""),
        "quote": line.get("source_quote") or line.get("directions_as_written", ""),
        "strength_as_written": line.get("strength_as_written", ""),
        "directions_as_written": line.get("directions_as_written", ""),
    }


def flatten(documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for doc in documents:
        for i, line in enumerate(doc["reading"]["medications"]):
            rows.append({"doc": doc, "line": line, "index": i, "key": ingredient_key(line)})
    return rows


def run_checks(documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = flatten(documents)
    flags: list[dict[str, Any]] = []

    def add(code: str, title: str, key: str, refs: list[dict[str, Any]], detail: str) -> None:
        flags.append({
            "flag_id": f"F{len(flags) + 1}",
            "code": code,
            "title": title,
            "medicine": display_name(key),
            "medicine_key": key,
            "detail": detail,
            "sources": refs,
        })

    by_key: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_key.setdefault(r["key"], []).append(r)

    for key, group in by_key.items():
        # 1. Same medicine named differently (brand vs generic) with different directions.
        names = {}
        for r in group:
            names.setdefault(base_written_name(r["line"]), []).append(r)
        if len(names) > 1:
            dirs = {(_clean(r["line"].get("directions_as_written", "")).lower()) for r in group}
            freqs = {frequency_count(r["line"]) for r in group} - {None}
            refs = [_ref(r["doc"], r["line"], r["index"]) for r in group]
            seen_names: dict[str, str] = {}
            for r in group:
                w = _clean(r["line"].get("name_as_written", ""))
                seen_names.setdefault(w.lower(), w[:1].upper() + w[1:].lower() if (w.isupper() or w.islower()) else w)
            written = sorted(seen_names.values(), key=str.lower)
            if len(dirs) > 1 and (len(freqs) > 1 or len(freqs) == 0):
                add("DUPLICATE_NAME_DIFFERENT_DIRECTIONS",
                    f"{display_name(key)} appears under more than one name, with different directions",
                    key, refs,
                    "The documents name this medicine as " + " and ".join(f"\u201c{w}\u201d" for w in written)
                    + ", and the directions are not the same.")
            else:
                add("DUPLICATE_NAME",
                    f"{display_name(key)} appears under more than one name",
                    key, refs,
                    "The documents name this medicine as " + " and ".join(f"\u201c{w}\u201d" for w in written) + ".")

        # 2. Strength differs between documents.
        strengths: dict[str, list[dict[str, Any]]] = {}
        for r in group:
            s = strength_mg(r["line"].get("strength_as_written", "")) or strength_mg(r["line"].get("source_quote", ""))
            if s:
                strengths.setdefault(s, []).append(r)
        if len(strengths) > 1:
            refs = []
            for s, rs in strengths.items():
                for r in rs:
                    refs.append(_ref(r["doc"], r["line"], r["index"]))
            parts = [f"{rs[0]['doc']['kind_label'] if 'kind_label' in rs[0]['doc'] else KIND_LABEL.get(rs[0]['doc']['kind'])} says {s}"
                     for s, rs in strengths.items()]
            add("STRENGTH_MISMATCH", f"{display_name(key)}: the documents list different strengths",
                key, refs, "; ".join(parts) + ".")

        # 3. Frequency differs between documents (only when names are the same; otherwise covered by 1).
        if len(names) == 1:
            freqs: dict[int, list[dict[str, Any]]] = {}
            for r in group:
                f = frequency_count(r["line"])
                if f:
                    freqs.setdefault(f, []).append(r)
            if len(freqs) > 1:
                refs = [_ref(r["doc"], r["line"], r["index"]) for rs in freqs.values() for r in rs]
                add("FREQUENCY_MISMATCH", f"{display_name(key)}: the documents list different frequencies",
                    key, refs, "The number of times per day is not the same across the documents.")

        # 4. Dose amount differs.
        doses: dict[str, list[dict[str, Any]]] = {}
        for r in group:
            dcount = dose_count(r["line"])
            if dcount:
                doses.setdefault(dcount, []).append(r)
        if len(doses) > 1:
            refs = [_ref(r["doc"], r["line"], r["index"]) for rs in doses.values() for r in rs]
            add("DOSE_MISMATCH", f"{display_name(key)}: the documents list different amounts per intake",
                key, refs, "The amount per intake is not the same across the documents.")

        # 5. Timing clash: different named times of day for the same medicine.
        buckets: dict[str, list[dict[str, Any]]] = {}
        for r in group:
            b = time_bucket(r["line"])
            if b:
                buckets.setdefault(b, []).append(r)
        if len(buckets) > 1 and (frequency_count(group[0]["line"]) or 1) == 1:
            refs = [_ref(r["doc"], r["line"], r["index"]) for rs in buckets.values() for r in rs]
            add("TIMING_CLASH", f"{display_name(key)}: the documents give different times of day",
                key, refs, "Times named: " + ", ".join(sorted(buckets)) + ".")

    # 6. Unclear instructions.
    unclear: dict[str, list[dict[str, Any]]] = {}
    unclear_terms: dict[str, set[str]] = {}
    for r in rows:
        text = " ".join([r["line"].get("directions_as_written", ""), r["line"].get("frequency_as_written", "")])
        for pat, label in UNCLEAR_PATTERNS:
            if pat.search(text):
                unclear.setdefault(r["key"], []).append(r)
                unclear_terms.setdefault(r["key"], set()).add(label)
                break
    for key, rs in unclear.items():
        refs = [_ref(r["doc"], r["line"], r["index"]) for r in rs]
        terms = ", ".join(sorted(unclear_terms[key]))
        add("UNCLEAR_INSTRUCTION", f"{display_name(key)}: the instruction is unclear ({terms})",
            key, refs, f"The directions use {terms} and do not state an amount, a frequency, or a limit.")

    # 7. Low-confidence reads.
    for r in rows:
        if r["line"].get("confidence") in ("low", "medium"):
            add("LOW_CONFIDENCE_READ", f"{display_name(r['key'])}: Gemini marked this line as not clearly read",
                r["key"], [_ref(r["doc"], r["line"], r["index"])],
                f"Read confidence: {r['line'].get('confidence')}.")

    # 8. Label medicines not on the discharge summary, and discharge medicines with no label.
    kinds = {d["kind"] for d in documents}
    if "discharge_summary" in kinds and "medicine_label" in kinds:
        discharge_keys = {r["key"] for r in rows if r["doc"]["kind"] == "discharge_summary"}
        label_keys = {r["key"] for r in rows if r["doc"]["kind"] == "medicine_label"}
        for key in sorted(label_keys - discharge_keys):
            rs = [r for r in rows if r["key"] == key and r["doc"]["kind"] == "medicine_label"]
            add("LABEL_NOT_ON_DISCHARGE", f"{display_name(key)} is on a bottle label but not on the discharge summary",
                key, [_ref(r["doc"], r["line"], r["index"]) for r in rs],
                "The discharge summary does not mention this medicine.")
        for key in sorted(discharge_keys - label_keys):
            rs = [r for r in rows if r["key"] == key and r["doc"]["kind"] == "discharge_summary"]
            add("DISCHARGE_MED_NO_LABEL", f"{display_name(key)} is on the discharge summary but no bottle label was read",
                key, [_ref(r["doc"], r["line"], r["index"]) for r in rs],
                "No bottle label in this packet names this medicine.")

    # Stable order and ids.
    order = ["STRENGTH_MISMATCH", "DUPLICATE_NAME_DIFFERENT_DIRECTIONS", "FREQUENCY_MISMATCH", "DOSE_MISMATCH",
             "TIMING_CLASH", "UNCLEAR_INSTRUCTION", "DUPLICATE_NAME", "LABEL_NOT_ON_DISCHARGE",
             "DISCHARGE_MED_NO_LABEL", "LOW_CONFIDENCE_READ"]
    flags.sort(key=lambda f: (order.index(f["code"]), f["medicine_key"]))
    for i, f in enumerate(flags):
        f["flag_id"] = f"F{i + 1}"
    return flags


SLOTS = [
    ("morning", "Morning", "8:00 AM"),
    ("afternoon", "Afternoon", "2:00 PM"),
    ("evening", "Evening", "6:00 PM"),
    ("bedtime", "Bedtime", "10:00 PM"),
]


def build_schedule(documents: list[dict[str, Any]], flags: list[dict[str, Any]]) -> dict[str, Any]:
    """Draft daily schedule. Medicines with any open flag are held for review, not placed."""
    rows = flatten(documents)
    held = {f["medicine_key"] for f in flags}
    by_key: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_key.setdefault(r["key"], []).append(r)
    slots = {sid: {"slot": sid, "label": label, "time": time, "items": []} for sid, label, time in SLOTS}
    unplaced: list[dict[str, Any]] = []
    held_items: list[dict[str, Any]] = []
    for key, group in by_key.items():
        # Prefer the discharge summary line, then the label, then the care plan.
        pref = sorted(group, key=lambda r: {"discharge_summary": 0, "medicine_label": 1, "home_care_plan": 2}.get(r["doc"]["kind"], 3))
        line = pref[0]["line"]
        item = {
            "medicine": display_name(key),
            "medicine_key": key,
            "strength_as_written": next((strength_mg(r["line"].get("strength_as_written", "")) for r in pref
                                         if strength_mg(r["line"].get("strength_as_written", ""))), ""),
            "dose_as_written": next((r["line"].get("dose_as_written", "") for r in pref if r["line"].get("dose_as_written")), ""),
            "directions_as_written": line.get("directions_as_written", ""),
            "sources": [_ref(r["doc"], r["line"], r["index"]) for r in group],
        }
        if key in held:
            item["held_by"] = [f["flag_id"] for f in flags if f["medicine_key"] == key]
            held_items.append(item)
            continue
        freq = max([frequency_count(r["line"]) or 0 for r in group] or [0])
        bucket = next((time_bucket(r["line"]) for r in pref if time_bucket(r["line"])), "")
        if freq == 1:
            slots[bucket or "morning"]["items"].append(item)
        elif freq == 2:
            slots["morning"]["items"].append(item)
            slots["evening"]["items"].append(item)
        elif freq == 3:
            slots["morning"]["items"].append(item)
            slots["afternoon"]["items"].append(item)
            slots["evening"]["items"].append(item)
        else:
            unplaced.append(item)
    return {
        "slots": [slots[s[0]] for s in SLOTS],
        "held_for_review": held_items,
        "unplaced": unplaced,
        "note": "Draft built only from what the documents say. Items with a flag are held until the caregiver reviews them.",
    }
