"""Reinjury flags: pure rules, no database. Fixed on Dec 19, 2026, before any outcome was looked at.

The best-supported predictor of an injury is an earlier injury of the same kind, so flags are per body part.
Being generally "injury prone" is not treated as a trait, and there is no single blended number.

Per person and body part:
- 'major_prior': an earlier ACL or Achilles injury there, or any surgery there.
- 'prior': any other recorded injury there.
- 'none_known': nothing recorded. This means nothing is RECORDED, not that he is healthy.

The flag is a separate, visible field. It never changes PSI or any talent score.
"""
BODY_PARTS = ("head", "neck", "shoulder", "elbow", "wrist_hand", "back", "hip_groin", "thigh", "knee",
              "lower_leg", "ankle", "foot", "other")
INJURY_TYPES = ("acl", "achilles", "meniscus", "ankle_sprain", "foot_fracture_stress", "back", "hamstring",
                "concussion", "shoulder", "other")
# Each type belongs to one body part; 'other' can go with any.
TYPE_BODY_PART = {"acl": "knee", "meniscus": "knee", "achilles": "lower_leg", "ankle_sprain": "ankle",
                  "foot_fracture_stress": "foot", "back": "back", "hamstring": "thigh", "concussion": "head",
                  "shoulder": "shoulder"}
MAJOR_TYPES = frozenset({"acl", "achilles"})
FLAG_ORDER = {"none_known": 0, "prior": 1, "major_prior": 2}
NONE_KNOWN_NOTE = "none_known: no injury recorded for this body part. It does not mean healthy."


def when(injury: dict) -> str:
    """Date used to order injuries: the date, or June 30 of the season's ending year if only that is known."""
    return injury.get("date") or f"{injury['season']}-06-30"


def flag_for(injuries: list[dict], body_part: str, as_of: str | None = None) -> str:
    """One body part's flag from a person's injuries. With as_of (YYYY-MM-DD), only injuries before it count."""
    here = [i for i in injuries if i["body_part"] == body_part and (as_of is None or when(i) < as_of)]
    if not here:
        return "none_known"
    if any(i["injury_type"] in MAJOR_TYPES or i["surgery"] == "yes" for i in here):
        return "major_prior"
    return "prior"


def flags(injuries: list[dict], as_of: str | None = None) -> dict[str, str]:
    """{body part: flag} for every body part with a recorded injury (the rest are none_known)."""
    out = {bp: flag_for(injuries, bp, as_of) for bp in sorted({i["body_part"] for i in injuries})}
    return {bp: f for bp, f in out.items() if f != "none_known"}


def summary(part_flags: dict[str, str]) -> tuple[str, list[str]]:
    """(highest flag, body parts with a flag). ('none_known', []) when nothing is recorded."""
    if not part_flags:
        return "none_known", []
    return max(part_flags.values(), key=FLAG_ORDER.__getitem__), sorted(part_flags)
