"""Context-aware conversational option resolution, natural questions, and friendly error formatting.

Phase 2D.1: Reusable, deterministic, DOM-grounded resolution across English,
Hindi, and Kannada without LLMs or naive substring matching.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Mapping, Sequence

from app.i18n import localized_field_label, localized_option_label, normalize_language, t


@dataclass(frozen=True)
class OptionResolution:
    matched_value: str | None = None
    matched_label: str | None = None
    ambiguous_labels: tuple[str, ...] = ()
    error_reason: str | None = None


_ORDINALS = {
    "1": 0, "1st": 0, "first": 0, "one": 0, "पहला": 0, "ಮೊದಲ": 0,
    "2": 1, "2nd": 1, "second": 1, "two": 1, "दूसरा": 1, "ಎರಡನೇ": 1,
    "3": 2, "3rd": 2, "third": 2, "three": 2, "तीसरा": 2, "ಮೂರನೇ": 2,
    "4": 3, "4th": 3, "fourth": 3, "four": 3,
    "5": 4, "5th": 4, "fifth": 4, "five": 4,
    "last": -1,
}

# Semantic canonical token -> whole-word / multilingual aliases
_OPTION_ALIASES: dict[str, tuple[str, ...]] = {
    "female": (
        "female", "woman", "girl", "lady", "f",
        "महिला", "स्त्री", "लड़की", "ಮಹಿಳೆ", "ಹೆಣ್ಣು",
    ),
    "male": (
        "male", "man", "boy", "gentleman", "m",
        "पुरुष", "लड़का", "आदमी", "ಪುರುಷ", "ಗಂಡು",
    ),
    "third gender": (
        "third gender", "transgender", "non binary", "non-binary",
        "तृतीय लिंग", "तೃತೀಯ ಲಿಂಗ", "ತೃತೀಯ ಲಿಂಗ",
    ),
    "yes": ("yes", "yeah", "yep", "yup", "haan", "ha", "हां", "हाँ", "ಹೌದು"),
    "no": ("no", "nope", "nah", "nahi", "nahin", "none", "नहीं", "ಇಲ್ಲ"),
    "general": ("general", "gen", "unreserved", "सामान्य", "ಸಾಮಾನ್ಯ"),
    "obc": (
        "obc", "other backward", "other backward class", "other backward classes",
        "iiib", "3b", "3a", "2a", "2b", "ओबीसी", "ಒಬಿಸಿ",
    ),
    "passed with distinction": ("distinction", "passed with distinction"),
    "passed": ("pass", "passed", "first class", "second class"),
    "sc": ("sc", "scheduled caste", "अनुसूचित जाति", "ಪರಿಶಿಷ್ಟ ಜಾತಿ"),
    "st": ("st", "scheduled tribe", "अनुसूचित जनजाति", "ಪರಿಶಿಷ್ಟ ಪಂಗಡ"),
    "ews": ("ews", "economically weaker"),
    "unmarried": ("unmarried", "single", "अविवाहित", "ಅವಿವಾಹಿತ"),
    "married": ("married", "विवाहित", "ವಿವಾಹಿತ"),
    "science": ("science", "pcm", "pcb", "विज्ञान", "ವಿಜ್ಞಾನ"),
    "commerce": ("commerce", "वाणिज्य", "ವಾಣಿಜ್ಯ"),
    "arts": ("arts", "humanities", "कला", "ಕಲೆ"),
    "fresh": ("fresh", "new", "नया", "ಹೊಸ"),
    "renewal": ("renewal", "renew", "नवीनीकरण", "ನವೀಕರಣ"),
    "regular": ("regular", "full time", "full-time"),
    "distance": ("distance", "correspondence"),
    "day scholar": ("day scholar", "dayscholar", "home"),
    "hosteller": ("hosteller", "hostel", "hosteler"),
}


def clean_field_label(label: str) -> str:
    cleaned = re.sub(r"\*", "", label or "")
    cleaned = re.sub(r"\((?:optional|demo|fictional demo|if applicable)\)", "", cleaned, flags=re.IGNORECASE)
    return " ".join(cleaned.split()).strip()


def filter_selectable_options(options: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for opt in options:
        if opt.get("disabled"):
            continue
        val = str(opt.get("value") or "").strip()
        lbl = str(opt.get("label") or val).strip()
        if not val or lbl.startswith("--") or "prefer not" in lbl.casefold():
            continue
        out.append({"value": val, "label": lbl})
    return out


def _normalize_phrase(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s\u0900-\u097f\u0c80-\u0cff/\-]", " ", text.casefold()).split())


def _contains_whole_alias(norm_text: str, alias: str) -> bool:
    norm_alias = _normalize_phrase(alias)
    if not norm_alias:
        return False
    # For ASCII words use strict \b boundaries so "female" NEVER matches "male"
    if re.fullmatch(r"[a-z0-9\s\-/]+", norm_alias):
        return re.search(rf"(?<![a-z0-9]){re.escape(norm_alias)}(?![a-z0-9])", norm_text) is not None
    return norm_alias in norm_text.split() or norm_alias == norm_text


def resolve_dropdown_option(
    answer: str,
    options: Sequence[Mapping[str, Any]],
) -> OptionResolution:
    """
    Resolve a user's spoken/typed answer against live DOM dropdown options.
    Never uses naive substring matching (e.g. 'female' never matches 'male').
    """
    selectable = filter_selectable_options(options)
    if not selectable:
        return OptionResolution(error_reason="no_selectable_options")

    raw = str(answer or "").strip()
    norm = _normalize_phrase(raw)
    if not norm:
        return OptionResolution(error_reason="empty")

    # 1. Exact value or exact label match
    for opt in selectable:
        if _normalize_phrase(opt["value"]) == norm or _normalize_phrase(opt["label"]) == norm:
            return OptionResolution(matched_value=opt["value"], matched_label=opt["label"])

    # 2. Negation check (e.g. "not male", "no disability", "don't have")
    neg_match = re.search(r"\b(?:not|no|never|don't|do not|is not|isn't)\s+([a-z0-9\s]+)", norm)
    if neg_match:
        neg_target = neg_match.group(1).strip()
        if any(opt["value"].casefold() == "no" for opt in selectable) and any(
            w in neg_target for w in ("disability", "scholarship", "received", "have", "applicable")
        ):
            no_opt = next(opt for opt in selectable if opt["value"].casefold() == "no")
            return OptionResolution(matched_value=no_opt["value"], matched_label=no_opt["label"])
        excluded = [
            opt for opt in selectable
            if _contains_whole_alias(neg_target, opt["value"]) or _contains_whole_alias(neg_target, opt["label"])
        ]
        if excluded:
            remaining = [opt for opt in selectable if opt not in excluded]
            if len(remaining) == 1:
                return OptionResolution(matched_value=remaining[0]["value"], matched_label=remaining[0]["label"])
            return OptionResolution(
                ambiguous_labels=tuple(o["label"] for o in remaining),
                error_reason="ambiguous_after_negation",
            )

    # 3. Ordinal selection ("the second option", "2nd", "option 2")
    ord_match = re.search(
        r"(?:the\s+)?\b(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|last|पहला|दूसरा|तीसरा|ಮೊದಲ|ಎರಡನೇ|ಮೂರನೇ)\b(?:\s+(?:option|one|choice))?|\boption\s+([1-5])\b",
        norm,
    )
    if ord_match:
        token = ord_match.group(1) or ord_match.group(2)
        idx = _ORDINALS.get(token)
        if idx is not None:
            if idx == -1:
                chosen = selectable[-1]
                return OptionResolution(matched_value=chosen["value"], matched_label=chosen["label"])
            if 0 <= idx < len(selectable):
                chosen = selectable[idx]
                return OptionResolution(matched_value=chosen["value"], matched_label=chosen["label"])
            return OptionResolution(error_reason="ordinal_out_of_range")

    # 4. Semantic & multilingual alias matching against actual available options
    _DOMAIN_EQUIV: dict[str, tuple[str, ...]] = {
        "obc": ("2a", "2b", "3a", "3b", "cat 2a", "cat 2b", "other backward class", "backward class", "bc", "ebc"),
        "sc": ("scheduled caste",),
        "st": ("scheduled tribe",),
        "general": ("gm", "unreserved", "ur", "open"),
        "pass": ("passed", "first class", "second class", "qualified"),
        "passed": ("pass", "first class", "second class", "qualified"),
        "state board": ("secondary education examination board", "state board of secondary", "school examination and assessment board", "sslc", "puc", "hsc"),
        "cbse": ("central board of secondary education",),
        "icse": ("council for the indian school certificate", "isc"),
        "undergraduate": ("b tech", "btech", "b e", "be", "bachelor of technology", "bachelor of engineering", "b sc", "bsc", "b com", "bcom", "b a", "ba", "ug"),
        "postgraduate": ("m tech", "mtech", "m sc", "msc", "mba", "mca", "master of", "pg"),
        "karnataka": ("ka", "kar"),
        "maharashtra": ("mh", "mah"),
        "tamil nadu": ("tn",),
        "kerala": ("kl",),
        "delhi nct": ("dl", "delhi", "new delhi"),
        "andhra pradesh": ("ap",),
        "telangana": ("ts", "tg"),
        "uttar pradesh": ("up",),
        "madhya pradesh": ("mp",),
        "west bengal": ("wb",),
        "rajasthan": ("rj",),
        "gujarat": ("gj",),
        "bihar": ("br",),
        "odisha": ("or", "od"),
        "punjab": ("pb",),
        "haryana": ("hr",),
        "1": ("1st year", "ist year", "first year", "year 1"),
        "2": ("2nd year", "iind year", "second year", "year 2"),
        "3": ("3rd year", "iiird year", "third year", "year 3"),
        "4": ("4th year", "ivth year", "fourth year", "year 4"),
    }
    matched_options: list[dict[str, str]] = []
    for opt in selectable:
        opt_val_norm = _normalize_phrase(opt["value"])
        opt_lbl_norm = _normalize_phrase(opt["label"])
        aliases = set(_OPTION_ALIASES.get(opt_val_norm, ())) | set(_OPTION_ALIASES.get(opt_lbl_norm, ()))
        aliases |= set(_DOMAIN_EQUIV.get(opt_val_norm, ())) | set(_DOMAIN_EQUIV.get(opt_lbl_norm, ()))
        aliases.add(opt_val_norm)
        aliases.add(opt_lbl_norm)

        # Check semester numeric match e.g. "5" / "fifth" -> "Semester 5 / Year 3"
        if sem_m := re.search(r"\bsemester\s+(\d+)\b", opt_lbl_norm):
            sem_num = sem_m.group(1)
            aliases.add(sem_num)
            aliases.add(f"semester {sem_num}")

        if any(_contains_whole_alias(norm, al) for al in aliases):
            matched_options.append(opt)

    if len(matched_options) == 1:
        return OptionResolution(
            matched_value=matched_options[0]["value"],
            matched_label=matched_options[0]["label"],
        )
    if len(matched_options) > 1:
        return OptionResolution(
            ambiguous_labels=tuple(o["label"] for o in matched_options),
            error_reason="ambiguous",
        )

    # 5. High-confidence token similarity ranking (only when unambiguous)
    _STOP = {"the", "of", "and", "in", "for", "to", "a", "an", "select", "option"}
    q_tokens = {t for t in norm.split() if t and t not in _STOP}
    if q_tokens:
        scored: list[tuple[float, dict[str, str]]] = []
        for opt in selectable:
            o_tokens = {
                t
                for t in (_normalize_phrase(opt["label"]) + " " + _normalize_phrase(opt["value"])).split()
                if t and t not in _STOP
            }
            if not o_tokens:
                continue
            inter = len(q_tokens & o_tokens)
            if inter == 0:
                continue
            score = inter / max(len(q_tokens), len(o_tokens))
            if score >= 0.65:
                scored.append((score, opt))
        if scored:
            scored.sort(key=lambda x: x[0], reverse=True)
            if len(scored) == 1 or (scored[0][0] - scored[1][0] >= 0.25):
                best = scored[0][1]
                return OptionResolution(matched_value=best["value"], matched_label=best["label"])
            if len(scored) > 1 and (scored[0][0] - scored[1][0] < 0.25):
                return OptionResolution(
                    ambiguous_labels=tuple(o["label"] for _, o in scored[:4]),
                    error_reason="ambiguous",
                )

    return OptionResolution(error_reason="no_match")


def _join_options_naturally(labels: Sequence[str]) -> str:
    items = [l for l in labels if l]
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} or {items[1]}"
    return ", ".join(items[:-1]) + f" or {items[-1]}"


def format_natural_question(
    *,
    field_key: str,
    label: str,
    field_type: str,
    options: Sequence[str] = (),
    language: str = "en",
) -> str:
    """Convert a DOM field into a friendly conversational question."""
    lang = normalize_language(language)
    key_low = field_key.strip().casefold()
    clean_lbl = clean_field_label(label)
    opt_list = [o for o in options if o and not o.startswith("--")]

    if lang in {"hi", "kn"}:
        loc_lbl = localized_field_label(field_key, lang, fallback_label=clean_lbl)
        if 2 <= len(opt_list) <= 6:
            loc_opts = [localized_option_label(o, lang) for o in opt_list]
            return t("ask_question_options", lang, label=loc_lbl, options=", ".join(loc_opts))
        return t("ask_question", lang, label=loc_lbl)

    prompts = {
        "gender": "Could you please tell me your gender?",
        "fatheroccupation": "What does your father do for a living?",
        "motheroccupation": "What does your mother do for a living?",
        "annualfamilyincome": "What is your family's total annual income in rupees?",
        "totalannualfamilyincome": "What is your family's total annual income in rupees?",
        "familymemberscount": "How many members are there in your family?",
        "earningmemberscount": "How many earning members are in your family?",
        "commpincode": "Could you tell me your area's six-digit PIN code?",
        "permpincode": "Could you tell me your permanent address six-digit PIN code?",
        "currentsemester": "Which semester are you currently studying in?",
        "disabilitystatus": "Do you have a disability that needs to be declared in this application?",
        "disabilitypercentage": "What is your disability percentage?",
        "category": "Which category do you belong to?",
        "castecommunity": "Could you please tell me your caste or community?",
        "dateofbirth": "What is your date of birth?",
        "contactmobile": "What is your 10-digit mobile number?",
        "contactemail": "What is your email address?",
        "reasonforapplying": "Briefly, why are you applying for this scholarship?",
    }

    base = prompts.get(key_low) or f"Could you please tell me your {clean_lbl.lower()}?"
    if 2 <= len(opt_list) <= 6:
        return f"{base} You can choose {_join_options_naturally(opt_list)}."
    return base


def format_field_acknowledgement(
    *,
    label: str,
    value: Any,
    field_key: str = "",
    language: str = "en",
) -> str:
    """Generate a concise, friendly confirmation after Playwright verifies the update."""
    lang = normalize_language(language)
    clean_lbl = clean_field_label(label).lower()
    key_low = field_key.strip().casefold()
    val_str = str(value).strip()
    if "income" in key_low and val_str.isdigit():
        val_str = f"₹{int(val_str):,}"
    if lang in {"hi", "kn"}:
        loc_lbl = localized_field_label(field_key, lang, fallback_label=clean_lbl)
        loc_val = localized_option_label(val_str, lang)
        return t("ack_value", lang, label=loc_lbl, value=loc_val)
    if "income" in key_low and val_str.startswith("₹"):
        return f"I've entered your {clean_lbl} as {val_str}."
    return f"Got it, I've updated your {clean_lbl} to {val_str}."


def format_friendly_validation_error(
    raw_message: str,
    *,
    field_key: str = "",
    options: Sequence[str] = (),
    language: str = "en",
) -> str:
    lang = normalize_language(language)
    if lang in {"hi", "kn"}:
        loc_lbl = localized_field_label(field_key, lang, fallback_label=field_key)
        opt_list = [o for o in options if o and not o.startswith("--")]
        if ("unsupported" in raw_message.lower() or "option" in raw_message.lower()) and 2 <= len(opt_list) <= 6:
            loc_opts = [localized_option_label(o, lang) for o in opt_list]
            return t("ask_question_options", lang, label=loc_lbl, options=", ".join(loc_opts))
        hint = "कृपया सही मान दोबारा बताएं।" if lang == "hi" else "ದಯವಿಟ್ಟು ಸರಿಯಾದ ಮೌಲ್ಯವನ್ನು ಮತ್ತೆ ತಿಳಿಸಿ."
        return t("validation_error", lang, label=loc_lbl, hint=hint)
    low = f"{field_key} {raw_message}".casefold()
    if "pin" in low and ("6-digit" in low or "six" in low or "pincode" in low):
        return "The PIN code needs to contain six digits. Could you please tell me the correct PIN code?"
    if "mobile" in low:
        return "Please share a valid 10-digit mobile number starting with 6 to 9."
    if "email" in low:
        return "Please share a valid email address, such as name@example.com."
    if "earning" in low:
        return "The number of earning members cannot be greater than your total family members."
    if "unsupported" in low or "option" in low:
        opt_list = [o for o in options if o and not o.startswith("--")]
        if 2 <= len(opt_list) <= 6:
            return f"I couldn't match that option. Could you please choose {_join_options_naturally(opt_list)}?"
    cleaned = re.sub(r"(?i)^validation\s+required\s*:\s*", "", raw_message).strip()
    return cleaned or "Please check that value and try again."
