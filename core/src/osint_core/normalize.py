"""Conservative, deterministic normalization of structured records."""

from datetime import date, datetime, timezone
import re
import unicodedata


ENTITY_TYPES = {
    "person": "person", "personne": "person", "individual": "person",
    "organization": "organization", "organisation": "organization", "company": "organization",
    "account": "account", "compte": "account", "object": "object", "objet": "object",
    "place": "place", "lieu": "place", "contract": "contract",
}
EVENT_TYPES = {
    "signature": "contract_signature", "contract_signature": "contract_signature",
    "meeting": "meeting", "réunion": "meeting", "payment": "payment",
    "paiement": "payment", "transfer": "transfer",
}
DATE_ONLY = re.compile(r"\d{4}-\d{2}-\d{2}")
TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})")


def token(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("expected non-empty text")
    return unicodedata.normalize("NFC", value.strip())


def identifier(scheme: str, value: str) -> str:
    value = token(value)
    if scheme == "email" and "@" in value:
        local, domain = value.rsplit("@", 1)
        return f"{local}@{domain.casefold()}"
    if scheme == "domain":
        return value.rstrip(".").casefold()
    if scheme == "registration_number":
        return value.casefold()
    return value


def instant(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("expected an ISO 8601 date or timestamp")
    if DATE_ONLY.fullmatch(value):
        return date.fromisoformat(value).isoformat()
    if not TIMESTAMP.fullmatch(value):
        raise ValueError("expected ISO 8601 timestamp with seconds and an explicit offset")
    parsed = datetime.fromisoformat(value)
    return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds")


def normalize_record(record: dict, *, structured: bool) -> dict:
    result = record.copy()
    kind = result.get("record")
    date_fields = {
        "source": ("collected_at",), "event": ("starts_at", "ends_at"),
        "assertion": ("valid_from", "valid_to"),
    }
    for field in date_fields.get(kind, ()):
        if result.get(field) is not None:
            result[field] = instant(result[field])
    if kind == "identifier":
        result["scheme"] = token(result.get("scheme")).casefold()
        value = result.get("value")
        if not isinstance(value, (str, int)) or isinstance(value, bool):
            raise ValueError("identifier value must be text or an integer")
        if structured or "normalized_value" not in result:
            result["normalized_value"] = identifier(result["scheme"], str(value))
        else:
            token(result["normalized_value"])
    if kind == "assertion":
        polarity = result.get("polarity", 1)
        if type(polarity) is not int or polarity not in (-1, 1):
            raise ValueError("polarity must be 1 or -1")
        if structured:
            result["predicate"] = token(result.get("predicate")).upper()
            result["review_status"] = "unreviewed"
    if structured and kind in ("entity", "event"):
        field = f"{kind}_type"
        vocabulary = ENTITY_TYPES if kind == "entity" else EVENT_TYPES
        hint = result.get(field) or result.get("category")
        result[field] = vocabulary.get(token(hint).casefold(), "unknown") if hint else "unknown"
    return result
