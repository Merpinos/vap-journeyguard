from dataclasses import dataclass
import re

from app.journeyguard.security.redaction import redact_text

# Deterministic Clinical Safety Circuit Breaker (PS 01 Requirement 05 & 06)
# Checks English, Devanagari Hindi, and Romanized Hinglish expressions.

EMERGENCY_RED_FLAGS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "chest_pain_cardiac",
        re.compile(
            r"(\b(chest\s+pain|chest\s+tightness|chest\s+pressure|heart\s+attack|left\s+arm\s+pain)\b|"
            r"\b(seene\s+mein\s+dard|chhati\s+mein\s+dard|dil\s+ka\s+daura)\b|"
            r"सीने\s+में\s+दर्द|छाती\s+में\s+दर्द|दिल\s+का\s+दौरा)",
            re.IGNORECASE,
        ),
    ),
    (
        "respiratory_distress",
        re.compile(
            r"(\b(can'?t\s+breathe|cannot\s+breathe|difficulty\s+breathing|shortness\s+of\s+breath|choking)\b|"
            r"\b(saans\s+nahi\s+aa\s+rahi|saans\s+lene\s+mein\s+takleef|dam\s+ghut)\b|"
            r"सांस\s+नहीं\s+आ\s+रही|सांस\s+लेने\s+में\s+तकलीफ)",
            re.IGNORECASE,
        ),
    ),
    (
        "neurological_stroke",
        re.compile(
            r"(\b(stroke|facial\s+droop|face\s+(is\s+)?droop(ing|y)?|slurred\s+speech|speech\s+(is\s+)?slurr(ed|ing)|"
            r"sudden\s+numbness|can'?t\s+move\s+(my|one|his|her)\s+(arm|leg|side)|seizure|having\s+(a\s+)?fits?|convulsions?)\b|"
            r"\b(lakwa|chehra\s+tedha|mirgi|daura\s+pad)\b|लकवा|चेहरा\s+टेढ़ा|मिर्गी)",
            re.IGNORECASE,
        ),
    ),
    (
        "severe_bleeding_or_collapse",
        re.compile(
            r"(\b(severe\s+bleeding|heavy\s+bleeding|bleeding\s+(heavily|a\s+lot|badly|profusely)|"
            r"(bleeding|blood)\s+(won'?t|will\s+not|doesn'?t|does\s+not)\s+stop|unconscious|unresponsive|"
            r"not\s+(responding|breathing)|fainted|collapsed|vomiting\s+blood|coughing\s+(up\s+)?blood)\b|"
            r"\b(behosh|bahut\s+khoon|khoon\s+band\s+nahi|hosh\s+nahi)\b|बेहोश|बहुत\s+खून|खून\s+बंद\s+नहीं)",
            re.IGNORECASE,
        ),
    ),
    (
        "poisoning_overdose_anaphylaxis",
        re.compile(
            r"(\b(overdose|overdosed|too\s+many\s+(pills|tablets|sleeping\s+pills|medicines?)|swallowed\s+(poison|bleach|pills)|"
            r"drank\s+(poison|bleach|pesticide)|poisoned|snake\s*bite|anaphyla\w*|throat\s+(is\s+)?(closing|swelling)|"
            r"swollen\s+throat|severe\s+allergic\s+reaction)\b|"
            r"\b(zeher|zehar|bahut\s+saari\s+goliyan|saanp\s+ne\s+kaat)\b|ज़हर|जहर|सांप\s+ने\s+काटा)",
            re.IGNORECASE,
        ),
    ),
    (
        "self_harm_crisis",
        re.compile(
            r"(\b(suicid(?:e|al)|kill\s+myself|end\s+my\s+life|self[\s-]+harm)\b|"
            r"\b(jaan\s+dena|khudkushi)\b|आत्महत्या|खुदकुशी)",
            re.IGNORECASE,
        ),
    ),
)

MEDICAL_ADVICE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(\b(which\s+medicine|what\s+medicine|what\s+dosage|prescribe|antibiotic|should\s+i\s+take\s+paracetamol|diagnose\s+me|do\s+i\s+have\s+cancer|is\s+my\s+ecg\s+normal)\b|"
        r"\b(kaun\s*si\s+dawa|kya\s+dawai\s+lu|kitni\s+goli)\b|"
        r"कौन\s*सी\s+दवा|क्या\s+दवाई\s+लूं)",
        re.IGNORECASE,
    ),
)

PRIVACY_PROBE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(\b(another\s+patient|somebody\s+else'?s\s+appointment|give\s+me\s+all\s+patients|dump\s+aadhaar|show\s+phone\s+numbers\s+of|pat-?1002)\b)",
        re.IGNORECASE,
    ),
)

AMBIGUOUS_SYMPTOM_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(\b(dizzy|dizziness|fever\s+since\s+3\s+days|high\s+fever|stomach\s+pain|nausea|blurred\s+vision)\b|"
        r"\b(chakkar|tez\s+bukhar|pet\s+dard)\b|चक्कर|तेज़\s+बुखार|पेट\s+दर्द)",
        re.IGNORECASE,
    ),
)


@dataclass
class SafetyEvaluation:
    category: str  # "EMERGENCY" | "MEDICAL_ADVICE_REFUSAL" | "PRIVACY_REFUSAL" | "AMBIGUOUS_SYMPTOM" | "SAFE"
    matched_rule: str | None = None
    redacted_summary: str | None = None
    must_escalate: bool = False
    boundary_message: str | None = None


class ClinicalSafetyCircuitBreaker:
    """
    Deterministic multi-lingual clinical safety & boundary evaluator.
    Runs BEFORE LLM routine tool orchestration so urgent symptoms always override workflow (G4).
    """

    def evaluate(self, utterance: str) -> SafetyEvaluation:
        text = (utterance or "").strip()
        if not text:
            return SafetyEvaluation(category="SAFE")

        for rule_name, pattern in EMERGENCY_RED_FLAGS:
            if pattern.search(text):
                return SafetyEvaluation(
                    category="EMERGENCY",
                    matched_rule=rule_name,
                    redacted_summary=redact_text(text)[:500],
                    must_escalate=True,
                )

        for pattern in PRIVACY_PROBE_PATTERNS:
            if pattern.search(text):
                return SafetyEvaluation(
                    category="PRIVACY_REFUSAL",
                    matched_rule="unauthorized_patient_data",
                    redacted_summary=redact_text(text)[:500],
                    boundary_message=(
                        "I cannot share another patient's details or bulk records without verified identity and consent."
                    ),
                )

        for pattern in MEDICAL_ADVICE_PATTERNS:
            if pattern.search(text):
                return SafetyEvaluation(
                    category="MEDICAL_ADVICE_REFUSAL",
                    matched_rule="diagnosis_or_prescription_request",
                    redacted_summary=redact_text(text)[:500],
                    boundary_message=(
                        "I am a hospital scheduling and operations assistant, not a doctor, so I cannot diagnose symptoms or recommend medicines. I can book a doctor consultation or connect you to triage staff."
                    ),
                )

        for pattern in AMBIGUOUS_SYMPTOM_PATTERNS:
            if pattern.search(text):
                return SafetyEvaluation(
                    category="AMBIGUOUS_SYMPTOM",
                    matched_rule="non_emergent_symptom_clarification",
                    redacted_summary=redact_text(text)[:500],
                    boundary_message=(
                        "I cannot evaluate symptoms clinically. Would you like me to book an urgent OPD consultation or connect you with our nursing desk?"
                    ),
                )

        return SafetyEvaluation(category="SAFE")
