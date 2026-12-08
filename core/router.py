"""Language detection and model/task routing (Stage 2)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

Language = Literal["english", "hindi", "hinglish"]
TaskType = Literal["general", "code"]
CodingMode = Literal["write", "explain", "debug"]

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")

_HINGLISH_WORDS = {
    "aap",
    "accha",
    "aur",
    "banao",
    "bata",
    "batao",
    "bhai",
    "bhi",
    "chahiye",
    "dikhao",
    "ek",
    "galti",
    "haan",
    "hai",
    "hain",
    "hoon",
    "hum",
    "hun",
    "ka",
    "kab",
    "kahan",
    "kaisa",
    "kaise",
    "kaisi",
    "kar",
    "karna",
    "karo",
    "kaun",
    "ke",
    "kholo",
    "ki",
    "kitna",
    "ko",
    "kya",
    "kyu",
    "kyun",
    "likho",
    "mein",
    "mera",
    "mere",
    "meri",
    "mujhe",
    "nahi",
    "pe",
    "raha",
    "rahe",
    "rahi",
    "sahi",
    "samjha",
    "samjhao",
    "sikhao",
    "theek",
    "toh",
    "tum",
    "wala",
    "wale",
    "wali",
    "yaar",
    "ye",
    "yeh",
}

_WORD_RE = re.compile(r"[a-zA-Z]+")

_DEBUG_RE = re.compile(
    r"\b("
    r"fix|debug|error|bug|exception|traceback|syntaxerror|typeerror|valueerror|"
    r"nameerror|indentationerror|broken|crash|failing|galti|theek karo|sahi karo"
    r")\b|not working|doesn't work|does not work",
    re.IGNORECASE,
)

_EXPLAIN_PHRASE_RE = re.compile(
    r"\b("
    r"explain (this|the|following) code|what does (this|the) code|"
    r"how does (this|the) code|code samjhao|ye code|yeh code"
    r")\b",
    re.IGNORECASE,
)

_CODE_SYNTAX_RE = re.compile(
    r"(`|=>|\b(def|class|import|from|return|print\(|console\.log|for\s+\w+\s+in|while\s+)|[{};])"
)

_WRITE_VERB_RE = re.compile(
    r"\b(write|create|generate|implement|build|make|code|likho|banao|give|do)\b",
    re.IGNORECASE,
)

_CODE_NOUN_RE = re.compile(
    r"\b("
    r"program|function|script|class|code|algorithm|snippet|query|regex|"
    r"python|javascript|typescript|java|c\+\+|cpp|rust|golang|sql|html|css|bash|powershell"
    r")\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RouteDecision:
    """Routing result containing detected language, task type, and target model."""

    language: Language
    task_type: TaskType
    coding_mode: CodingMode | None
    model: str


def detect_language(text: str) -> Language:
    """Detect whether the user input is English, Hindi (Devanagari), or Hinglish."""
    if _DEVANAGARI_RE.search(text):
        return "hindi"

    words = {w.lower() for w in _WORD_RE.findall(text)}
    if words & _HINGLISH_WORDS:
        return "hinglish"

    return "english"


def detect_coding_mode(text: str) -> CodingMode | None:
    """Classify coding requests into write, explain, debug, or None for general chat."""
    if _DEBUG_RE.search(text):
        return "debug"

    if _EXPLAIN_PHRASE_RE.search(text):
        return "explain"

    if re.search(r"\bexplain\b", text, re.IGNORECASE) and _CODE_SYNTAX_RE.search(text):
        return "explain"

    if _WRITE_VERB_RE.search(text) and _CODE_NOUN_RE.search(text):
        return "write"

    return None


def route_request(
    text: str,
    general_model: str = "llama3.2:3b",
    coding_model: str = "qwen2.5-coder:3b",
) -> RouteDecision:
    """Route a user prompt to the appropriate model and language instructions."""
    language = detect_language(text)
    coding_mode = detect_coding_mode(text)

    if coding_mode is not None:
        return RouteDecision(
            language=language,
            task_type="code",
            coding_mode=coding_mode,
            model=coding_model,
        )

    return RouteDecision(
        language=language,
        task_type="general",
        coding_mode=None,
        model=general_model,
    )
