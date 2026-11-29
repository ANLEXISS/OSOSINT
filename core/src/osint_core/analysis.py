"""Explainable, read-only comparisons scoped to one case."""

from collections import defaultdict
from itertools import combinations

from .normalize import instant


def temporal_overlap(left: dict, right: dict) -> bool | None:
    """Compare UTC intervals, using inclusive calendar days for date-only bounds."""
    def bound(item, field, end):
        value = item.get(field)
        if value is None:
            return None
        try:
            value = instant(value)
        except (ValueError, OverflowError):
            return None
        if len(value) == 10:
            return value + ("T23:59:59.999999+00:00" if end else "T00:00:00.000000+00:00")
        return value

    a_start, a_end = bound(left, "valid_from", False), bound(left, "valid_to", True)
    b_start, b_end = bound(right, "valid_from", False), bound(right, "valid_to", True)
    if (a_end and b_start and a_end < b_start) or (b_end and a_start and b_end < a_start):
        return False
    return True if all((a_start, a_end, b_start, b_end)) else None


def analyze(conn, case_id: int) -> dict:
    if not conn.execute("SELECT 1 FROM cases WHERE id=?", (case_id,)).fetchone():
        raise ValueError(f"case {case_id} does not exist")
    identifiers = defaultdict(dict)
    for row in conn.execute(
        """SELECT e.entity_key, i.id, i.scheme, i.normalized_value
           FROM identifiers i JOIN entities e ON e.id=i.entity_id
           WHERE e.case_id=? ORDER BY i.id""", (case_id,),
    ):
        if row["normalized_value"]:
            group = identifiers[row["scheme"], row["normalized_value"]]
            group.setdefault(row["entity_key"], []).append(row["id"])
    candidates = [
        {"scheme": scheme, "normalized_value": value, "entities": entities}
        for (scheme, value), entities in identifiers.items() if len(entities) > 1
    ]
    groups = defaultdict(list)
    for row in conn.execute(
        """SELECT a.*, s.source_key, s.uri, s.sha256 FROM assertions a
           JOIN sources s ON s.id=a.source_id AND s.case_id=a.case_id
           WHERE a.case_id=? AND a.layer='evidence' ORDER BY a.id""", (case_id,),
    ):
        key = tuple(row[field] for field in (
            "subject_kind", "subject_id", "predicate", "object_kind", "object_id", "object_literal_json",
        ))
        groups[key].append(dict(row))

    corroborations, contradictions = [], []
    for group in groups.values():
        for left, right in combinations(group, 2):
            overlap = temporal_overlap(left, right)
            if overlap is False:
                continue
            distinct = left["source_id"] != right["source_id"] and not any(
                left[field] and left[field] == right[field] for field in ("sha256", "uri")
            )
            match = {
                "assertions": [left["assertion_key"], right["assertion_key"]],
                "sources": [left["source_key"], right["source_key"]],
                "review_statuses": [left["review_status"], right["review_status"]],
                "distinct_source_records": distinct,
                "temporal_overlap": "confirmed" if overlap else "unknown",
            }
            if left["polarity"] != right["polarity"]:
                contradictions.append(match)
            elif distinct:
                corroborations.append(match)
    return {"case_id": case_id, "identity_candidates": candidates,
            "corroboration_candidates": corroborations, "contradiction_candidates": contradictions}
