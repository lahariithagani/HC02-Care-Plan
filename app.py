#!/usr/bin/env python3
"""CareBridge AI - clinician-assisted discharge care-plan viewer.

Run from the project root:
    python -m streamlit run app.py

Important:
- Use synthetic hackathon data for external translation and text-to-speech.
- This app is not a substitute for clinician review.
- Never send identifiable patient information to external services without
  appropriate authorization and privacy safeguards.
"""
from __future__ import annotations

import html
import io
import json
import os
import re
import sys
import tempfile
import time
from google import genai
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st
import base64
from database import register_hospital
from document_storage import store_verification_document
from database import register_clinician
from database import (
    authenticate_admin,
    get_pending_applications,
    review_application,
    save_patient_care_plan,
    get_care_plan_status,
)
from database import (
    authenticate_clinician,
    get_assigned_cases,
    approve_care_plan,
)
from document_storage import (
    get_applicant_documents,
    review_verification_document,
)

# -----------------------------------------------------------------------------
# Project paths and extractor import
# -----------------------------------------------------------------------------
try:
    PROJECT_DIR = Path(__file__).resolve().parent
except NameError:  # pragma: no cover - useful in interactive execution
    PROJECT_DIR = Path.cwd()

for candidate in (PROJECT_DIR, PROJECT_DIR / "extractor", PROJECT_DIR.parent):
    candidate_text = str(candidate)
    if candidate_text not in sys.path:
        sys.path.insert(0, candidate_text)

try:
    from extractor import extract_care_plan, generate_plain_text
    EXTRACTOR_AVAILABLE = True
    EXTRACTOR_ERROR = None
except Exception as exc:  # show the underlying import issue in the sidebar
    EXTRACTOR_AVAILABLE = False
    EXTRACTOR_ERROR = f"{type(exc).__name__}: {exc}"
    extract_care_plan = None
    generate_plain_text = None
try:
    from metadata_extractor import extract_metadata
    METADATA_EXTRACTOR_AVAILABLE = True
    METADATA_EXTRACTOR_ERROR = None
except Exception as exc:
    METADATA_EXTRACTOR_AVAILABLE = False
    METADATA_EXTRACTOR_ERROR = f"{type(exc).__name__}: {exc}"
    extract_metadata = None

st.set_page_config(
    page_title="CareBridge AI | Patient Care Plan",
    page_icon="🏥",
    layout="wide",
    initial_sidebar_state="expanded",
)


st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700;800&family=Manrope:wght@400;500;600;700;800&display=swap');

    :root {
        --navy: #102A43;
        --navy-light: #243F56;
        --teal: #0D9488;
        --teal-dark: #0F766E;
        --teal-light: #E6FFFA;
        --page: #F4F8FB;
        --white: #FFFFFF;
        --text: #243B53;
        --muted: #627D98;
    }

    .stApp {
        background: var(--page);
        color: var(--text);
        font-family: 'DM Sans', sans-serif;
    }

    [data-testid="stHeader"] {
        background: transparent;
    }

    [data-testid="stSidebar"] {
        background: #102A43;
    }
    [data-testid="stSidebar"] div.stButton > button {
    background: #164E63 !important;
    color: #FFFFFF !important;
    border: 1px solid #3B7180 !important;
    border-radius: 12px !important;
    text-align: left !important;
    font-weight: 600 !important;
    min-height: 48px;
}

[data-testid="stSidebar"] div.stButton > button:hover {
    background: #0D9488 !important;
    color: #FFFFFF !important;
    border-color: #0D9488 !important;
}

    [data-testid="stSidebar"] * {
        color: #FFFFFF;
    }

    .main .block-container {
        max-width: 1200px;
        padding-top: 2rem;
        padding-bottom: 3rem;
    }

    .main-header {
        background: linear-gradient(125deg, #102A43 0%, #164E63 55%, #0D9488 100%);
        padding: 3rem 2.5rem;
        border-radius: 24px;
        margin-bottom: 2rem;
        color: white;
        box-shadow: 0 14px 35px rgba(16, 42, 67, 0.16);
        position: relative;
        overflow: hidden;
    }

    .main-header h1 {
        font-family: 'Manrope', sans-serif;
        font-size: 2.8rem;
        font-weight: 800;
        margin: 0;
        color: white;
        letter-spacing: -1.2px;
    }

    .main-header p {
        color: #E0F2F1;
        font-size: 1.05rem;
        margin-top: .65rem;
    }

    .section-note {
        color: var(--muted);
        font-size: .92rem;
    }

    .safety-note {
        padding: 1rem;
        border-radius: 12px;
        background: #FFF7ED;
        border-left: 4px solid #F59E0B;
        color: #7C2D12;
    }

    .medicine-card, .stop-card, .warning-card,
    .advice-card, .visit-card {
        border-radius: 14px;
        padding: 1rem 1.2rem;
        margin: .65rem 0;
        box-shadow: 0 3px 12px rgba(16, 42, 67, .05);
    }

    .medicine-card {
        background: #EFF6FF;
        border-left: 4px solid #3B82F6;
    }

    .stop-card {
        background: #FEF2F2;
        border-left: 4px solid #DC2626;
    }

    .warning-card {
        background: #FFF1F2;
        border-left: 4px solid #E11D48;
    }

    .advice-card {
        background: #ECFDF5;
        border-left: 4px solid #059669;
    }

    .visit-card {
        background: #F5F3FF;
        border-left: 4px solid #8B5CF6;
    }

    div.stButton > button[kind="primary"] {
        background: linear-gradient(110deg, #0F766E, #0D9488);
        color: white;
        border: none;
        border-radius: 13px;
        min-height: 3.3rem;
        font-size: 1.05rem;
        font-weight: 700;
        box-shadow: 0 6px 16px rgba(13, 148, 136, .2);
        transition: all .2s ease;
    }

    div.stButton > button[kind="primary"]:hover {
        background: linear-gradient(110deg, #115E59, #0F766E);
        transform: translateY(-2px);
        box-shadow: 0 9px 22px rgba(13, 148, 136, .25);
    }

    [data-testid="stFileUploader"] {
        background: #FFFFFF;
        border: 2px dashed #99C9C5;
        border-radius: 16px;
        padding: 1rem;
    }

    [data-testid="stFileUploader"]:hover {
        border-color: #0D9488;
    }

    [data-testid="stMetric"] {
        background: white;
        border: 1px solid #E2E8F0;
        border-radius: 14px;
        padding: 1rem;
    }

    .stTabs [data-baseweb="tab-list"] {
        gap: 10px;
    }

    .stTabs [data-baseweb="tab"] {
        border-radius: 10px;
        padding: .7rem 1.2rem;
    }

    #MainMenu, footer {
        visibility: hidden;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


# -----------------------------------------------------------------------------
# Session state and safe data helpers
# -----------------------------------------------------------------------------
DEFAULT_STATE = {
    "extracted_data": None,
    "plain_text": "",
    "summary_id": "",
    "telugu_text": "",
    "audio_en": None,
    "audio_te": None,
    "fridge_pdf": None,
    "source_label": "",
}
for _key, _default in DEFAULT_STATE.items():
    if _key not in st.session_state:
        st.session_state[_key] = _default


def safe_get_care_plan(result: Any):
    """Return (care_plan, None) or (None, a readable error)."""
    if isinstance(result, dict) and isinstance(result.get("care_plan"), dict):
        return result["care_plan"], None
    if isinstance(result, str):
        try:
            parsed = json.loads(result)
            if isinstance(parsed, dict) and isinstance(parsed.get("care_plan"), dict):
                return parsed["care_plan"], None
        except (json.JSONDecodeError, TypeError):
            pass
    return None, "The extractor did not return the expected {summary_id, care_plan} structure."


def as_list(value: Any) -> list:
    return value if isinstance(value, list) else []


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def build_patient_text(care_plan: dict) -> str:
    """Render all extracted sections without adding medical advice."""
    lines: list[str] = []
    medicines = as_list(care_plan.get("medicines"))
    if medicines:
        lines.append("YOUR MEDICINES")
        for med in medicines:
            if not isinstance(med, dict):
                lines.append(f"- {clean_text(med)}")
                continue
            fields = [med.get(k) for k in ("name", "dose", "frequency", "timing", "duration")]
            detail = " | ".join(clean_text(x) for x in fields if clean_text(x))
            if detail:
                lines.append(f"- {detail}")

    for key, heading in (
        ("stop_medicines", "MEDICINES TO STOP"),
        ("warning_signs", "WARNING SIGNS"),
        ("diet", "FOOD AND DIET"),
        ("activity", "ACTIVITY AND REST"),
        ("wound_care", "WOUND CARE"),
        ("other_advice", "OTHER DISCHARGE ADVICE"),
    ):
        items = as_list(care_plan.get(key))
        if items:
            lines.append(heading)
            for item in items:
                if isinstance(item, dict):
                    rendered = " — ".join(clean_text(v) for v in item.values() if clean_text(v))
                else:
                    rendered = clean_text(item)
                if rendered:
                    lines.append(f"- {rendered}")

    followups = as_list(care_plan.get("follow_ups"))
    if followups:
        lines.append("FOLLOW-UP VISITS")
        for followup in followups:
            if not isinstance(followup, dict):
                lines.append(f"- {clean_text(followup)}")
                continue
            parts = [followup.get("date"), followup.get("with_whom"), followup.get("purpose")]
            rendered = " — ".join(clean_text(x) for x in parts if clean_text(x))
            if rendered:
                lines.append(f"- {rendered}")

    return "\n".join(lines) if lines else "No care-plan details were extracted. Please review the source summary."


def reset_generated_outputs() -> None:
    """Clear outputs belonging to a previous uploaded summary."""
    st.session_state.telugu_text = ""
    st.session_state.audio_en = None
    st.session_state.audio_te = None
    st.session_state.fridge_pdf = None


# -----------------------------------------------------------------------------
# Telugu translation
# -----------------------------------------------------------------------------
# This uses an external translation provider via deep-translator. Medical terms,
# medicine names, doses, codes and dates are protected before translation.
# It is not a substitute for review by a fluent Telugu-speaking clinician.
PROTECTED_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|"
    r"\d+\s*/\s*\d+|"
    r"\d\s*-\s*\d\s*-\s*\d(?:\s*-\s*\d)?|"
    r"\d+(?:\.\d+)?"
    r")(?![A-Za-z0-9])",
    re.IGNORECASE,
)

def translate_to_telugu(text: str, care_plan: dict) -> str:
    """Translate English care plans into Telugu using Gemini."""

    if not text or not text.strip():
        return ""

    api_key = st.secrets.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Gemini API key is not configured.")

    protected_values = []

    
    
def translate_to_telugu(text: str, care_plan: dict) -> str:
    """Translate English care plans into Telugu using Gemini."""

    if not text or not text.strip():
        return ""

    api_key = st.secrets.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Gemini API key is not configured.")

    protected_values = []

    token_map = {}
    working = text

    def add_token(value):
        token = f"ZXQCAREBRIDGEKEEP{len(token_map):04d}QXZ"
        token_map[token] = value
        return token

    for value in protected_values:
        if value in working:
            working = working.replace(value, add_token(value))

    working = PROTECTED_TOKEN_RE.sub(
        lambda match: add_token(match.group(0)), working
    )

    prompt = f"""
Translate the following complete medical care plan into
simple, natural Telugu for patients and family members in India.

IMPORTANT LANGUAGE AND FORMATTING RULES:

1. Translate all headings, instructions, warnings, diet advice
   and activity advice into clear, natural Telugu.

2. For EVERY medicine name, use Telugu transliteration FIRST,
   followed immediately by the exact original English name in parentheses.

   Required format:
   TeluguMedicineName (EnglishMedicineName)

   Examples:
   పారాసిటమాల్ (Paracetamol)
   షెల్‌కాల్ (Shelcal)
   పాంటోప్రజోల్ (Pantoprazole)

   Apply this to ALL medicines, including unfamiliar medicines
   that are not listed in any dictionary.

3. Keep all numbers in Western digits (0-9).
   NEVER use Telugu numerals.

4. Keep medicine doses and units in Latin script exactly as written.
   Examples: 500 mg, 5 ml, 1 tablet.

5. Keep medical abbreviations in Latin script and explain them
   in Telugu in parentheses:
   - BD (రోజుకు రెండుసార్లు)
   - OD (రోజుకు ఒకసారి)
   - SOS (అవసరమైనప్పుడు)
   - PC (భోజనం తర్వాత)
   - AC (భోజనానికి ముందు)

6. Expand x 6/12 as 6 నెలల పాటు, only when it means
   a duration of six months in the source.

7. Do not include English explanations in the Telugu translation.
   Original English medicine names in parentheses are required.

8. Preserve every medicine name, dose, number, date and
   measurement exactly. Do not convert or alter them.

9. Never add, remove, summarize, guess or invent medical instructions.

10. Preserve the original headings' order and keep each instruction
    as a separate bullet point.

11. Keep each medicine as a separate entry.

12. Preserve all protected tokens exactly as provided.

13. Return only the Telugu translation.

CARE PLAN:
{working}
"""

    client = genai.Client(api_key=api_key)
    translated_text = ""

    for attempt in range(2):
        try:
            response = client.models.generate_content(
                model="gemini-3.1-flash-lite",
                contents=prompt,
                config={"http_options": {"timeout": 60000}},
            )

            translated_text = (response.text or "").strip()

            if translated_text:
                break

            raise RuntimeError("Gemini returned an empty translation.")

        except Exception as exc:
            error_message = str(exc)

            if "429" in error_message or "RESOURCE_EXHAUSTED" in error_message:
                raise RuntimeError(
                    "Gemini translation quota is exhausted. "
                    "Please try again later or use the English care plan."
                ) from exc

            if attempt == 0:
                time.sleep(3)
            else:
                raise RuntimeError(
                    f"Gemini Telugu translation failed: {error_message}"
                ) from exc

    if not translated_text:
        raise RuntimeError("Gemini could not generate Telugu translation.")

    missing_tokens = [
        token for token in token_map
        if token not in translated_text
    ]

    if missing_tokens:
           raise RuntimeError(
            f"Gemini changed protected tokens: {missing_tokens}"
        )

    for token, original in token_map.items():
        translated_text = translated_text.replace(token, original)

    return translated_text


# -----------------------------------------------------------------------------
# Text-to-speech (external gTTS provider)
# -----------------------------------------------------------------------------
def generate_audio(text: str, language: str = "en") -> bytes:
    if not text.strip():
        raise ValueError("There is no text available for audio generation.")
    try:
        from gtts import gTTS
    except ImportError as exc:
        raise RuntimeError("gTTS is missing. Run: python -m pip install gTTS") from exc
    buffer = io.BytesIO()
    gTTS(text=text, lang=language, slow=False).write_to_fp(buffer)
    return buffer.getvalue()


# -----------------------------------------------------------------------------
# Upload and sample helpers
# -----------------------------------------------------------------------------
def extract_text_from_pdf(uploaded_file) -> str:
    try:
        import pypdf
    except ImportError as exc:
        raise RuntimeError("pypdf is missing. Run: python -m pip install pypdf") from exc
    uploaded_file.seek(0)
    reader = pypdf.PdfReader(uploaded_file)
    text = "\n".join(page.extract_text() or "" for page in reader.pages).strip()
    if not text:
        raise ValueError(
            "No selectable text was found in this PDF. It may be a scanned image; "
            "this app currently does not perform OCR."
        )
    return text


def load_sample_text():
    dataset_path = PROJECT_DIR / "data" / "summaries.jsonl"
    if not dataset_path.exists():
        return None, None
    with dataset_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                record = json.loads(line)
                return record.get("summary_id"), record.get("text", "")
    return None, None


# -----------------------------------------------------------------------------
# Medication schedule overview — no invented clock times
# -----------------------------------------------------------------------------
def generate_timetable(medicines: list[dict]) -> list[dict]:
    """Show only frequency/timing stated by the source; never assign clock times."""
    rows = []
    for med in medicines:
        if not isinstance(med, dict):
            continue
        frequency = clean_text(med.get("frequency"))
        timing = clean_text(med.get("timing"))
        freq_upper = frequency.upper()
        if re.search(r"\b(SOS|PRN)\b|as needed|when needed|if needed", frequency, re.I):
            note = "As needed in the source; not shown as a routine scheduled dose."
        elif not frequency:
            note = "Frequency not specified in the extracted source; clinician review required."
        else:
            note = "Frequency copied from the discharge summary; exact clock times are not inferred."
        rows.append({
            "Medicine": clean_text(med.get("name")),
            "Dose": clean_text(med.get("dose")) or "Not stated",
            "Frequency (source)": frequency or "Not stated",
            "Timing (source)": timing or "Not stated",
            "Duration (source)": clean_text(med.get("duration")) or "Not stated",
            "Schedule note": note,
        })
    return rows


# -----------------------------------------------------------------------------
# Fridge sheet PDF — source-grounded, escaped text, no invented hospital details
# -----------------------------------------------------------------------------


def generate_fridge_sheet(
    care_plan: dict,
    summary_id: str,
    language: str = "en",
    translated_text: str = "",
) -> bytes:
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import cm
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import (
            SimpleDocTemplate, Paragraph, Spacer, Table,
            TableStyle, KeepInFrame
        )
    except ImportError as exc:
        raise RuntimeError(
            "reportlab is missing. Run: python -m pip install reportlab"
        ) from exc

    is_telugu = language == "te"
    if is_telugu:
        if not translated_text.strip():
            raise ValueError(
                "Generate the Telugu translation before creating the PDF."
            )

        medicine_names = {
            "Labetalol": "లాబెటలోల్",
            "Paracetamol": "పారాసిటమాల్",
            "Aspirin": "ఆస్పిరిన్",
            "Shelcal": "షెల్‌కాల్",
            "Iron + Folic acid (IFA)": "ఐరన్ + ఫోలిక్ యాసిడ్",
            "Iron + Folic acid": "ఐరన్ + ఫోలిక్ యాసిడ్",
            "Pantoprazole": "పాంటోప్రజోల్",
            "Amoxicillin-clavulanate": "అమోక్సిసిలిన్-క్లావులనేట్",
        }

        def telugu_display(value):
            value = clean_text(value)

            value = re.sub(r"\bmg\b", "మి.గ్రా.", value, flags=re.I)
            value = re.sub(r"\bmcg\b", "మైక్రోగ్రా.", value, flags=re.I)
            value = re.sub(r"\bml\b", "మి.లీ.", value, flags=re.I)
            value = re.sub(
                r"\bIU\b", "అంతర్జాతీయ యూనిట్లు", value, flags=re.I
            )

            value = re.sub(
                r"\b(\d+)\s*tab(?:let)?s?\b",
                lambda m: m.group(1) + (
                    " మాత్ర" if m.group(1) == "1" else " మాత్రలు"
                ),
                value,
                flags=re.I,
            )

            abbreviation_meanings = {
                "BD": "రోజుకు రెండుసార్లు",
                "OD": "రోజుకు ఒకసారి",
                "SOS": "అవసరమైనప్పుడు మాత్రమే",
                "PC": "భోజనం చేసిన తర్వాత",
                "AC": "భోజనం చేయడానికి ముందు",
            }

            for abbreviation, meaning in abbreviation_meanings.items():
                pattern = (
                    r"\b" + abbreviation
                    + r"\b(?:\s*\([^)]*\))*"
                )
                value = re.sub(pattern, meaning, value, flags=re.I)

            value = re.sub(
                r"\bx\s*6/12\b", "6 నెలల పాటు", value, flags=re.I
            )

            for english_name, telugu_name in medicine_names.items():
                pattern = re.compile(
                    re.escape(english_name) + r"(?!\s*\()",
                    flags=re.I,
                )
                value = pattern.sub(
                    lambda m: m.group(0) + " (" + telugu_name + ")",
                    value,
                )

            return value

        heading_map = {
            "నిలిపివేయవలసిన మందులు": "నిలిపివేయాల్సిన మందులు",
            "నిలిపివేయాల్సిన మందులు": "నిలిపివేయాల్సిన మందులు",
            "హెచ్చరిక సంకేతాలు": "హెచ్చరిక సంకేతాలు",
            "ఆహారం మరియు డైట్": "ఆహారం మరియు ఆహార నియమాలు",
            "ఆహారం మరియు ఆహార నియమాలు": "ఆహారం మరియు ఆహార నియమాలు",
            "కార్యకలాపాలు మరియు విశ్రాంతి": "కార్యకలాపాలు మరియు విశ్రాంతి",
            "ఇతర డిశ్చార్జ్ సూచనలు": "ఇతర సంరక్షణ సూచనలు",
            "ఇతర సూచనలు": "ఇతర సంరక్షణ సూచనలు",
            "తదుపరి సందర్శనలు": "తదుపరి వైద్య సందర్శనలు",
            "తదుపరి వైద్య సందర్శనలు": "తదుపరి వైద్య సందర్శనలు",
        }

        sections = []
        current_heading = "మీ మందులు"
        current_items = []

        for raw_line in translated_text.splitlines():
            line = raw_line.strip()

            if not line:
                continue

            line = re.sub(r"^#{1,6}\s*", "", line)
            line = re.sub(r"^[⛔🚨🍽️🚶🩹📌]+\s*", "", line)

            is_heading = line in heading_map or (
                line.startswith("మీ మందులు")
                or line.startswith("మందులు")
            )

            if is_heading:
                if current_items:
                    sections.append((current_heading, current_items))
                current_heading = heading_map.get(line, "మీ మందులు")
                current_items = []
                continue

            line = re.sub(r"^[•▪●*-]\s*", "", line).strip()

            if line:
                current_items.append(line)

        if current_items:
            sections.append((current_heading, current_items))

        def escape_text(value):
            return html.escape(clean_text(value))

        html_sections = []

        for heading, items in sections:
            section_html = [
                f'<section class="section"><h2>{escape_text(heading)}</h2>'
            ]

            if heading == "మీ మందులు":
                for item in items:
                    parts = [
                        p.strip() for p in item.split("|") if p.strip()
                    ]

                    if not parts:
                        continue

                    medicine_name = telugu_display(parts[0])

                    section_html.append(
                        '<div class="medicine">'
                        f'<h3>{escape_text(medicine_name)}</h3>'
                        '<ul>'
                    )

                    for detail in parts[1:]:
                        section_html.append(
                            f'<li>{escape_text(telugu_display(detail))}</li>'
                        )

                    section_html.append("</ul></div>")

            else:
                section_html.append("<ul>")

                for item in items:
                    section_html.append(
                        f'<li>{escape_text(telugu_display(item))}</li>'
                    )

                section_html.append("</ul>")

            section_html.append("</section>")
            html_sections.append("".join(section_html))

        warning_text = (
            "వైద్యుని సూచనలను పాటించండి. ఈ పత్రం ఆధారంగా మాత్రమే "
            "మందులను ప్రారంభించవద్దు, ఆపవద్దు లేదా మోతాదును మార్చవద్దు. "
            "సందేహాలు ఉంటే మీ వైద్య బృందాన్ని సంప్రదించండి."
        )

        html_content = f"""
        <div class="header">
            <h1>కేర్‌బ్రిడ్జ్ AI</h1>
            <h2>రోగి సంరక్షణ ప్రణాళిక</h2>
            <p>సారాంశ ID: {escape_text(summary_id)}
            | తేదీ: {datetime.now().strftime('%d-%m-%Y')}</p>
        </div>
        {''.join(html_sections)}
        <div class="footer">{escape_text(warning_text)}</div>
        """

        return generate_telugu_fridge_pdf(html_content)

    def para_text(value):
        return html.escape(clean_text(value)).replace("\n", "<br/>")

    font_name = "Helvetica"
    bold_font = "Helvetica-Bold"

    if is_telugu:
        regular_path = Path(__file__).parent / "assets" / "gautami.ttf"
        bold_path = Path(__file__).parent / "assets" / "gautamib.ttf"

        if not regular_path.exists() or not bold_path.exists():
            raise RuntimeError("Telugu font files are missing from assets.")

        if "CareBridgeTelugu" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("CareBridgeTelugu", str(regular_path)))
            pdfmetrics.registerFont(
                TTFont("CareBridgeTelugu-Bold", str(bold_path))
            )

        font_name = "CareBridgeTelugu"
        bold_font = "CareBridgeTelugu-Bold"

    file_descriptor, temp_path = tempfile.mkstemp(suffix=".pdf")
    os.close(file_descriptor)

    try:
        document = SimpleDocTemplate(
            temp_path,
            pagesize=A4,
            leftMargin=1.25 * cm,
            rightMargin=1.25 * cm,
            topMargin=1.0 * cm,
            bottomMargin=1.0 * cm,
        )

        styles = getSampleStyleSheet()

        title_style = ParagraphStyle(
            "FridgeTitle",
            parent=styles["Title"],
            fontName=bold_font,
            fontSize=16,
            leading=20,
            alignment=1,
            textColor=colors.HexColor("#123B52"),
            spaceAfter=5,
        )

        subtitle_style = ParagraphStyle(
            "FridgeSubtitle",
            parent=styles["Normal"],
            fontName=font_name,
            fontSize=8,
            leading=11,
            textColor=colors.HexColor("#64748B"),
            alignment=1,
        )

        heading_style = ParagraphStyle(
            "FridgeHeading",
            parent=styles["Heading3"],
            fontName=bold_font,
            fontSize=10,
            leading=13,
            textColor=colors.HexColor("#087E78"),
            spaceAfter=3,
        )

        body_style = ParagraphStyle(
            "FridgeBody",
            parent=styles["BodyText"],
            fontName=font_name,
            fontSize=8.5,
            leading=12,
            textColor=colors.HexColor("#243B53"),
            spaceAfter=2,
            splitLongWords=True,
        )

        warning_style = ParagraphStyle(
            "FridgeWarning",
            parent=body_style,
            fontSize=8,
            leading=11,
            textColor=colors.HexColor("#991B1B"),
        )

        story = []
    
        if is_telugu:
            if not translated_text.strip():
                raise ValueError(
                    "Generate the Telugu translation before creating the PDF."
                )

            story.append(Paragraph("కేర్‌బ్రిడ్జ్ AI", title_style))
            story.append(
                Paragraph("రోగి సంరక్షణ ప్రణాళిక", title_style)
            )
            story.append(
                Paragraph(
                    f"సారాంశ ID: {para_text(summary_id)}"
                    f" | తేదీ: {datetime.now().strftime('%d-%m-%Y')}",
                    subtitle_style,
                )
            )
            story.append(Spacer(1, 10))

            # Telugu names for commonly encountered medicines.
            medicine_names = {
                "Labetalol": "లాబెటలోల్",
                "Paracetamol": "పారాసిటమాల్",
                "Aspirin": "ఆస్పిరిన్",
                "Shelcal": "షెల్‌కాల్",
                "Iron + Folic acid (IFA)": "ఐరన్ + ఫోలిక్ యాసిడ్",
                "Iron + Folic acid": "ఐరన్ + ఫోలిక్ యాసిడ్",
                "Pantoprazole": "పాంటోప్రజోల్",
                "Amoxicillin-clavulanate": "అమోక్సిసిలిన్-క్లావులనేట్",
            }

            
            def telugu_display(value):
                value = clean_text(value)

                # Convert dosage units into Telugu; preserve Western digits.
                value = re.sub(r"\bmg\b", "మి.గ్రా.", value, flags=re.I)
                value = re.sub(r"\bmcg\b", "మైక్రోగ్రా.", value, flags=re.I)
                value = re.sub(r"\bml\b", "మి.లీ.", value, flags=re.I)
                value = re.sub(r"\bIU\b", "అంతర్జాతీయ యూనిట్లు", value, flags=re.I)

                # Convert tablet quantities.
                value = re.sub(
                    r"\b(\d+)\s*tab(?:let)?s?\b",
                    lambda m: m.group(1) + (
                        " మాత్ర" if m.group(1) == "1" else " మాత్రలు"
                    ),
                    value,
                    flags=re.I,
                )

                # Normalize abbreviations and remove duplicate explanations.
                abbreviation_meanings = {
                    "BD": "రోజుకు రెండుసార్లు",
                    "OD": "రోజుకు ఒకసారి",
                    "SOS": "అవసరమైనప్పుడు మాత్రమే",
                    "PC": "భోజనం చేసిన తర్వాత",
                    "AC": "భోజనం చేయడానికి ముందు",
                }

                for abbreviation, meaning in abbreviation_meanings.items():
                    pattern = (
                        r"\b" + abbreviation
                        + r"\b(?:\s*\([^)]*\))*"
                    )
                    value = re.sub(
                        pattern,
                        abbreviation + " (" + meaning + ")",
                        value,
                        flags=re.I,
                    )

                # Expand six-month duration.
                value = re.sub(
                    r"\bx\s*6/12\b",
                    "6 నెలల పాటు",
                    value,
                    flags=re.I,
                )

                # Add Telugu medicine names only if not already present.
                for english_name, telugu_name in medicine_names.items():
                    pattern = re.compile(
                        re.escape(english_name)
                        + r"(?!\s*\()",
                        flags=re.I,
                    )
                    value = pattern.sub(
                        lambda m: m.group(0) + " (" + telugu_name + ")",
                        value,
                    )

                return para_text(value)

            # Identify headings and retain all individual instructions.
            heading_map = {
                "నిలిపివేయవలసిన మందులు": "నిలిపివేయాల్సిన మందులు",
                "నిలిపివేయాల్సిన మందులు": "నిలిపివేయాల్సిన మందులు",
                "హెచ్చరిక సంకేతాలు": "హెచ్చరిక సంకేతాలు",
                "ఆహారం మరియు డైట్": "ఆహారం మరియు ఆహార నియమాలు",
                "ఆహారం మరియు ఆహార నియమాలు": "ఆహారం మరియు ఆహార నియమాలు",
                "కార్యకలాపాలు మరియు విశ్రాంతి": "కార్యకలాపాలు మరియు విశ్రాంతి",
                "ఇతర డిశ్చార్జ్ సూచనలు": "ఇతర సంరక్షణ సూచనలు",
                "ఇతర సూచనలు": "ఇతర సంరక్షణ సూచనలు",
                "తదుపరి సందర్శనలు": "తదుపరి వైద్య సందర్శనలు",
                "తదుపరి వైద్య సందర్శనలు": "తదుపరి వైద్య సందర్శనలు",
            }

            sections = []
            current_heading = "మీ మందులు"
            current_items = []

            for raw_line in translated_text.splitlines():
                line = raw_line.strip()

                if not line:
                    continue

                # Remove Markdown heading markers and decorative emojis.
                line = re.sub(r"^#{1,6}\s*", "", line)
                line = re.sub(r"^[⛔🚨🍽️🚶🩹📌]+\s*", "", line)

                is_heading = line in heading_map or (
                    line.startswith("మీ మందులు")
                    or line.startswith("మందులు")
                )

                if is_heading:
                    if current_items:
                        sections.append((current_heading, current_items))
                    current_heading = heading_map.get(line, "మీ మందులు")
                    current_items = []
                    continue

                line = re.sub(r"^[•▪●*-]\s*", "", line).strip()

                if line:
                    current_items.append(line)

            if current_items:
                sections.append((current_heading, current_items))

            # Display each section in a separate card.
            for heading, items in sections:
                content = [
                    Paragraph(para_text(heading), heading_style)
                ]

                if heading == "మీ మందులు":
                    for item in items:
                        parts = [p.strip() for p in item.split("|") if p.strip()]

                        if not parts:
                            continue

                        
                       

                        medicine_name = parts[0]

                        for english_name, telugu_name in medicine_names.items():
                            if medicine_name.lower().startswith(
                                english_name.lower()
                            ):
                                medicine_name = (
                                    f"{telugu_name} ({english_name})"
                                )
                                break

                        medicine_detail = [
                            Paragraph(
                                para_text(medicine_name),
                                heading_style,
                            )
                        ]


                        for detail in parts[1:]:
                            medicine_detail.append(
                                Paragraph(
                                    "• " + telugu_display(detail),
                                    body_style,
                                )
                            )

                        medicine_card = Table(
                            [[medicine_detail]],
                            colWidths=[16.5 * cm],
                        )
                        medicine_card.setStyle(
                            TableStyle([
                                ("BACKGROUND", (0, 0), (-1, -1),
                                 colors.white),
                                ("BOX", (0, 0), (-1, -1), 0.7,
                                 colors.HexColor("#99D5CC")),
                                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                                ("TOPPADDING", (0, 0), (-1, -1), 5),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                            ])
                        )
                        content.append(medicine_card)
                        content.append(Spacer(1, 4))

                else:
                    for item in items:
                        content.append(
                            Paragraph(
                                "• " + telugu_display(item),
                                warning_style if heading == "హెచ్చరిక సంకేతాలు"
                                else body_style,
                            )
                        )

                section_table = Table(
                    [[content]],
                    colWidths=[17 * cm],
                )
                section_table.setStyle(
                    TableStyle([
                        ("BACKGROUND", (0, 0), (-1, -1),
                         colors.HexColor("#F0FDFA")),
                        ("BOX", (0, 0), (-1, -1), 0.7,
                         colors.HexColor("#B7E4DF")),
                        ("LEFTPADDING", (0, 0), (-1, -1), 8),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                        ("TOPPADDING", (0, 0), (-1, -1), 6),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ])
                )

                story.append(section_table)
                story.append(Spacer(1, 6))

            warning_text = (
                "వైద్యుని సూచనలను పాటించండి. ఈ పత్రం ఆధారంగా మాత్రమే "
                "మందులను ప్రారంభించవద్దు, ఆపవద్దు లేదా మోతాదును మార్చవద్దు. "
                "సందేహాలు ఉంటే మీ వైద్య బృందాన్ని సంప్రదించండి."
            )

            story.append(
                Paragraph(para_text(warning_text), warning_style)
            )


        else:
            story.append(
                Paragraph("CAREBRIDGE AI — PATIENT CARE PLAN", title_style)
            )
            story.append(
                Paragraph(
                    f"Summary ID: {para_text(summary_id)}"
                    f" &nbsp; | &nbsp; Date: "
                    f"{datetime.now().strftime('%d-%m-%Y')}",
                    subtitle_style,
                )
            )
            story.append(Spacer(1, 8))

            def add_section(title, values, style=body_style):
                if not values:
                    return

                content = [Paragraph(para_text(title), heading_style)]

                for value in values:
                    if isinstance(value, dict):
                        value = " — ".join(
                            clean_text(v)
                            for v in value.values()
                            if clean_text(v)
                        )

                    if clean_text(value):
                        content.append(
                            Paragraph("• " + para_text(value), style)
                        )

                section_table = Table(
                    [[content]],
                    colWidths=[17.0 * cm],
                )
                section_table.setStyle(
                    TableStyle([
                        ("BACKGROUND", (0, 0), (-1, -1),
                         colors.HexColor("#F0FDFA")),
                        ("BOX", (0, 0), (-1, -1), 0.6,
                         colors.HexColor("#B7E4DF")),
                        ("LEFTPADDING", (0, 0), (-1, -1), 9),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                        ("TOPPADDING", (0, 0), (-1, -1), 6),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ])
                )
                story.append(section_table)
                story.append(Spacer(1, 5))

            med_lines = []

            for med in as_list(care_plan.get("medicines")):
                if isinstance(med, dict):
                    fields = [
                        med.get(k)
                        for k in (
                            "name", "dose", "frequency",
                            "timing", "duration"
                        )
                    ]
                    detail = " | ".join(
                        clean_text(v) for v in fields if clean_text(v)
                    )
                else:
                    detail = clean_text(med)

                if detail:
                    med_lines.append(detail)

            add_section("YOUR MEDICINES", med_lines)
            add_section("MEDICINES TO STOP",
                        as_list(care_plan.get("stop_medicines")),
                        warning_style)
            add_section("WARNING SIGNS",
                        as_list(care_plan.get("warning_signs")),
                        warning_style)
            add_section("FOOD AND DIET", as_list(care_plan.get("diet")))
            add_section("ACTIVITY AND REST",
                        as_list(care_plan.get("activity")))
            add_section("WOUND CARE",
                        as_list(care_plan.get("wound_care")))
            add_section("OTHER DISCHARGE ADVICE",
                        as_list(care_plan.get("other_advice")))
            add_section("FOLLOW-UP VISITS",
                        as_list(care_plan.get("follow_ups")))

            story.append(
                Paragraph(
                    "Clinician review required. Do not start, stop or "
                    "change medicines based only on this generated sheet.",
                    warning_style,
                )
            )

        # Fit the content onto one A4 page without dropping instructions.
        page_content = KeepInFrame(
            17.0 * cm,
            27.0 * cm,
            story,
            mode="shrink",
            hAlign="LEFT",
            vAlign="TOP",
        )

        document.build([page_content])

        with open(temp_path, "rb") as generated:
            return generated.read()

    finally:
        try:
            os.unlink(temp_path)
        except OSError:
            pass

# -----------------------------------------------------------------------------
# Rendering helpers
# -----------------------------------------------------------------------------
def generate_telugu_fridge_pdf(html_content: str) -> bytes:
    from pathlib import Path
    from playwright.sync_api import sync_playwright

    font_path = (
        Path(__file__).parent / "assets" / "gautami.ttf"
    ).resolve().as_uri()

    html = f"""
    <!DOCTYPE html>
    <html lang="te">
    <head>
        <meta charset="UTF-8">
        <style>
            @font-face {{
                font-family: Gautami;
                src: url("{font_path}") format("truetype");
            }}

            @page {{
                size: A4;
                margin: 10mm;
            }}

            * {{
                box-sizing: border-box;
            }}

            body {{
                font-family: Gautami, sans-serif;
                margin: 0;
                color: #17324D;
                font-size: 10pt;
                line-height: 1.45;
            }}

            .sheet {{
                width: 100%;
            }}

            h1 {{
                font-size: 19pt;
                text-align: center;
                margin: 0 0 5px;
            }}

            h2 {{
                font-size: 12pt;
                color: #087E83;
                margin: 10px 0 4px;
            }}

            p, li {{
                margin: 3px 0;
            }}

            ul {{
                padding-left: 18px;
                margin: 3px 0;
            }}
        </style>
    </head>
    <body>
        <div class="sheet">
            {html_content}
        </div>
    </body>
    </html>
    """

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=(
                r"C:\Program Files\Google\Chrome\Application\chrome.exe"
            ),
            headless=True,
        )

        page = browser.new_page()
        page.set_content(html, wait_until="load")

        pdf_bytes = page.pdf(
            format="A4",
            print_background=True,
            prefer_css_page_size=True,
            margin={
                "top": "10mm",
                "bottom": "10mm",
                "left": "10mm",
                "right": "10mm",
            },
        )

        browser.close()

    return pdf_bytes
def render_items(title: str, values: list, css_class: str = "advice-card") -> None:
    if not values:
        return
    st.markdown(f"#### {title}")
    for item in values:
        if isinstance(item, dict):
            rendered = " — ".join(clean_text(v) for v in item.values() if clean_text(v))
        else:
            rendered = clean_text(item)
        if rendered:
            st.markdown(
                f'<div class="{css_class}">{html.escape(rendered)}</div>',
                unsafe_allow_html=True,
            )


def render_medicines(medicines: list) -> None:
    if not medicines:
        st.info("No medicines were extracted. Check the original summary and ask a clinician to review it.")
        return
    st.markdown("#### 💊 Your medicines")
    for index, med in enumerate(medicines, start=1):
        if not isinstance(med, dict):
            rendered = clean_text(med)
        else:
            parts = [med.get(k) for k in ("name", "dose", "frequency", "timing", "duration")]
            rendered = " | ".join(clean_text(value) for value in parts if clean_text(value))
        st.markdown(
            f'<div class="medicine-card"><b>{index}.</b> {html.escape(rendered)}</div>',
            unsafe_allow_html=True,
        )

def render_telugu_cards(text: str) -> None:
    """Display translated Telugu sections as highlighted cards."""
    icons = [
        "💊", "⛔", "🚨", "🍽️", "🚶",
        "🩹", "📌", "📅"
    ]

    sections = re.split(r"\n\s*\n", text.strip())

    for index, section in enumerate(sections):
        lines = [line.strip() for line in section.splitlines() if line.strip()]
        if not lines:
            continue

        heading = lines[0].lstrip("# ").strip()
        content = lines[1:]

        icon = icons[min(index, len(icons) - 1)]

        st.markdown(f"#### {icon} {heading}")

        if content:
            css_class = (
                "medicine-card" if index == 0
                else "warning-card" if index == 2
                else "visit-card" if index == 7
                else "stop-card" if index == 1
                else "medicine-card"
            )

            for item in content:
                rendered = re.sub(r"^[-•]\s*", "", item)
                st.markdown(
                    f'<div class="{css_class}">{html.escape(rendered)}</div>',
                    unsafe_allow_html=True,
                )



def show_audio_controls(text: str, language: str, state_key: str, button_key: str, download_key: str, file_name: str):
    label = "English" if language == "en" else "Telugu"
    if st.button(f"🔊 Generate {label} Audio", key=button_key, width="stretch"):
        with st.spinner(f"Generating {label} audio..."):
            try:
                st.session_state[state_key] = generate_audio(text, language)
                st.success(f"{label} audio generated.")
            except Exception as exc:
                st.error(f"Audio generation failed: {exc}")
    audio_bytes = st.session_state.get(state_key)
    if audio_bytes:
        st.audio(audio_bytes, format="audio/mp3")
        st.download_button(
            f"⬇ Download {label} MP3", data=audio_bytes, file_name=file_name,
            mime="audio/mpeg", key=download_key, width="stretch",
        )


# -----------------------------------------------------------------------------
# Main Streamlit app
# -----------------------------------------------------------------------------

def main() -> None:
    if "current_page" not in st.session_state:
        st.session_state.current_page = "Landing"

    current_page = st.session_state.current_page

    # MAIN LANDING PAGE
    if current_page == "Landing":
        st.title("CareBridge AI")
        st.subheader("Your bridge from hospital to home")
        st.write("Choose your workspace")

        col1, col2 = st.columns(2)

        with col1:
            if st.button("Patient Portal", use_container_width=True):
                st.session_state.current_page = "Home"
                st.rerun()

            if st.button("Hospital Portal", use_container_width=True):
                st.session_state.current_page = "Hospital Management"
                st.rerun()

        with col2:
            if st.button("Clinician Portal", use_container_width=True):
                st.session_state.current_page = "Doctor / Clinician"
                st.rerun()

            if st.button("Central Admin Portal", use_container_width=True):
                st.session_state.current_page = "Central Admin"
                st.rerun()

            return


    with st.sidebar:
        st.markdown("## CareBridge AI")
        st.caption("Connected care. Clearer recovery.")
        st.markdown("---")

        if current_page == "Landing":
            st.info("Select a portal from the home page.")

        elif current_page == "Home":
            st.markdown("### Patient Portal")
            pages = [
                ("Home / Upload Summary", "Home"),
                ("Choose language", "Choose language"),
                ("English care plan", "English"),
                ("తెలుగు కేర్ ప్లాన్", "Telugu"),
                ("Medicine timetable", "Schedule"),
            ]

            for label, page in pages:
                if st.button(label, key=f"patient_{page}", use_container_width=True):
                    st.session_state.current_page = page
                    st.rerun()

            if st.button("Back to portals", key="back_to_portals", use_container_width=True):
                st.session_state.current_page = "Landing"
                st.rerun()

        else:
            st.markdown("### Professional Workspace")
            if st.button("Back to portals", use_container_width=True):
                st.session_state.current_page = "Landing"
                st.rerun()

        st.markdown("---")
        st.caption("CareBridge AI | Secure healthcare coordination")

    if not EXTRACTOR_AVAILABLE:
        st.error("The extractor is unavailable. Check extractor/__init__.py and extractor/extractor.py.")
        st.stop()


    current_page = st.session_state.current_page

    # MAIN LANDING PAGE

    # MAIN LANDING PAGE
    if current_page == "Landing":
        st.title("CareBridge AI")
        st.subheader("Your bridge from hospital to home")
        st.write("Choose your workspace")

        col1, col2 = st.columns(2)

        with col1:
            if st.button("Patient Portal", use_container_width=True):
                st.session_state.current_page = "Home"
                st.rerun()

            if st.button("Hospital Portal", use_container_width=True):
                st.session_state.current_page = "Hospital Management"
                st.rerun()

        with col2:
            if st.button("Clinician Portal", use_container_width=True):
                st.session_state.current_page = "Doctor / Clinician"
                st.rerun()

            if st.button("Central Admin Portal", use_container_width=True):
                st.session_state.current_page = "Central Admin"
                st.rerun()

        return

    




   # HOME PAGE
    if current_page == "Home":
        st.markdown(
            """
            <div class="main-header">
                <p style="font-size:.85rem;font-weight:700;letter-spacing:2px;">
                    YOUR PERSONAL CARE COMPANION
                </p>
                <h1>CareBridge AI</h1>
                <p style="font-size:1.2rem;font-weight:600;">
                    Your health journey, made simpler.
                </p>
                <p>
                    Turn complex discharge summaries into clear care plans,
                    medicine guidance and easy-to-understand instructions.
                </p>
                <p style="font-size:.85rem;margin-top:1.5rem;">
                    ✦ English & Telugu &nbsp; ✦ Audio Guidance
                    &nbsp; ✦ Medicine Timetable
                </p>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.markdown("### Welcome to your care companion")
        st.markdown(
            '<p class="section-note">Upload a hospital discharge summary '
            'to create a simple, structured care plan.</p>',
            unsafe_allow_html=True,
        )

        feature_columns = st.columns(4)
        features = [
            ("💊", "Care Plan", "Understand your medicines and instructions"),
            ("🌐", "Two Languages", "English and Telugu guidance"),
            ("🔊", "Audio Guidance", "Listen to your care instructions"),
            ("📅", "Medicine Timetable", "View extracted medicine details"),
        ]

        for column, (symbol, heading, description) in zip(feature_columns, features):
            with column:
                st.markdown(
                    f"""
                    <div style="background:white;padding:1.1rem;border-radius:15px;
                    min-height:145px;border:1px solid #E2E8F0;
                    box-shadow:0 3px 12px rgba(16,42,67,.05);">
                        <div style="font-size:1.8rem;">{symbol}</div>
                        <b>{heading}</b>
                        <p style="font-size:.82rem;color:#627D98;margin-bottom:0;">
                            {description}
                        </p>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

        st.markdown("### Upload your discharge summary")
        uploaded_file = st.file_uploader(
            "Choose a PDF, TXT or JSON file",
            type=["txt", "pdf", "json"],
            key="summary_upload",
        )

        pasted_text = st.text_area(
            "Or paste discharge-summary text",
            height=150,
            placeholder="Paste the complete discharge summary here...",
            key="manual_summary_text",
        )

        entered_summary_id = st.text_input(
            "Summary ID (optional)",
            key="entered_summary_id",
        )

        if st.button("📋 Load dataset sample", key="btn_load_sample", width="stretch"):
            try:
                sample_id, sample_text = load_sample_text()
                if sample_text:
                    st.session_state["sample_text"] = sample_text
                    st.session_state["sample_id"] = sample_id or "sample"
                    st.success("Dataset sample loaded.")
                    st.rerun()
                else:
                    st.warning("No sample was found in data/summaries.jsonl.")
            except Exception as exc:
                st.error(f"Could not load sample: {exc}")

        if st.session_state.get("sample_text"):
            st.info(
                f"Loaded sample: {st.session_state.get('sample_id', 'sample')}"
            )

        st.markdown("---")

        if st.button(
            "✨ Extract My Care Plan",
            type="primary",
            key="btn_extract",
            width="stretch",
        ):
            source_text = ""
            source_name = ""

            try:
                if uploaded_file is not None:
                    source_name = uploaded_file.name
                    suffix = Path(uploaded_file.name).suffix.lower()

                    if suffix == ".pdf":
                        with st.spinner("Reading your discharge summary..."):
                            source_text = extract_text_from_pdf(uploaded_file)

                    elif suffix == ".json":
                        payload = json.loads(
                            uploaded_file.getvalue().decode("utf-8-sig")
                        )
                        if isinstance(payload, dict):
                            source_text = clean_text(payload.get("text"))
                            if not source_text:
                                raise ValueError(
                                    "The JSON file must contain a non-empty 'text' field."
                                )
                        else:
                            raise ValueError(
                                "The uploaded JSON must be an object with a 'text' field."
                            )

                    else:
                        source_text = uploaded_file.getvalue().decode(
                            "utf-8-sig", errors="replace"
                        )

                elif st.session_state.get("sample_text"):
                    source_text = st.session_state["sample_text"]
                    source_name = "dataset sample"
                    if not entered_summary_id:
                        entered_summary_id = st.session_state.get(
                            "sample_id", "sample"
                        )

                elif pasted_text.strip():
                    source_text = pasted_text.strip()
                    source_name = "pasted text"

                else:
                    raise ValueError(
                        "Upload a file, paste summary text or load a dataset sample first."
                    )

                if not source_text.strip():
                    raise ValueError(
                        "No readable text was extracted from the selected source."
                    )

                sid = entered_summary_id.strip() or (
                    f"HC-02-{datetime.now().strftime('%Y%m%d%H%M%S')}"
                )

                with st.spinner("Extracting your care-plan information..."):
                    extraction = extract_care_plan(sid, source_text)

                if not METADATA_EXTRACTOR_AVAILABLE:
                    raise RuntimeError(
                        f"Metadata extractor unavailable: {METADATA_EXTRACTOR_ERROR}"
                    )

                metadata = extract_metadata(source_text)
                st.session_state.patient_metadata = metadata

                care_plan, error = safe_get_care_plan(extraction)
                if error:
                    raise RuntimeError(error)

                patient_id = save_patient_care_plan(
                    patient_name=clean_text(metadata.get("patient_name")) or "Unknown",
                    age=metadata.get("age"),
                    sex=clean_text(metadata.get("sex")) or "",
                    hospital_name=clean_text(metadata.get("hospital_name")) or "",
                    care_plan=care_plan,
                )

                st.session_state.patient_id = patient_id
                st.session_state.care_plan_id = patient_id

                st.session_state.extracted_data = extraction
                st.session_state.summary_id = (
                    clean_text(extraction.get("summary_id")) or sid
                )
                st.session_state.plain_text = build_patient_text(care_plan)
                st.session_state.source_label = source_name

                reset_generated_outputs()

                st.session_state.current_page = "Choose language"

                if not as_list(care_plan.get("medicines")):
                    st.warning(
                        "No medicines were extracted. Review the original summary manually."
                    )

                st.success("Care plan extracted successfully!")
                st.rerun()

            except Exception as exc:
                st.error(f"Extraction failed: {exc}")

        st.markdown(
            """
            <p class="section-note" style="text-align:center;margin-top:1.5rem;">
                Your information should be reviewed by a qualified healthcare professional.
            </p>
            """,
            unsafe_allow_html=True,
        )

        return
        # PROFESSIONAL PORTALS
    
    if current_page == "Hospital Management":
        st.title("Hospital Registration Portal")
        st.write("Register your hospital for CareBridge verification.")

        with st.form("hospital_registration_form"):
            hospital_name = st.text_input("Hospital name")
            registration_number = st.text_input("Hospital registration number")
            address = st.text_area("Hospital address")
            contact_number = st.text_input("Contact number")
            email = st.text_input("Official email")
            password = st.text_input("Create password", type="password")

            registration_doc = st.file_uploader(
                "Hospital registration document",
                type=["pdf", "png", "jpg", "jpeg"],
                key="hospital_reg_doc"
            )
            certificate_doc = st.file_uploader(
                "Hospital certificate",
                type=["pdf", "png", "jpg", "jpeg"],
                key="hospital_cert_doc"
            )

            submitted = st.form_submit_button("Submit Hospital Registration")

        if submitted:
            if not all([hospital_name, registration_number, address,
                        contact_number, email, password,
                        registration_doc, certificate_doc]):
                st.error("Please complete all fields and upload both documents.")
            else:
                try:
                    hospital_id = register_hospital(
                        email, password, hospital_name,
                        registration_number, address, contact_number
                    )

                    store_verification_document(
                        "hospital", hospital_id,
                        "hospital_registration", registration_doc
                    )
                    store_verification_document(
                        "hospital", hospital_id,
                        "hospital_certificate", certificate_doc
                    )

                    st.success("Registration submitted for Admin verification.")

                except Exception as exc:
                    st.error(f"Registration failed: {exc}")

        if st.button("Back to portals", key="hospital_back"):
            st.session_state.current_page = "Landing"
            st.rerun()

        return


    
    if current_page == "Doctor / Clinician":
        st.title("Clinician Portal")

        tab1, tab2 = st.tabs(["Login", "New Registration"])

        with tab1:
            st.subheader("Approved Clinician Login")

            with st.form("clinician_login_form"):
                login_email = st.text_input("Official email")
                login_password = st.text_input(
                    "Password", type="password"
                )
                login_clicked = st.form_submit_button("Login")

            if login_clicked:
                clinician = authenticate_clinician(
                    login_email, login_password
                )

                if clinician:
                    st.session_state.clinician_user = clinician
                    st.session_state.current_page = "Clinician Dashboard"
                    st.rerun()
                else:
                    st.error(
                        "Login failed. Your account may be awaiting Admin approval."
                    )

        with tab2:
            st.subheader("Clinician Registration")

            with st.form("clinician_registration_form"):
                full_name = st.text_input("Full name")
                qualification = st.text_input("Qualification")
                registration_number = st.text_input(
                    "Medical registration number"
                )
                medical_council = st.text_input("State medical council")
                email = st.text_input("Official email")
                password = st.text_input(
                    "Create password", type="password"
                )

                qualification_doc = st.file_uploader(
                    "Qualification certificate",
                    type=["pdf", "png", "jpg", "jpeg"],
                    key="clinician_qualification"
                )
                registration_doc = st.file_uploader(
                    "Medical registration certificate",
                    type=["pdf", "png", "jpg", "jpeg"],
                    key="clinician_registration"
                )

                submitted = st.form_submit_button(
                    "Submit Clinician Registration"
                )

            if submitted:
                if not all([
                    full_name, qualification, registration_number,
                    medical_council, email, password,
                    qualification_doc, registration_doc
                ]):
                    st.error("Complete all fields and upload both documents.")
                else:
                    try:
                        clinician_id = register_clinician(
                            email, password, full_name, qualification,
                            registration_number, medical_council
                        )

                        store_verification_document(
                            "clinician", clinician_id,
                            "qualification_certificate", qualification_doc
                        )
                        store_verification_document(
                            "clinician", clinician_id,
                            "medical_registration_certificate", registration_doc
                        )

                        st.success(
                            "Registration submitted for Admin verification."
                        )
                    except Exception as exc:
                        st.error(f"Registration failed: {exc}")

        if st.button("Back to portals", key="clinician_back"):
            st.session_state.current_page = "Landing"
            st.rerun()

        return


    # CLINICIAN DASHBOARD
    if current_page == "Clinician Dashboard":
        clinician = st.session_state.get("clinician_user")

        if not clinician:
            st.warning("Please log in first.")
            st.session_state.current_page = "Doctor / Clinician"
            st.rerun()

        st.title("Clinician Dashboard")
        st.write(f"Welcome, Dr. {clinician['full_name']}")

        if st.button("Logout", key="clinician_logout"):
            st.session_state.pop("clinician_user", None)
            st.session_state.current_page = "Landing"
            st.rerun()

        st.markdown("---")
        st.subheader("My Assigned Cases")

        cases = get_assigned_cases(clinician["clinician_id"])

        if not cases:
            st.info("No cases have been assigned to you yet.")
        else:
            for case in cases:
                with st.expander(
                    f"Case #{case['care_plan_id']} — {case['patient_name']}"
                ):
                    st.write("Patient age:", case["age"])
                    st.write("Patient sex:", case["sex"])
                    st.write("Status:", case["status"])

                    try:
                        plan = json.loads(case["care_plan_json"])
                        st.json(plan)
                    except (ValueError, TypeError):
                        st.error("Could not read this care plan.")
                        continue

                    if case["status"] == "pending_clinician_review":
                        reviewed = st.checkbox(
                            "I have reviewed this care plan.",
                            key=f"reviewed_{case['care_plan_id']}"
                        )

                        if st.button(
                            "Approve Care Plan",
                            key=f"approve_{case['care_plan_id']}",
                            disabled=not reviewed
                        ):
                            try:
                                approve_care_plan(
                                    clinician["clinician_id"],
                                    case["care_plan_id"]
                                )
                                st.success("Care plan approved.")
                                st.rerun()
                            except Exception as exc:
                                st.error(f"Approval failed: {exc}")
                    elif case["status"] == "clinician_approved":
                        st.success("Clinician approved")
                    else:
                        st.info("This case is not awaiting review.")

        return


    if current_page == "Central Admin":
        # Keep your existing Central Admin code here.
        if current_page == "Central Admin":
        
                st.markdown("""
                <div style="background:linear-gradient(120deg,#102A43,#164E63);
                            padding:30px;bo    # CENTRAL ADMIN PORTALrder-radius:16px;color:white;margin-bottom:24px;">
                    <div style="font-size:13px;letter-spacing:2px;color:#99F6E4;">
                        CAREBRIDGE • ADMINISTRATION
                    </div>
                    <h1 style="color:white;margin:8px 0;">Verification Control Centre</h1>
                    <p style="color:#D8EAF0;margin:0;">
                        Manage institutional and professional verification securely.
                    </p>
                </div>
                """, unsafe_allow_html=True)
        
                if not st.session_state.get("admin_user_id"):
        
                    st.subheader("Administrator authentication")
        
                    with st.form("admin_login_form"):
                        email = st.text_input("Administrator email")
                        password = st.text_input("Password", type="password")
                        submitted = st.form_submit_button(
                            "Secure login",
                            type="primary",
                            use_container_width=True,
                        )
        
                    if submitted:
                        admin = authenticate_admin(email, password)
        
                        if admin:
                            st.session_state.admin_user_id = admin["user_id"]
                            st.session_state.admin_email = admin["email"]
                            st.rerun()
                        else:
                            st.error("Invalid administrator credentials.")
        
                    if st.button("Back to portals"):
                        st.session_state.current_page = "Landing"
                        st.rerun()
        
                    return
        
                admin_id = st.session_state.admin_user_id
        
                top1, top2 = st.columns([4, 1])
                with top1:
                    st.caption(f"Authenticated administrator: {st.session_state.admin_email}")
                with top2:
                    if st.button("Logout", use_container_width=True):
                        st.session_state.pop("admin_user_id", None)
                        st.session_state.pop("admin_email", None)
                        st.session_state.current_page = "Landing"
                        st.rerun()
        
                applications = get_pending_applications()
                hospitals = applications["hospitals"]
                clinicians = applications["clinicians"]
        
                st.markdown("### Verification overview")
        
                metric1, metric2, metric3 = st.columns(3)
        
                metric1.metric("Hospitals pending", len(hospitals))
                metric2.metric("Clinicians pending", len(clinicians))
                metric3.metric("Total applications", len(hospitals) + len(clinicians))
        
                if st.button("↻ Refresh applications"):
                    st.rerun()
        
                st.markdown("---")
                st.markdown("### Application review workspace")
        
                hospital_tab, clinician_tab = st.tabs([
                    "🏥 Hospitals",
                    "🩺 Clinicians",
                ])
        
                def render_applications(applicant_type, applicant_list):
        
                    if not applicant_list:
                        st.success("No pending applications in this category.")
                        return
        
                    for applicant in applicant_list:
        
                        applicant_id = (
                            applicant["hospital_id"]
                            if applicant_type == "hospital"
                            else applicant["clinician_id"]
                        )
        
                        applicant_name = (
                            applicant["hospital_name"]
                            if applicant_type == "hospital"
                            else applicant["full_name"]
                        )
        
                        with st.expander(
                            f"📋 {applicant_name}  |  Application #{applicant_id}",
                            expanded=False,
                        ):
        
                            st.markdown("#### Applicant information")
        
                            if applicant_type == "hospital":
                                st.write("**Hospital:**", applicant["hospital_name"])
                                st.write("**Registration number:**", applicant["registration_number"])
                                st.write("**Address:**", applicant["address"])
                                st.write("**Contact:**", applicant["contact_number"])
                            else:
                                st.write("**Clinician:**", applicant["full_name"])
                                st.write("**Qualification:**", applicant["qualification"])
                                st.write("**Medical registration number:**",
                                         applicant["medical_registration_number"])
                                st.write("**Medical council:**",
                                         applicant["state_medical_council"])
        
                            st.write("**Email:**", applicant["email"])
                            st.markdown("---")
        
                            st.markdown("#### Submitted verification documents")
        
                            documents = get_applicant_documents(
                                applicant_type,
                                applicant_id,
                                admin_id,
                            )
        
                            if not documents:
                                st.warning("No verification documents have been uploaded.")
                            else:
                                for document in documents:
        
                                    document_id = document["document_id"]
                                    filename = document["original_filename"]
                                    document_path = Path(document["storage_path"])
        
                                    st.markdown(f"**{filename}**")
                                    st.caption(
                                        f"Type: {document['document_type']}  |  "
                                        f"Uploaded: {document['uploaded_at']}"
                                    )
        
                                    status = document["review_status"]
        
                                    if status == "accepted":
                                        st.success("Document accepted")
                                    elif status == "rejected":
                                        st.error("Document rejected")
                                    else:
                                        st.warning("Awaiting document review")
        
                                    if document.get("review_notes"):
                                        st.caption(
                                            f"Previous review notes: {document['review_notes']}"
                                        )
        
                                    if document_path.is_file():
                                        file_bytes = document_path.read_bytes()
                                        extension = document_path.suffix.lower()
        
                                        st.download_button(
                                            "⬇ Download and inspect document",
                                            data=file_bytes,
                                            file_name=filename,
                                            key=f"admin_download_{document_id}",
                                            use_container_width=True,
                                        )
        
                                        if extension in (".png", ".jpg", ".jpeg"):
                                            st.image(
                                                file_bytes,
                                                caption=filename,
                                                use_container_width=True,
                                            )
        
                                        elif extension == ".pdf":
                                            encoded = base64.b64encode(
                                                file_bytes
                                            ).decode("utf-8")
        
                                            st.components.v1.html(
                                                f"""
                                                <iframe
                                                    src="data:application/pdf;base64,{encoded}"
                                                    width="100%"
                                                    height="500"
                                                    style="border:1px solid #CBD5E1;
                                                           border-radius:10px;">
                                                </iframe>
                                                """,
                                                height=520,
                                                scrolling=True,
                                            )
                                    else:
                                        st.error("Stored document file is missing.")
        
                                    if status == "pending":
                                        review_note = st.text_input(
                                            "Document review notes",
                                            key=f"document_note_{document_id}",
                                            placeholder="Enter verification observations",
                                        )
        
                                        accept_col, reject_col = st.columns(2)
        
                                        with accept_col:
                                            if st.button(
                                                "Accept document",
                                                key=f"accept_document_{document_id}",
                                                type="primary",
                                                use_container_width=True,
                                            ):
                                                try:
                                                    review_verification_document(
                                                        document_id,
                                                        admin_id,
                                                        "accepted",
                                                        review_note,
                                                    )
                                                    st.success("Document accepted.")
                                                    st.rerun()
                                                except Exception as exc:
                                                    st.error(str(exc))
        
                                        with reject_col:
                                            if st.button(
                                                "Reject document",
                                                key=f"reject_document_{document_id}",
                                                use_container_width=True,
                                            ):
                                                try:
                                                    if not review_note.strip():
                                                        raise ValueError(
                                                            "Provide a reason for rejection."
                                                        )
        
                                                    review_verification_document(
                                                        document_id,
                                                        admin_id,
                                                        "rejected",
                                                        review_note,
                                                    )
                                                    st.warning("Document rejected.")
                                                    st.rerun()
                                                except Exception as exc:
                                                    st.error(str(exc))
        
                                    st.markdown("---")
        
                            st.markdown("#### Final application decision")
        
                            application_note = st.text_area(
                                "Administrator verification notes",
                                key=f"application_note_{applicant_type}_{applicant_id}",
                                placeholder="Record the verification findings and decision reason.",
                            )
        
                            approve_col, reject_col = st.columns(2)
        
                            with approve_col:
                                if st.button(
                                    "Approve application",
                                    key=f"approve_{applicant_type}_{applicant_id}",
                                    type="primary",
                                    use_container_width=True,
                                ):
                                    try:
                                        review_application(
                                            admin_id,
                                            applicant_type,
                                            applicant_id,
                                            "approved",
                                            application_note,
                                        )
                                        st.success("Application approved.")
                                        st.rerun()
                                    except Exception as exc:
                                        st.error(str(exc))
        
                            with reject_col:
                                if st.button(
                                    "Reject application",
                                    key=f"reject_{applicant_type}_{applicant_id}",
                                    use_container_width=True,
                                ):
                                    try:
                                        if not application_note.strip():
                                            raise ValueError(
                                                "Enter a reason before rejecting."
                                            )
        
                                        review_application(
                                            admin_id,
                                            applicant_type,
                                            applicant_id,
                                            "rejected",
                                            application_note,
                                        )
                                        st.warning("Application rejected.")
                                        st.rerun()
                                    except Exception as exc:
                                        st.error(str(exc))
        
                with hospital_tab:
                    render_applications("hospital", hospitals)
        
                with clinician_tab:
                    render_applications("clinician", clinicians)
        
                st.markdown("---")
                st.caption(
                    "CareBridge Central Admin | All decisions are recorded "
                    "through the verification database and audit log."
                )
        
                return
        
        pass

    # All other pages require an extracted care plan
    # All patient care-plan pages require an extracted care plan
    if current_page in ["Choose language", "English", "Telugu", "Schedule"]:
        if not st.session_state.get("extracted_data"):
            st.session_state.current_page = "Home"
            st.warning("Please upload a discharge summary first.")
            st.rerun()
        
        result = st.session_state.extracted_data
        care_plan, error = safe_get_care_plan(result)

        if error:
            st.error(error)
            return

        st.caption(
            f"Summary ID: {st.session_state.summary_id}  |  "
            f"Source: {st.session_state.source_label or 'uploaded text'}"
        )

        metadata = st.session_state.get("patient_metadata", {})

        with st.expander("Patient Information — AI Extracted", expanded=True):
            st.info(
                "These details were extracted automatically. "
                "Please verify them against the original discharge summary."
            )
    st.error("DEBUG: PATIENT INFORMATION SECTION IS RUNNING")
    st.write(st.session_state.get("patient_metadata", "METADATA NOT FOUND"))
        # AI-extracted patient and hospital metadata
    metadata = st.session_state.get("patient_metadata", {})

    with st.expander("Patient Information — AI Extracted", expanded=True):
        st.info(
            "These details were extracted automatically. "
            "Please verify them against the original discharge summary."
        )

        metadata_labels = {
            "patient_name": "Patient Name",
            "age": "Age",
            "sex": "Sex",
            "uhid": "UHID",
            "ip_number": "IP Number",
            "hospital_name": "Hospital",
            "department": "Department",
            "doctor_name": "Consultant Doctor",
            "admission_date": "Admission Date",
            "discharge_date": "Discharge Date",
        }

        left, right = st.columns(2)
        fields = list(metadata_labels.items())

        for index, (key, label) in enumerate(fields):
            value = metadata.get(key)
            display_value = value if value else "Not available"

            with (left if index % 2 == 0 else right):
                st.markdown(f"**{label}**")
                st.write(display_value)

    # LANGUAGE SELECTION PAGE
    if current_page == "Choose language":
        st.markdown("## Choose your care-plan language")
        st.markdown(
            '<p class="section-note">Select the language that is easiest for you to understand.</p>',
            unsafe_allow_html=True,
        )

        left, right = st.columns(2)

        with left:
            st.markdown(
                """
                <div style="background:white;padding:2rem;border-radius:18px;
                border:1px solid #DCE7EF;text-align:center;min-height:190px;">
                    <div style="font-size:2.5rem;">🇬🇧</div>
                    <h3>English</h3>
                    <p style="color:#627D98;">Read your care plan in English.</p>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if st.button("Open English Care Plan", key="open_english", type="primary", width="stretch"):
                st.session_state.current_page = "English"
                st.rerun()

        with right:
            st.markdown(
                """
                <div style="background:white;padding:2rem;border-radius:18px;
                border:1px solid #DCE7EF;text-align:center;min-height:190px;">
                    <div style="font-size:2.5rem;">🌐</div>
                    <h3>తెలుగు</h3>
                    <p style="color:#627D98;">మీ కేర్ ప్లాన్‌ను తెలుగులో చదవండి.</p>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if st.button("తెలుగు కేర్ ప్లాన్ తెరవండి", key="open_telugu", type="primary", width="stretch"):
                st.session_state.current_page = "Telugu"
                st.rerun()

        st.markdown("---")
        if st.button("📅 View Medicine Timetable", key="open_schedule", width="stretch"):
            st.session_state.current_page = "Schedule"
            st.rerun()

        return
    



    if current_page == "Hospital Management":
        st.title("Hospital Management")
        st.info("Hospital registration and verification portal.")
        st.caption("Use the existing hospital registration workflow here.")
        return

    if current_page == "Doctor / Clinician":
        st.title("Clinical Professional Portal")
        st.info("Clinician registration and verification portal.")
        return

    if current_page == "Central Admin":
    
            st.markdown("""
            <div style="background:linear-gradient(120deg,#102A43,#164E63);
                        padding:30px;border-radius:16px;    # CENTRAL ADMIN PORTALrder-radius:16px;color:white;margin-bottom:24px;">
                <div style="font-size:13px;letter-spacing:2px;color:#99F6E4;">
                    CAREBRIDGE • ADMINISTRATION
                </div>
                <h1 style="color:white;margin:8px 0;">Verification Control Centre</h1>
                <p style="color:#D8EAF0;margin:0;">
                    Manage institutional and professional verification securely.
                </p>
            </div>
            """, unsafe_allow_html=True)
    
            if not st.session_state.get("admin_user_id"):
    
                st.subheader("Administrator authentication")
    
                with st.form("admin_login_form"):
                    email = st.text_input("Administrator email")
                    password = st.text_input("Password", type="password")
                    submitted = st.form_submit_button(
                        "Secure login",
                        type="primary",
                        use_container_width=True,
                    )
    
                if submitted:
                    admin = authenticate_admin(email, password)
    
                    if admin:
                        st.session_state.admin_user_id = admin["user_id"]
                        st.session_state.admin_email = admin["email"]
                        st.rerun()
                    else:
                        st.error("Invalid administrator credentials.")
    
                if st.button("Back to portals"):
                    st.session_state.current_page = "Landing"
                    st.rerun()
    
                return
    
            admin_id = st.session_state.admin_user_id
    
            top1, top2 = st.columns([4, 1])
            with top1:
                st.caption(f"Authenticated administrator: {st.session_state.admin_email}")
            with top2:
                if st.button("Logout", use_container_width=True):
                    st.session_state.pop("admin_user_id", None)
                    st.session_state.pop("admin_email", None)
                    st.session_state.current_page = "Landing"
                    st.rerun()
    
            applications = get_pending_applications()
            hospitals = applications["hospitals"]
            clinicians = applications["clinicians"]
    
            st.markdown("### Verification overview")
    
            metric1, metric2, metric3 = st.columns(3)
    
            metric1.metric("Hospitals pending", len(hospitals))
            metric2.metric("Clinicians pending", len(clinicians))
            metric3.metric("Total applications", len(hospitals) + len(clinicians))
    
            if st.button("↻ Refresh applications"):
                st.rerun()
    
            st.markdown("---")
            st.markdown("### Application review workspace")
    
            hospital_tab, clinician_tab = st.tabs([
                "🏥 Hospitals",
                "🩺 Clinicians",
            ])
    
            def render_applications(applicant_type, applicant_list):
    
                if not applicant_list:
                    st.success("No pending applications in this category.")
                    return
    
                for applicant in applicant_list:
    
                    applicant_id = (
                        applicant["hospital_id"]
                        if applicant_type == "hospital"
                        else applicant["clinician_id"]
                    )
    
                    applicant_name = (
                        applicant["hospital_name"]
                        if applicant_type == "hospital"
                        else applicant["full_name"]
                    )
    
                    with st.expander(
                        f"📋 {applicant_name}  |  Application #{applicant_id}",
                        expanded=False,
                    ):
    
                        st.markdown("#### Applicant information")
    
                        if applicant_type == "hospital":
                            st.write("**Hospital:**", applicant["hospital_name"])
                            st.write("**Registration number:**", applicant["registration_number"])
                            st.write("**Address:**", applicant["address"])
                            st.write("**Contact:**", applicant["contact_number"])
                        else:
                            st.write("**Clinician:**", applicant["full_name"])
                            st.write("**Qualification:**", applicant["qualification"])
                            st.write("**Medical registration number:**",
                                     applicant["medical_registration_number"])
                            st.write("**Medical council:**",
                                     applicant["state_medical_council"])
    
                        st.write("**Email:**", applicant["email"])
                        st.markdown("---")
    
                        st.markdown("#### Submitted verification documents")
    
                        documents = get_applicant_documents(
                            applicant_type,
                            applicant_id,
                            admin_id,
                        )
    
                        if not documents:
                            st.warning("No verification documents have been uploaded.")
                        else:
                            for document in documents:
    
                                document_id = document["document_id"]
                                filename = document["original_filename"]
                                document_path = Path(document["storage_path"])
    
                                st.markdown(f"**{filename}**")
                                st.caption(
                                    f"Type: {document['document_type']}  |  "
                                    f"Uploaded: {document['uploaded_at']}"
                                )
    
                                status = document["review_status"]
    
                                if status == "accepted":
                                    st.success("Document accepted")
                                elif status == "rejected":
                                    st.error("Document rejected")
                                else:
                                    st.warning("Awaiting document review")
    
                                if document.get("review_notes"):
                                    st.caption(
                                        f"Previous review notes: {document['review_notes']}"
                                    )
    
                                if document_path.is_file():
                                    file_bytes = document_path.read_bytes()
                                    extension = document_path.suffix.lower()
    
                                    st.download_button(
                                        "⬇ Download and inspect document",
                                        data=file_bytes,
                                        file_name=filename,
                                        key=f"admin_download_{document_id}",
                                        use_container_width=True,
                                    )
    
                                    if extension in (".png", ".jpg", ".jpeg"):
                                        st.image(
                                            file_bytes,
                                            caption=filename,
                                            use_container_width=True,
                                        )
    
                                    elif extension == ".pdf":
                                        encoded = base64.b64encode(
                                            file_bytes
                                        ).decode("utf-8")
    
                                        st.components.v1.html(
                                            f"""
                                            <iframe
                                                src="data:application/pdf;base64,{encoded}"
                                                width="100%"
                                                height="500"
                                                style="border:1px solid #CBD5E1;
                                                       border-radius:10px;">
                                            </iframe>
                                            """,
                                            height=520,
                                            scrolling=True,
                                        )
                                else:
                                    st.error("Stored document file is missing.")
    
                                if status == "pending":
                                    review_note = st.text_input(
                                        "Document review notes",
                                        key=f"document_note_{document_id}",
                                        placeholder="Enter verification observations",
                                    )
    
                                    accept_col, reject_col = st.columns(2)
    
                                    with accept_col:
                                        if st.button(
                                            "Accept document",
                                            key=f"accept_document_{document_id}",
                                            type="primary",
                                            use_container_width=True,
                                        ):
                                            try:
                                                review_verification_document(
                                                    document_id,
                                                    admin_id,
                                                    "accepted",
                                                    review_note,
                                                )
                                                st.success("Document accepted.")
                                                st.rerun()
                                            except Exception as exc:
                                                st.error(str(exc))
    
                                    with reject_col:
                                        if st.button(
                                            "Reject document",
                                            key=f"reject_document_{document_id}",
                                            use_container_width=True,
                                        ):
                                            try:
                                                if not review_note.strip():
                                                    raise ValueError(
                                                        "Provide a reason for rejection."
                                                    )
    
                                                review_verification_document(
                                                    document_id,
                                                    admin_id,
                                                    "rejected",
                                                    review_note,
                                                )
                                                st.warning("Document rejected.")
                                                st.rerun()
                                            except Exception as exc:
                                                st.error(str(exc))
    
                                st.markdown("---")
    
                        st.markdown("#### Final application decision")
    
                        application_note = st.text_area(
                            "Administrator verification notes",
                            key=f"application_note_{applicant_type}_{applicant_id}",
                            placeholder="Record the verification findings and decision reason.",
                        )
    
                        approve_col, reject_col = st.columns(2)
    
                        with approve_col:
                            if st.button(
                                "Approve application",
                                key=f"approve_{applicant_type}_{applicant_id}",
                                type="primary",
                                use_container_width=True,
                            ):
                                try:
                                    review_application(
                                        admin_id,
                                        applicant_type,
                                        applicant_id,
                                        "approved",
                                        application_note,
                                    )
                                    st.success("Application approved.")
                                    st.rerun()
                                except Exception as exc:
                                    st.error(str(exc))
    
                        with reject_col:
                            if st.button(
                                "Reject application",
                                key=f"reject_{applicant_type}_{applicant_id}",
                                use_container_width=True,
                            ):
                                try:
                                    if not application_note.strip():
                                        raise ValueError(
                                            "Enter a reason before rejecting."
                                        )
    
                                    review_application(
                                        admin_id,
                                        applicant_type,
                                        applicant_id,
                                        "rejected",
                                        application_note,
                                    )
                                    st.warning("Application rejected.")
                                    st.rerun()
                                except Exception as exc:
                                    st.error(str(exc))
    
            with hospital_tab:
                render_applications("hospital", hospitals)
    
            with clinician_tab:
                render_applications("clinician", clinicians)
    
            st.markdown("---")
            st.caption(
                "CareBridge Central Admin | All decisions are recorded "
                "through the verification database and audit log."
            )
    
            return
    


    # ENGLISH CARE PLAN PAGE
        # ENGLISH CARE PLAN PAGE
    
    # ENGLISH CARE PLAN PAGE
    if current_page == "English":
        approval = get_care_plan_status(
            st.session_state.get("care_plan_id")
        )

        fridge_approved = (
            approval is not None
            and approval.get("status") == "clinician_approved"
        )

        if approval is None:
            st.warning("Approval status: Care plan not found.")
        elif approval["status"] == "pending_clinician_review":
            st.warning("Status: Pending clinician review. Your care plan is waiting for an approved clinician.")
        elif approval["status"] == "clinician_approved":
            st.success(f"Status: Approved by {approval.get('clinician_name') or 'verified clinician'}.")
        elif approval["status"] == "rejected":
            st.error("Status: Care plan rejected.")
        else:
            st.info(f"Current status: {approval['status']}")

        st.markdown("## 💊 Your Care Plan")
        st.caption("English version")

        render_medicines(as_list(care_plan.get("medicines")))
        render_items("⛔ Medicines to stop", as_list(care_plan.get("stop_medicines")), "stop-card")
        render_items("🚨 Warning signs", as_list(care_plan.get("warning_signs")), "warning-card")
        render_items("🍽️ Food and diet", as_list(care_plan.get("diet")))
        render_items("🚶 Activity and rest", as_list(care_plan.get("activity")))
        render_items("🩹 Wound care", as_list(care_plan.get("wound_care")))
        render_items("📌 Other discharge advice", as_list(care_plan.get("other_advice")))
        render_items("📅 Follow-up visits", as_list(care_plan.get("follow_ups")), "visit-card")

        st.markdown("---")
        st.markdown("### 🔊 Listen to your care plan")

        show_audio_controls(
            st.session_state.plain_text,
            "en",
            "audio_en",
            "btn_audio_en",
            "dl_audio_en",
            f"{st.session_state.summary_id}_en.mp3",
        )

        st.markdown("### 🧾 Your Printable Medicine Fridge Sheet")

        if not fridge_approved:
            st.info("Fridge Sheet is locked until clinician approval.")

        if st.button(
            "📥 Generate English Fridge Sheet",
            key="english_fridge_generate",
            type="primary",
            width="stretch",
            disabled=not fridge_approved,
        ):
            try:
                st.session_state.fridge_pdf_en = generate_fridge_sheet(
                    care_plan,
                    st.session_state.summary_id,
                    language="en",
                )
                st.success("English Fridge Sheet is ready!")
            except Exception as exc:
                st.session_state.fridge_pdf_en = None
                st.error(f"Could not generate Fridge Sheet: {exc}")

        if fridge_approved and st.session_state.get("fridge_pdf_en"):
            st.download_button(
                "⬇ Download English Fridge Sheet PDF",
                data=st.session_state.fridge_pdf_en,
                file_name=f"{st.session_state.summary_id}_fridge_sheet_en.pdf",
                mime="application/pdf",
                key="download_fridge_en",
                width="stretch",
            )

        st.markdown("---")
        st.download_button(
            "⬇ Download Care Plan JSON",
            data=json.dumps(result, ensure_ascii=False, indent=2),
            file_name=f"{st.session_state.summary_id}_careplan.json",
            mime="application/json",
            key="download_careplan_json",
            width="stretch",
        )

    # TELUGU CARE PLAN PAGE
    elif current_page == "Telugu":
        approval = get_care_plan_status(
            st.session_state.get("care_plan_id")
        )

        fridge_approved = (
            approval is not None
            and approval.get("status") == "clinician_approved"
        )
        if approval is None:
            st.warning("Approval status: Care plan not found.")
        elif approval["status"] == "pending_clinician_review":
            st.warning(
                "Status: Pending clinician review. "
                "Your care plan is waiting for an approved clinician."
            )
        elif approval["status"] == "clinician_approved":
            st.success(
                f"Status: Approved by {approval.get('clinician_name') or 'verified clinician'}."
            )
        elif approval["status"] == "rejected":
            st.error("Status: Care plan rejected. Please contact the hospital.")
        else:
            st.info(f"Current status: {approval['status']}")

        if not fridge_approved:
            st.warning(
                "Fridge Sheet is locked until a verified clinician approves your care plan."
            )
        st.markdown("## తెలుగు కేర్ ప్లాన్")

        st.warning(
            "Translation uses an external service. Use synthetic hackathon data only. "
            "A fluent Telugu-speaking clinician must review the translation before patient use."
        )

        if st.button(
            "🌐 Translate Care Plan to Telugu",
            key="btn_translate_te",
            type="primary",
            width="stretch",
            disabled=not fridge_approved,

        ):
            with st.spinner("Translating your care plan..."):
                try:
                    st.session_state.telugu_text = translate_to_telugu(
                        st.session_state.plain_text,
                        care_plan,
                    )
                    st.session_state.audio_te = None
                    st.success("Telugu translation generated. Please review it.")
                except Exception as exc:
                    st.session_state.telugu_text = ""
                    st.error(f"Telugu translation unavailable: {exc}")

        telugu_text = st.session_state.get("telugu_text", "")

        if telugu_text:
            st.markdown("### మీ డిశ్చార్జ్ కేర్ ప్లాన్")
            render_telugu_cards(telugu_text)

            st.markdown("---")
            st.markdown("### 🔊 మీ కేర్ ప్లాన్ వినండి")

            show_audio_controls(
                telugu_text,
                "te",
                "audio_te",
                "btn_audio_te",
                "dl_audio_te",
                f"{st.session_state.summary_id}_te.mp3",
            )

            

            st.markdown(
                """
                <div style="background:linear-gradient(120deg,#E6FFFA,#FFFFFF);
                border:2px solid #0D9488;border-radius:18px;
                padding:22px;margin:22px 0;">
                    <div style="font-size:2.2rem;">🧾</div>
                    <h3 style="color:#102A43;margin-bottom:6px;">
                        మీ మందుల Fridge Sheet
                    </h3>
                    <p style="color:#627D98;margin-bottom:0;">
                        మీ మందులు మరియు సంరక్షణ సూచనలను PDF రూపంలో డౌన్‌లోడ్ చేసుకోండి.
                        ప్రింట్ తీసుకొని ఇంట్లో కనిపించే చోట ఉంచండి.
                    </p>
                </div>
                """,
                unsafe_allow_html=True,
            )

            if st.button(
                "📥 తెలుగు Fridge Sheet తయారు చేయండి",
                key="telugu_fridge_generate",
                type="primary",
                width="stretch",
            ):
                try:
                    st.session_state.fridge_pdf_te = generate_fridge_sheet(
                        care_plan,
                        st.session_state.summary_id,
                        language="te",
                        translated_text=telugu_text,
                    )
                    st.success("Telugu Fridge Sheet సిద్ధంగా ఉంది!")
                except Exception as exc:
                    st.session_state.fridge_pdf_te = None
                    st.error(f"Fridge Sheet తయారు కాలేదు: {exc}")

            if fridge_approved and st.session_state.get("fridge_pdf_te"):
                st.download_button(
                    "⬇ తెలుగు Fridge Sheet PDF డౌన్‌లోడ్ చేయండి",
                    data=st.session_state.fridge_pdf_te,
                    file_name=f"{st.session_state.summary_id}_fridge_sheet_te.pdf",
                    mime="application/pdf",
                    key="download_fridge_te",
                    width="stretch",
                )

        else:
            st.info(
                "Your Telugu care plan has not been generated yet. "
                "Select the translation button above."
            )

    # MEDICINE TIMETABLE PAGE
    elif current_page == "Schedule":
        approval = get_care_plan_status(
            st.session_state.get("care_plan_id")
        )

        fridge_approved = (
            approval is not None
            and approval.get("status") == "clinician_approved"
        )
        if approval is None:
            st.warning("Approval status: Care plan not found.")
        elif approval["status"] == "pending_clinician_review":
            st.warning(
                "Status: Pending clinician review. "
                "Your care plan is waiting for an approved clinician."
            )
        elif approval["status"] == "clinician_approved":
            st.success(
                f"Status: Approved by {approval.get('clinician_name') or 'verified clinician'}."
            )
        elif approval["status"] == "rejected":
            st.error("Status: Care plan rejected. Please contact the hospital.")
        else:
            st.info(f"Current status: {approval['status']}")

        if not fridge_approved:
            st.warning(
                "Fridge Sheet is locked until a verified clinician approves your care plan."
            )
        st.markdown("## 📅 Medicine Timetable")
        st.caption(
            "This timetable displays frequency and timing information found in the "
            "discharge summary. It does not invent clock times or change prescriptions."
        )

        schedule_rows = generate_timetable(
            as_list(care_plan.get("medicines"))
        )

        if schedule_rows:
            st.dataframe(
                schedule_rows,
                width="stretch",
                hide_index=True,
            )
        else:
            st.info(
                "No medicine entries were extracted. Review the original summary with a clinician."
            )

        st.markdown("---")
        st.markdown("### 🧾 Printable Fridge Sheet")

        if st.button(
            "Generate Fridge Sheet PDF",
            key="btn_generate_fridge_pdf",
            width="stretch",
            disabled=not fridge_approved,
        ):
            try:
                st.session_state.fridge_pdf = generate_fridge_sheet(
                    care_plan,
                    st.session_state.summary_id,
                )
                st.success("Fridge sheet generated. Review it before sharing.")
            except Exception as exc:
                st.session_state.fridge_pdf = None
                st.error(f"PDF generation failed: {exc}")

        if fridge_approved and st.session_state.get("fridge_pdf"):
            st.download_button(
                "⬇ Download Fridge Sheet PDF",
                data=st.session_state.fridge_pdf,
                file_name=f"{st.session_state.summary_id}_fridge_sheet.pdf",
                mime="application/pdf",
                key="download_fridge_pdf",
                width="stretch",
            )

        st.markdown("---")
        st.markdown("### ✔ Human Review Checklist")
        st.caption("Tick each item only after checking the original discharge summary.")

        checklist = [
            "Every medicine name matches the source summary.",
            "Every dose and unit matches the source summary.",
            "Frequency and duration have not been guessed.",
            "STOP medicines are separated from active medicines.",
            "Warning signs match the source summary.",
            "Diet, activity and wound-care advice match the source.",
            "Follow-up dates and purposes match the source.",
            "Telugu translation has been reviewed by a fluent speaker, if used.",
            "The fridge sheet contains no invented contact details.",
        ]

        for index, item in enumerate(checklist):
            st.checkbox(item, key=f"review_check_{index}")

    with st.expander("Debug: extracted data", expanded=False):
        st.json(result)


if __name__ == "__main__":
    main()


