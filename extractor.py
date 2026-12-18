
#!/usr/bin/env python3
"""CareBridge HC-02 discharge-summary extractor.

This module extracts only information explicitly present in a discharge summary.
It is designed to be imported by app.py:
    from extractor import extract_care_plan, generate_plain_text

The CLI can generate structured dev/test predictions for evaluation.
Telugu translation is deliberately left empty until a real translation
service populates it.
"""
from __future__ import annotations
import time
import argparse
import json
import re
import os
from google import genai
from datetime import date, datetime
from pathlib import Path
from typing import Iterable

HERE = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------------------
# Heading recognition
# ---------------------------------------------------------------------------

HEADING_GROUPS = {
    "medicines": {
        "discharge medications", "rx on discharge", "medications at discharge",
        "medications on discharge", "treatment advised on discharge",
        "adv on discharge", "discharge medicines", "rx",
        "medication on discharge", "medicines on discharge",
    },
    "stop": {
        "medicines to be stopped", "medicine to be stopped",
        "medications to stop", "medicines to stop", "please stop",
        "stop medicines", "stop medication", "stop medications",
        "discontinue", "discontinued medicines",
    },
    "warnings": {
        "return to emergency", "review sos if", "danger signs",
        "warning signs", "come back to the hospital",
        "come back to the hospital immediately if",
        "report immediately", "report immediately to casualty",
        "report immediately to casualty in case of",
        "return to emergency immediately if",
        "when to seek medical help",
        "seek urgent medical attention if",
    },
    "follow_ups": {
        "follow-up", "follow up", "followup", "f/u", "review",
        "next review", "follow-up instructions",
        "follow up instructions", "review instructions",
    },
    "diet": {
        "diet", "dietary advice", "food and diet",
        "diet and nutrition", "nutrition", "food and fluids",
    },
    "activity": {
        "activity", "physical activity", "activities",
        "exercise", "activity and rest",
    },
    "wound_care_activity": {
        "wound care and activity",
    },
    "wound_care": {
        "wound care", "wound", "care of the wound",
        "dressing instructions",
    },
    "other_advice": {
        "other", "others", "advice", "general advice",
        "advice on discharge", "other instructions",
        "general instructions", "instructions on discharge",
    },
}


BOUNDARY_HEADINGS = {
    "diagnosis", "final diagnosis", "provisional diagnosis", "chief complaints",
    "history", "history of present illness", "hospital course", "course in hospital",
    "investigations", "investigation", "procedures", "procedure", "operation notes",
    "clinical findings", "examination", "condition at discharge", "discharge condition",
    "discharge summary", "disposition", "consultations", "allergies", "past history",
    "personal history", "examination findings", "lab results", "discharge advice",
}


def _clean_heading_label(value: str) -> str:
    value = value.strip().casefold()
    value = re.sub(r"\s+", " ", value)
    return value.strip(" :.-\t")


def detect_heading(line: str):
    """Return (section_name_or_None, inline_content) for a recognized heading."""
    s = line.strip()
    if not s:
        return None

    s = re.sub(r"^\d+(?:\.\d+)*[.)]?\s*", "", s)

    m = re.match(r"^(.{1,100}?)(?:\s*:\s*|\s+-\s+|\s*-\s*$)(.*)$", s)
    if m:
        label = _clean_heading_label(m.group(1))
        inline = m.group(2).strip()
    else:
        label = _clean_heading_label(s)
        inline = ""

    for category, labels in HEADING_GROUPS.items():
        if label in labels:
            return category, inline

    if label in BOUNDARY_HEADINGS:
        return "__boundary__", inline

    return None


def _section_blocks(lines: Iterable[str]):
    """Yield (section, content_lines) for every recognized section."""
    current = None
    content = []

    for raw in lines:
        line = raw.rstrip("\r\n")
        heading = detect_heading(line)

        if heading:
            if current is not None:
                yield current, content

            current, content = heading[0], []

            if heading[1]:
                content.append(heading[1])

            continue

        if current is not None and line.strip():
            content.append(line.strip())

    if current is not None:
        yield current, content


def extract_section(lines, headings):
    """Compatibility helper: return content from matching headings."""
    wanted = {_clean_heading_label(h) for h in headings}
    categories = set()

    for cat, labels in HEADING_GROUPS.items():
        if labels & wanted:
            categories.add(cat)

    categories |= wanted & set(HEADING_GROUPS)

    out = []

    for cat, content in _section_blocks(lines):
        if cat in categories:
            out.extend(content)

    return out


def _section_content(lines, category: str):
    out = []

    for cat, content in _section_blocks(lines):
        if cat == category:
            out.extend(content)

    return out


# ---------------------------------------------------------------------------
# Dates and durations
# ---------------------------------------------------------------------------
DATE_RE = re.compile(
    r"(?<!\d)(?:\d{1,2}[/.]\d{1,2}[/.]\d{4}|\d{1,2}-\d{1,2}-\d{4}|"
    r"\d{1,2}-[A-Za-z]{3}-\d{2,4}|"
    r"\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9}\s+\d{4})(?!\d)",
    re.I,
)

MONTHS = {
    m.lower(): i
    for i, m in enumerate(
        [
            "January", "February", "March", "April", "May", "June",
            "July", "August", "September", "October", "November", "December",
        ],
        1,
    )
}
MONTHS.update({k[:3]: v for k, v in list(MONTHS.items())})


def parse_date(date_str: str):
    """Parse a day-first date and return ISO YYYY-MM-DD."""
    value = date_str.strip()

    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            pass

    m = re.fullmatch(r"(\d{1,2})-([A-Za-z]{3})-(\d{2}|\d{4})", value)

    if m:
        month = MONTHS.get(m.group(2).lower())

        if month is None:
            return None

        year = int(m.group(3))
        year = 2000 + year if year < 100 else year

        try:
            return date(year, month, int(m.group(1))).isoformat()
        except ValueError:
            return None

    m = re.fullmatch(
        r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\s+(\d{4})",
        value,
        re.I,
    )

    if m:
        month = MONTHS.get(m.group(2).lower())

        if month is None:
            return None

        try:
            return date(
                int(m.group(3)), month, int(m.group(1))
            ).isoformat()
        except ValueError:
            return None

    return None


_DURATION_PATTERNS = [
    re.compile(r"\b(?:for\s+)?(?:x\s*)?(\d{1,4})\s*/\s*(7|52|12)\b", re.I),
    re.compile(
        r"\b(?:for\s+)?(?:x\s*)?(\d{1,4}(?:\.\d+)?)\s*"
        r"(days?|d\b|weeks?|wks?|w\b|months?|mos?|mo\b|years?|yrs?|yr\b)\b",
        re.I,
    ),
]


def parse_duration(dur_str: str):
    """Return (duration_type, duration_days, duration_as_written)."""
    s = (dur_str or "").strip()

    if not s:
        return None, None, ""

    m = _DURATION_PATTERNS[0].search(s)

    if m:
        n, denominator = int(m.group(1)), m.group(2)
        days = n * {"7": 1, "52": 7, "12": 30}[denominator]
        return "days", days, m.group(0).strip()

    m = _DURATION_PATTERNS[1].search(s)

    if m:
        n, unit = float(m.group(1)), m.group(2).lower()

        multiplier = (
            1 if unit.startswith("d")
            else 7 if unit.startswith("w")
            else 30 if unit.startswith("mo")
            else 365
        )

        days = int(round(n * multiplier))
        return "days", days, m.group(0).strip()

    if re.search(
        r"\b(life[- ]?long|for life|lifetime|rest of "
        r"(?:your|his|her|the) life|long[- ]term|permanent|always)\b",
        s,
        re.I,
    ):
        return "lifelong", None, s

    if re.search(
        r"\b(till|until|untill|upto|up to)\b.{0,35}"
        r"\b(review|visit|follow[- ]?up|check|appointment|next|doctor)\b"
        r"|\bnext review\b",
        s,
        re.I,
    ):
        return "till_review", None, s

    return None, None, ""


# ---------------------------------------------------------------------------
# Frequency, dose, route and timing parsing
# ---------------------------------------------------------------------------
_FREQ_RE = re.compile(
    r"\b(?:SOS|PRN|OD|QD|BD|BID|TDS|TID|QID|QDS|HS)\b|"
    r"\b(?:\d{1,2}|½|1/2)\s*-\s*(?:\d{1,2}|½|1/2)\s*-\s*"
    r"(?:\d{1,2}|½|1/2)(?:\s*-\s*(?:\d{1,2}|½|1/2))?\b"
    r"(?!\s*(?:units?|iu|u)\b)|"
    r"\b(?:once|twice|thrice|one|two|three|four)\s+"
    r"(?:daily|a day|per day|times daily|times a day)\b|"
    r"\b(?:once|twice|three times|four times)\s+(?:every day|daily)\b|"
    r"\b(?:daily|weekly|every day|every week|every \d+ hours?)\b",
    re.I,
)


def parse_frequency(freq_str: str):
    """Return (frequency class, source text)."""
    s = (freq_str or "").strip()

    if not s:
        return None, ""

    m = re.search(
        r"\b(sos|prn|as needed|when needed|if needed|when required|"
        r"as required|only if|only when|if required)\b",
        s,
        re.I,
    )

    if m:
        return "SOS", m.group(0)

    m = re.search(r"\b(weekly|every week|once a week)\b", s, re.I)

    if m:
        return "WEEKLY", m.group(0)

    for value, pattern in [
        (1, r"\b(OD|QD|HS)\b"),
        (2, r"\b(BD|BID)\b"),
        (3, r"\b(TDS|TID)\b"),
        (4, r"\b(QID|QDS)\b"),
    ]:
        m = re.search(pattern, s, re.I)

        if m:
            return value, m.group(0)

    m = re.search(
        r"\b(\d{1,2}|½|1/2)\s*-\s*(\d{1,2}|½|1/2)\s*-\s*"
        r"(\d{1,2}|½|1/2)(?:\s*-\s*(\d{1,2}|½|1/2))?\b",
        s,
    )

    if m:
        count = sum(x not in (None, "0") for x in m.groups())
        return (count if 1 <= count <= 4 else None), m.group(0)

    text_patterns = [
        (4, r"\b(four times daily|four times|4 times)\b"),
        (3, r"\b(three times daily|three times|thrice|3 times)\b"),
        (2, r"\b(twice daily|twice|two times|2 times)\b"),
        (1, r"\b(once daily|once a day|once per day|once|one time|1 time)\b"),
    ]

    for value, pattern in text_patterns:
        m = re.search(pattern, s, re.I)

        if m:
            return value, m.group(0)

    m = re.search(r"\b(daily|every day|per day|a day|nightly)\b", s, re.I)

    if m:
        return 1, m.group(0)

    return None, ""


_PREFIX_RE = re.compile(
    r"^(?:tab(?:let)?s?\.?|t\.|cap(?:sule)?s?\.?|c\.|"
    r"inj(?:ection)?\.?|syp\.?|syrup|inh(?:aler)?\.?|mdi|rotacap|"
    r"e/d|eye drops?|oint(?:ment)?\.?|sachet|sl\.?|drop\.?|"
    r"cream\.?|spray\.?)\s+",
    re.I,
)

_ROUTE_RE = re.compile(
    r"\b(BY\s+MOUTH|ORAL|PO|SC|S/C|SUBCUTANEOUS|IV|I/V|INTRAVENOUS|"
    r"IM|I/M|INTRAMUSCULAR|SL|SUBLINGUAL|TOPICAL|"
    r"INHALATION|EYE|RECTAL)\b",
    re.I,
)

_DOSE_RE = re.compile(
    r"(?<![A-Za-z0-9])("
    r"(?:\d[\d,]*(?:/\d[\d,]*)?(?:\.\d+)?)(?:\s*-\s*\d+(?:\.\d+)?){1,3}"
    r"\s*(?:units?|iu|u\b)|"
    r"\d[\d,]*(?:/\d[\d,]*)?(?:\.\d+)?\s*"
    r"(?:mg|mcg|µg|ug|gm|g|ml|mL|iu|i\.u\.|units?|u\b|"
    r"puffs?|drops?|tabs?|tablets?|caps?|capsules?|sachets?)"
    r")(?![A-Za-z])",
    re.I,
)

_COUNT_DOSE_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d+(?:\.\d+)?\s*"
    r"(?:tabs?|tablets?|caps?|capsules?|puffs?|drops?|sachets?))\b",
    re.I,
)

_BARE_DOSE_RE = re.compile(
    r"(?<![A-Za-z0-9])\d+(?:\.\d+)?(?=\s+"
    r"(?:OD|QD|BD|BID|TDS|TID|QID|QDS|HS|SOS|PRN|daily|"
    r"twice|once|after|before|with|PC|AC|x\s*\d))",
    re.I,
)

_TIMING_RE = re.compile(
    r"\b(?:after|before|with)\s+"
    r"(?:food|meals?|breakfast|lunch|dinner|evening meal)\b|"
    r"\b(at bedtime|at night|in the morning|in the evening)\b|"
    r"\bPC\b|\bAC\b",
    re.I,
)

_DURATION_INLINE_RE = re.compile(
    r"\b(?:x\s*)?\d{1,4}\s*/\s*(?:7|52|12)\b|"
    r"\b(?:for\s+)?\d{1,4}(?:\.\d+)?\s*"
    r"(?:days?|d\b|weeks?|wks?|w\b|months?|mos?|mo\b|years?|yrs?|yr\b)\b|"
    r"\b(?:till|until|upto|up to)\s+(?:the\s+)?(?:next\s+)?"
    r"(?:review|visit|follow[- ]?up|appointment)\b|"
    r"\b(?:lifelong|life-long|life long)\b",
    re.I,
)

_INSTRUCTION_RE = re.compile(
    r"\b(?:after food|before food|with food|after meals?|before meals?|"
    r"with meals?|PC|AC|with breakfast|after dinner|before breakfast)\b",
    re.I,
)


def _normal_route(raw: str) -> str:
    key = re.sub(r"[./\s]", "", raw.upper())

    return {
        "PO": "oral",

        "ORAL": "oral",
        "BYMOUTH": "oral",
        "SC": "subcutaneous",
        "SUBCUTANEOUS": "subcutaneous",
        "IV": "intravenous",
        "INTRAVENOUS": "intravenous",
        "IM": "intramuscular",
        "INTRAMUSCULAR": "intramuscular",
        "SL": "sublingual",
        "SUBLINGUAL": "sublingual",
        "TOPICAL": "topical",
        "INHALATION": "inhalation",
        "EYE": "eye",
        "RECTAL": "rectal",
    }.get(key, raw.lower())


def _strip_leading_marker(line: str) -> str:
    line = re.sub(r"^\s*(?:[-*•▪◦]\s*)", "", line.strip())
    line = re.sub(r"^\s*\d+\s*[.)]\s*", "", line)
    return line.strip()


def _table_medicine(line: str):
    """Parse pipe tables without assuming a leading row-number column."""
    if not line.lstrip().startswith("|"):
        return None

    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    compact = [re.sub(r"\s+", " ", c).casefold() for c in cells]

    if (
        any(("medicine" in c or "drug" in c) for c in compact)
        and any("dose" in c for c in compact)
    ):
        return None

    if all(re.fullmatch(r"[:\- ]+", c or "-") for c in cells):
        return None

    if len(cells) < 4:
        return None

    has_number = bool(re.fullmatch(r"\d+", cells[0]))
    offset = 1 if has_number else 0
    data = cells[offset:]

    if len(data) < 3:
        return None

    name = data[0]
    dose = data[1] if len(data) > 1 else ""
    route = ""
    freq = ""
    duration = ""
    instructions = ""

    if len(data) >= 6:
        route, freq, duration, instructions = data[2:6]
    elif len(data) == 5:
        route, freq, duration = data[2:5]
    elif len(data) == 4:
        freq, duration = data[2:4]
    elif len(data) == 3:
        freq = data[2]

    if not name or re.fullmatch(r"\d+", name):
        return None

    name = re.sub(
        r"^(?:Tab|T|Cap|C|Inj|Syp|Syrup|Inh|Drop|Sachet)\.?\s+",
        "",
        name,
        flags=re.I,
    ).strip()

    # Support numeric and written half-tablet instructions in table dose cells.
    half_dose = re.search(
        r"^(?:½|1/2|half|one[- ]half)\s*(?:of\s+)?"
        r"(?:a\s+)?(?:tab(?:let)?s?)$",
        dose,
        re.I,
    )

    strength_in_name = re.search(
        r"(\d+(?:\.\d+)?\s*(?:mg|mcg|µg|ug|g|iu))",
        name,
        re.I,
    )

    if half_dose and strength_in_name:
        dose = f"half tablet of {strength_in_name.group(1)}"
        name = (
            name[:strength_in_name.start()]
            + name[strength_in_name.end():]
        ).strip(" ()-")

    route_value = (
        _normal_route(route)
        if route and re.search(
            r"\b(?:PO|ORAL|SC|S/C|SUBCUTANEOUS|IV|I/V|INTRAVENOUS|"
            r"IM|I/M|INTRAMUSCULAR|SL|SUBLINGUAL|TOPICAL|"
            r"INHALATION|EYE|RECTAL)\b",
            route,
            re.I,
        )
        else ""
    )

    return {
        "name": name,
        "dose": dose.strip(),
        "frequency": freq.strip(),
        "duration": _duration_value(duration or ""),
        "timing": instructions.strip(),
        "route": route_value,
        "how_to_take_plain": " | ".join(cells),
    }


def _duration_value(text: str) -> str:
    kind, days, raw = parse_duration(text)

    if kind == "days":
        return raw

    if kind in ("till_review", "lifelong"):
        return raw

    return ""


def _duration_for_line(text: str) -> str:
    """Return a duration, summing explicit sequential taper durations."""
    matches = list(_DURATION_INLINE_RE.finditer(text))

    if not matches:
        return ""

    if len(matches) == 1:
        return _duration_value(matches[0].group(0))

    if not re.search(r"\bthen\b", text, re.I):
        return _duration_value(matches[0].group(0))

    total_days = 0

    for match in matches:
        kind, days, raw = parse_duration(match.group(0))

        if kind != "days" or days is None:
            return _duration_value(matches[0].group(0))

        total_days += days

    return f"{total_days} days"


def parse_medicine_line(line: str):
    """Parse one medicine line while distinguishing dose from advice."""
    original = line.strip()

    if not original:
        return None

    table = _table_medicine(original)

    if table:
        return table

    body = _strip_leading_marker(original)

    if not body or re.fullmatch(r"[|+\-:=\s]+", body):
        return None

    if re.match(r"^(?:STOP|DISCONTINUE|DISCONTINUED)\b", body, re.I):
        return None

    prefix_match = _PREFIX_RE.match(body)
    form_prefix = prefix_match.group(0).strip().casefold() if prefix_match else ""
    has_form_prefix = bool(prefix_match)

    if prefix_match:
        body = body[prefix_match.end():].strip()

    strength_matches = list(_DOSE_RE.finditer(body))
    count_matches = list(_COUNT_DOSE_RE.finditer(body))

    freq_class, freq_text = parse_frequency(body)
    freq_match = _FREQ_RE.search(body)
    duration_match = _DURATION_INLINE_RE.search(body)
    route_match = _ROUTE_RE.search(body)
    timing_match = _TIMING_RE.search(body)

    prescription_end = min(
        [m.start() for m in (freq_match, duration_match) if m]
        or [len(body)]
    )

    eligible_counts = [
        m for m in count_matches if m.start() < prescription_end
    ]

    eligible_strengths = [
        m for m in strength_matches if m.start() < prescription_end
    ]

    dose_match = eligible_strengths[0] if eligible_strengths else None
    name_strength_match = eligible_strengths[0] if eligible_strengths else None

    # Handle ratio strengths followed by a separately prescribed amount.
    if (
        len(eligible_strengths) >= 2
        and "/" in eligible_strengths[0].group(1)
    ):
        dose_match = eligible_strengths[1]

    is_inhaler = bool(
        re.search(
            r"\b(?:inh|inhaler|mdi|rotacap)\b",
            form_prefix + " " + original,
            re.I,
        )
    )

    is_combination = bool(
        re.search(r"\([^)]*(?:\+|and)[^)]*\)", body, re.I)
    )

    if eligible_counts and (is_inhaler or is_combination):
        dose_match = eligible_counts[0]

    # FIX: Recognize ½ tablet, 1/2 tablet, half tablet and one-half tablet.
    half_match = re.search(
        r"(?<!\w)(?:½|1/2|half|one[- ]half)\s*"
        r"(?:of\s+)?(?:a\s+)?(?:tab(?:let)?s?)\b",
        body,
        re.I,
    )

    if (
        half_match
        and dose_match
        and dose_match.start() < half_match.start()
    ):
        dose_value = f"half tablet of {dose_match.group(1).strip()}"
    elif dose_match:
        dose_value = dose_match.group(1).strip()
    else:
        bare = _BARE_DOSE_RE.search(body)
        dose_match = bare
        dose_value = bare.group(0).strip() if bare else ""

    is_insulin = bool(re.search(r"\binsulin\b", body, re.I))

    if (
        is_insulin
        and len(eligible_strengths) >= 2
        and not re.search(r"\bthen\b", body, re.I)
    ):
        dose_parts = []

        for index, match in enumerate(eligible_strengths):
            next_start = (
                eligible_strengths[index + 1].start()
                if index + 1 < len(eligible_strengths)
                else len(body)
            )

            context = body[match.end():next_start]
            meal = re.search(
                r"\bbefore\s+(?:breakfast|dinner|lunch)\b",
                context,
                re.I,
            )

            part = match.group(1).strip()

            if meal:
                part += " " + meal.group(0)

            dose_parts.append(part)

        dose_value = "; ".join(dose_parts)

    taper_strengths = [
        m for m in strength_matches
        if m.start() < (
            body.lower().find("(after ")
            if "(after " in body.lower()
            else len(body)
        )
    ]

    if re.search(r"\bthen\b", body, re.I) and len(taper_strengths) >= 2:
        dose_value = "; then ".join(
            m.group(1).strip() for m in taper_strengths
        )

    if eligible_counts and is_combination:
        dose_value = eligible_counts[0].group(1).strip()

    if eligible_counts and is_inhaler:
        dose_value = eligible_counts[0].group(1).strip()

    name_boundary = None

    if is_inhaler and eligible_strengths:
        name_boundary = eligible_strengths[0].start()

        open_paren = body.rfind("(", 0, name_boundary)
        close_paren = body.find(")", name_boundary)

        if open_paren >= 0 and close_paren > name_boundary:
            inside = body[open_paren + 1:close_paren].strip()

            if re.fullmatch(
                r"[\d,./\s-]+(?:mg|mcg|µg|ug|iu|units?)",
                inside,
                re.I,
            ):
                name_boundary = open_paren
            else:
                name_boundary = close_paren + 1

    elif is_combination and eligible_counts:
        name_boundary = eligible_counts[0].start()

    elif name_strength_match:
        name_boundary = name_strength_match.start()

        open_paren = body.rfind("(", 0, name_boundary)

        if (
            open_paren >= 0
            and body.find(")", open_paren) > name_boundary
        ):
            name_boundary = open_paren

    else:
        candidates = [
            m.start()
            for m in (
                dose_match, freq_match, duration_match,
                route_match, timing_match,
            )
            if m
        ]

        name_boundary = min(candidates) if candidates else None

    if name_boundary is None:
        if not has_form_prefix:
            return None

        name = body
    else:
        name = body[:name_boundary].strip(" ,;:-")

    name = re.sub(r"\s+", " ", name).strip()

    if not name or len(name) < 2:
        return None

    frequency = freq_text.strip() if freq_text else ""

    if not frequency and freq_match:
        frequency = freq_match.group(0).strip()

    if frequency.casefold() in {
        "weekly", "once a week", "every week",
    }:
        frequency = "once weekly"

    if is_insulin and not frequency and len(eligible_strengths) >= 2:
        if (
            re.search(r"\bbefore\s+breakfast\b", body, re.I)
            and re.search(r"\bbefore\s+dinner\b", body, re.I)
        ):
            frequency = "BD"

    duration = _duration_for_line(body)
    route = _normal_route(route_match.group(0)) if route_match else ""

    if not route and is_inhaler:
        route = "inhalation"

    timing = timing_match.group(0).strip() if timing_match else ""

    if is_insulin:
        meal_timing = re.search(
            r"(?:(?:½|1/2)\s*hr|30\s*min)?\s*"
            r"before\s+breakfast\s*(?:&|and)\s*dinner",
            body,
            re.I,
        )

        if meal_timing:
            timing = meal_timing.group(0).strip()

    return {
        "name": name,
        "dose": dose_value,
        "frequency": frequency,
        "duration": duration,
        "timing": timing,
        "route": route,
        "how_to_take_plain": original,
    }


def _dedupe_key(value: str) -> str:
    return re.sub(r"\W+", " ", value.casefold()).strip()


def extract_medicines(lines):
    medicines = []
    seen = set()

    for line in _section_content(lines, "medicines"):
        cleaned = _strip_leading_marker(line)

        if re.match(
            r"^(?:STOP|DISCONTINUE|DISCONTINUED)\b",
            cleaned,
            re.I,
        ):
            continue

        parsed = parse_medicine_line(line)

        if not parsed:
            continue

        key = (
            _dedupe_key(parsed["name"]),
            _dedupe_key(parsed["dose"]),
            _dedupe_key(parsed["frequency"]),
        )

        if key not in seen:
            medicines.append(parsed)
            seen.add(key)

    return medicines


def _is_non_medicine_stop(raw: str) -> bool:
    """Reject lifestyle instructions that begin with 'Stop'."""
    return bool(
        re.match(
            r"^(?:smoking|tobacco|alcohol|drinking|driving|heavy\s+work|"
            r"exercise|physical\s+activity|salt|sugar|junk\s+food|"
            r"chewing\s+tobacco)\b",
            raw.strip(),
            re.I,
        )
    )


def _parse_stop_line(line: str):
    raw = _strip_leading_marker(line)

    raw = re.sub(
        r"^(?:please\s+)?(?:STOP|DISCONTINUE|DISCONTINUED)\s*[:\-]?\s*",
        "",
        raw,
        flags=re.I,
    )

    if not raw or _is_non_medicine_stop(raw):
        return ""

    parsed = parse_medicine_line(raw)

    if parsed:
        return parsed["name"]

    raw = re.sub(
        r"\s*(?:from today|immediately|now)\s*$",
        "",
        raw,
        flags=re.I,
    ).strip(" .,:;-|")

    return raw


def extract_stop_medicines(lines):
    stops = []
    seen = set()

    for line in lines:
        heading = detect_heading(line)

        if heading and heading[0] == "stop":
            continue

        if re.match(
            r"^\s*(?:[-*•]\s*)?"
            r"(?:STOP|DISCONTINUE|DISCONTINUED)\s+"
            r"(?!MEDICINES?\b|MEDICATIONS?\b)",
            line,
            re.I,
        ):
            value = _parse_stop_line(line)
            key = _dedupe_key(value)

            if value and key not in seen:
                stops.append(value)
                seen.add(key)

    for line in _section_content(lines, "stop"):
        value = _parse_stop_line(line)
        key = _dedupe_key(value)

        if value and key not in seen:
            stops.append(value)
            seen.add(key)

    return stops


# ---------------------------------------------------------------------------
# Lists, warnings and follow-ups
# ---------------------------------------------------------------------------

_ITEM_SPLIT_RE = re.compile(
    r"(?:^|\s)(?:[*•▪◦])\s*"
)



def _list_items_from_lines(lines):
    items = []

    for raw in lines:
        line = raw.strip()

        if not line:
            continue

        
        if re.search(r"(?:^|\s)[*•▪◦]\s+", line):

            pieces = _ITEM_SPLIT_RE.split(line)

            candidates = [
                p.strip(" \t;•-*|")
                for p in pieces
                if p.strip(" \t;•-*|")
            ]

            if candidates:
                items.extend(candidates)
                continue

        line = re.sub(
            r"^\s*(?:[-*•▪◦]|\d+[.)])\s*",
            "",
            line,
        ).strip()

        if line:
            items.append(line)

    result = []
    seen = set()

    for item in items:
        key = _dedupe_key(item)

        if len(item) > 1 and key not in seen:
            result.append(item)
            seen.add(key)

    return result
def extract_list_items(lines, headings):
    wanted = {_clean_heading_label(h) for h in headings}
    categories = set(wanted & set(HEADING_GROUPS))

    for cat, labels in HEADING_GROUPS.items():
        if labels & wanted:
            categories.add(cat)

    all_lines = []

    for cat, content in _section_blocks(lines):
        if cat in categories:
            all_lines.extend(content)

    return _list_items_from_lines(all_lines)

def extract_combined_wound_activity(lines, target):
    raw_lines = _section_content(lines, "wound_care_activity")

    # Join wrapped PDF lines into complete text.
    text = " ".join(line.strip() for line in raw_lines if line.strip())

    # Split into sentences.
    sentences = re.split(r"(?<=[.!?])\s+", text)

    results = []

    for sentence in sentences:
        sentence = sentence.strip(" •-*")
        if not sentence:
            continue

        is_wound = bool(re.search(
            r"\b(?:wound|incision|dressing|stitches|sutures?)\b|"
            r"\bkeep\b.*\b(?:clean|dry)\b",
            sentence,
            re.I
        ))

        is_activity = bool(re.search(
            r"\b(?:avoid|lifting|exercise|walk\w*|drive|driving|"
            r"strenuous|activity|activities|rest)\b",
            sentence,
            re.I
        ))

        if target == "activity" and is_activity:
            results.append(sentence)

        elif target == "wound_care" and is_wound and not is_activity:
            results.append(sentence)

    return list(dict.fromkeys(results))

def extract_warning_signs(lines):
    return _list_items_from_lines(
        _section_content(lines, "warnings")
    )
def extract_wrapped_section(lines, category):
    raw_lines = _section_content(lines, category)

    if not raw_lines:
        return []

    # Preserve separate bullet items when present.
    if any(re.match(r"^\s*[-*•▪◦]\s+", line) for line in raw_lines):
        return _list_items_from_lines(raw_lines)

    # Join PDF-wrapped lines into one complete paragraph.
    text = " ".join(line.strip() for line in raw_lines if line.strip())
    text = re.sub(r"\s+", " ", text).strip()

    return [text] if text else []


def extract_follow_ups(lines):
    followups = []
    seen = set()

    for line in _section_content(lines, "follow_ups"):
        if re.search(
            r"\b(?:prepared\s+by|prepared\s+on|printed\s+on|generated\s+on)\b",
            line,
            flags=re.I,
        ):
            continue

        matches = list(DATE_RE.finditer(line))

        for match in matches:
            raw_date = match.group(0)
            parsed_date = parse_date(raw_date)

            if not parsed_date:
                continue

            purpose = (
                line[:match.start()] + " " + line[match.end():]
            ).strip()

            purpose = re.sub(
                r"^\s*(?:[-*•▪◦]|\d+[.)])\s*",
                "",
                purpose,
            )

            purpose = re.sub(
                r"^[\s:;,.-]+|[\s:;,.-]+$",
                "",
                purpose,
            )

            purpose = re.sub(
                r"\b(?:on|at|by)\s*$",
                "",
                purpose,
                flags=re.I,
            ).strip()

            purpose = re.sub(r"\s+", " ", purpose)

            if not purpose:
                purpose = "Follow-up appointment"

            key = (parsed_date, _dedupe_key(purpose))

            if key not in seen:
                followups.append({
                    "date": parsed_date,
                    "with_whom": "",
                    "purpose": purpose,
                    "date_as_written": raw_date,
                    "tests_to_bring": [],
                })

                seen.add(key)

    return followups


# ---------------------------------------------------------------------------
# Public API used by app.py
# ---------------------------------------------------------------------------
def extract_care_plan(summary_id, text):
    """Extract a care plan from one discharge summary."""
    lines = (
        (text or "")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .split("\n")
    )

    return {
        "summary_id": str(summary_id),
        "care_plan": {
            "medicines": extract_medicines(lines),
            "stop_medicines": extract_stop_medicines(lines),
            "warning_signs": extract_wrapped_section(lines, "warnings"),
            "diet": extract_wrapped_section(lines, "diet"),
            "activity": list(dict.fromkeys(
                extract_list_items(lines, ["activity"])
                + extract_combined_wound_activity(lines, "activity")
            )),
            "wound_care": list(dict.fromkeys(
                extract_list_items(lines, ["wound_care"])
                + extract_combined_wound_activity(lines, "wound_care")
            )),
            "other_advice": extract_list_items(lines, ["other_advice"]),
            "follow_ups": extract_follow_ups(lines),
        },
    }



def generate_plain_text(care_plan):
    """Create patient-friendly English using extracted source information."""
    out = []

    def clean(value):
        return re.sub(r"^[•\-\s]+", "", str(value or "").strip())

    def patient_wording(value):
        """Expand common clinical shorthand without changing clinical facts."""
        text = clean(value)

        replacements = [
            (r"\bPO\b", "by mouth"),
            (r"\bBD\b", "twice a day"),
            (r"\bTDS\b", "three times a day"),
            (r"\bOD\b", "once a day"),
            (r"\bSOS\b", "when needed"),
            (r"\bPC\b", "after food"),
            (r"\bAC\b", "before food"),
            (r"\btill next visit\b", "until your next visit"),
            (r"\bx\s*6/12\b", "for 6 months"),
            (r"\bx\s*5/7\b", "for 5 days"),
            (r"\bx\s*6\s*weeks\b", "for 6 weeks"),
            (r"\bGLV\b", "green leafy vegetables"),
            (r"\bPNC\b", "postnatal check-up"),
            (r"\bOBG OPD\b", "Obstetrics and Gynaecology outpatient clinic"),
            (r"\bOPD\b", "outpatient clinic"),
            (r"\bCasualty\b", "emergency department"),
            (r"\bper vaginum\b", "through the vagina"),
            (r"\bPV bleeding\b", "vaginal bleeding"),
            (r"\bepigastric pain\b", "pain in the upper abdomen"),
            (r"\bblurring of vision\b", "blurred vision"),
            (r"\blethargy\b", "unusual sleepiness or weakness"),
            (r"\bexclusive breastfeeding\b", "feeding only breast milk"),
            (r"\bHS\b", "at bedtime"),
            (r"\bSL\b", "under the tongue"),
            (r"\bx\s*12/12\b", "for 12 months"),
            (r"\blife\s*long\b", "for life"),
            (r"\bq\s*5\s*min\b", "every 5 minutes"),
            (r"\bmax\s*3\s*tabs\b", "maximum of 3 tablets"),
        ]

        for pattern, replacement in replacements:
            text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)

        return text

    medicines = care_plan.get("medicines") or []

    if medicines:
        out.append("Your medicines")

        for medicine in medicines:
            original = medicine.get("how_to_take_plain", "")

            if original and str(original).strip():
                line = patient_wording(original)
            else:
                fields = [
                    medicine.get(k)
                    for k in ("name", "dose", "frequency", "timing", "duration")
                ]
                line = patient_wording(" ".join(
                    str(x).strip() for x in fields if x and str(x).strip()
                ))

            if line:
                out.append(f"- {line}")

    stops = care_plan.get("stop_medicines") or []

    if stops:
        out.append("Medicines your doctor has asked you to stop")
        out.extend(f"- {clean(item)}" for item in stops)

    for key, heading in (
        ("warning_signs", "Warning signs that need attention"),
        ("diet", "Food and diet"),
        ("activity", "Activity and rest"),
        ("wound_care", "Taking care of your wound"),
        ("other_advice", "Other instructions for your recovery"),
    ):
        values = care_plan.get(key) or []

        if values:
            out.append(heading)
            out.extend(f"- {patient_wording(item)}" for item in values)

    followups = care_plan.get("follow_ups") or []

    if followups:
        out.append("Your follow-up visits")

        for item in followups:
            date_value = clean(item.get("date"))
            purpose = patient_wording(item.get("purpose", ""))

            detail = " — ".join(x for x in (date_value, purpose) if x)

            if detail:
                out.append(f"- {detail}")

    return "\n".join(out)




def translate_to_telugu(english_text, client):
    """Translate a complete care plan into simple Telugu."""

    if not english_text or not english_text.strip():
        return ""

    prompt = f"""
Translate this complete medical care plan into simple,
natural Telugu for patients in India.

IMPORTANT RULES:

1. Write medicine and brand names phonetically in Telugu script.
   Examples:
   Labetalol = లాబెటలోల్
   Paracetamol = పారాసిటమాల్
   Aspirin = ఆస్పిరిన్
   Shelcal = షెల్కల్

2. Expand these abbreviations in Telugu:
   BD = రోజుకు రెండుసార్లు
   OD = రోజుకు ఒకసారి
   SOS = అవసరమైనప్పుడు
   PC = భోజనం తర్వాత
   AC = భోజనానికి ముందు

3. Translate "1 tab" as one tablet in Telugu.

4. Preserve all doses, numbers, units and dates exactly.
   Never interpret or expand 6/12. Keep it as 6/12.

5. Translate every heading, bullet, warning sign and
   follow-up instruction.

6. Do not add, remove, summarize, guess or change
   any medical instruction.

7. Return only the Telugu translation.

8. For every medicine, retain its original English name followed by
   its Telugu transliteration in parentheses.
   Example: Labetalol (లాబెటలోల్).

9. Write mg as ఎం.జి. or keep mg unchanged.
   Do not change the numeric dose.

10. Convert the duration notation x 6/12 into 6 నెలల పాటు.
    Do not change other durations unless their meaning is explicit.

11. Never add medical instructions, urgency, or advice that is
    not present in the original English text.
    Preserve medicine names, doses, frequencies, and follow-up details.

12. For medicine names containing abbreviations, keep the English
    medicine name and its abbreviation together, followed by only
    one Telugu transliteration in parentheses.
    Example: Iron + Folic Acid (IFA) (ఐరన్ + ఫోలిక్ యాసిడ్).
    Do not repeat the abbreviation separately after the Telugu name.
{english_text}
"""

    for attempt in range(1, 3):
        try:
            response = client.models.generate_content(
                model="gemini-3.1-flash-lite",
                contents=prompt,
                config={"http_options": {"timeout": 60000}},
            )

            translated = (response.text or "").strip()

            if translated:
                return translated

            print(f"WARNING: Empty translation. Attempt {attempt}/2")

        except Exception as error:
            print(
                f"WARNING: Flash-Lite translation attempt "
                f"{attempt}/2 failed: {error}"
            )

            # Do not waste requests if the daily quota is exhausted.
            if "429" in str(error) or "RESOURCE_EXHAUSTED" in str(error):
                print("Translation quota exhausted. Stopping retries.")
                break

            if attempt == 1:
                time.sleep(3)

    print("WARNING: Telugu translation could not be generated.")
    return ""


# ---------------------------------------------------------------------------
# Optional dev/test prediction generator
# ---------------------------------------------------------------------------


def main():
    parser = argparse.ArgumentParser(
        description="Generate structured HC-02 care-plan predictions"
    )

    parser.add_argument(
        "--split",
        choices=["dev", "test"],
        default="dev",
    )

    parser.add_argument(
        "--data_dir",
        default=str(HERE / "data"),
    )

    parser.add_argument(
        "--language",
        choices=["te"],
        default="te",
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of NEW summaries to process",
    )

    args = parser.parse_args()

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise SystemExit("GEMINI_API_KEY is not available.")

    client = genai.Client(api_key=api_key)

    data_dir = Path(args.data_dir)
    ids_path = data_dir / f"{args.split}_ids.csv"
    summaries_path = data_dir / "summaries.jsonl"

    if not ids_path.exists() or not summaries_path.exists():
        raise SystemExit(
            f"Required dataset files not found under: {data_dir}"
        )

    with ids_path.open(encoding="utf-8-sig") as handle:
        ids = {
            line.strip()
            for line in handle
            if line.strip()
        }

    output = (
        HERE
        / "submission"
        / f"{args.split}_predictions.jsonl"
    )

    output.parent.mkdir(parents=True, exist_ok=True)

    # Load existing predictions instead of overwriting them.
    existing = {}

    if output.exists():
        with output.open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue

                item = json.loads(line)
                summary_id = item.get("summary_id")

                if summary_id:
                    existing[summary_id] = item

    generated = 0
    skipped = 0

    def save_predictions():
        """Save all predictions atomically after each success."""
        temp_output = output.with_name(output.name + ".tmp")

        with temp_output.open("w", encoding="utf-8") as handle:
            for item in existing.values():
                handle.write(
                    json.dumps(item, ensure_ascii=False) + "\n"
                )

        temp_output.replace(output)

    with summaries_path.open(encoding="utf-8") as source:
        for line in source:
            if not line.strip():
                continue

            record = json.loads(line)
            summary_id = record.get("summary_id")

            if summary_id not in ids:
                continue

            # Skip records that already have a Telugu translation.
            previous = existing.get(summary_id)

            if previous:
                translation = previous.get("translation") or {}
                if isinstance(translation, dict) and translation.get("text", "").strip():
                    skipped += 1
                    continue

            # Limit applies only to newly processed summaries.
            if args.limit is not None and generated >= args.limit:
                break

            print(f"Processing {summary_id}...")

            extracted = extract_care_plan(
                summary_id,
                record.get("text", ""),
            )

            care_plan = extracted["care_plan"]

            english_text = generate_plain_text(care_plan)
            telugu_text = translate_to_telugu(
                english_text,
                client,
            )

            if not telugu_text or not telugu_text.strip():
                print(
                    f"WARNING: Telugu translation failed for {summary_id}. "
                    "Existing predictions have been preserved."
                )
                continue

            prediction = {
                "summary_id": summary_id,
                "care_plan": care_plan,
                "plain_text_en": english_text,
                "translation": {
                    "language_code": args.language,
                    "text": telugu_text,
                },
                "readability": {
                    "metric": "not_computed",
                    "score": None,
                },
            }

            existing[summary_id] = prediction

            # Save immediately after every successful translation.
            save_predictions()

            generated += 1
            print(f"Saved {summary_id} ({generated} new prediction(s)).")

    print("----------------------------------------")
    print(f"New predictions generated: {generated}")
    print(f"Existing predictions skipped: {skipped}")
    print(f"Total predictions saved: {len(existing)}")
    print(f"Output file: {output}")
    print("Verify translation quality before final submission.")





if __name__ == "__main__":
    main()
