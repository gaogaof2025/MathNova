from .schemas import TeachingPreferences


def teaching_defaults(records, mode):
    """Send both difficulty branches. The tutor knows the actual question."""
    result = TeachingPreferences().model_dump()
    branches = {}
    for condition in ("always", mode, "simple", "complex"):
        for entry in records.values():
            if entry.get("condition") != condition or entry.get("status") != "active":
                continue
            field = entry["field"]
            if field not in TeachingPreferences.model_fields:
                continue
            if entry.get("source") == "implicit" and any(
                other.get("field") == field
                and other.get("status") == "active"
                and other.get("source") == "explicit"
                and other.get("condition") in ("always", mode)
                for other in records.values()
            ):
                continue
            if condition in ("simple", "complex"):
                branches.setdefault(condition, {})[field] = entry["value"]
            else:
                result[field] = entry["value"]
    return {"defaults": result, "when": branches}
