from functools import lru_cache

from server.modules.knowledge_graph.engine import MathPrerequisiteGraph


@lru_cache(maxsize=1)
def graph() -> MathPrerequisiteGraph:
    return MathPrerequisiteGraph()


def prerequisite_context(concept: str, mastery: dict[str, str]) -> dict:
    kg = graph()
    target = kg.detect_topic(concept)
    if target is None:
        return {"status": "not_found"}
    direct = kg.get_prerequisites(target)
    ancestors = kg.get_all_prerequisites(target)
    required = [
        {"concept": name, "mastery": mastery.get(name, "unknown")}
        for name in direct
    ]
    # Check immediate gaps first. Only step farther back when a direct
    # prerequisite is known to be weak.
    missing = sorted(required, key=lambda item: {"weak": 0, "learning": 1, "unknown": 2, "mastered": 3}.get(item["mastery"], 2))
    next_item = next((item for item in missing if item["mastery"] != "mastered"), None)
    focus = next_item["concept"] if next_item else None
    if next_item and next_item["mastery"] == "weak":
        focus = next((name for name in kg.get_prerequisites(focus) if mastery.get(name) == "weak"), focus)
    return {
        "status": "matched", "concept": target,
        "description": kg.get_concept(target).description,
        "direct_prerequisites": required,
        "prior_weak": [name for name in ancestors if mastery.get(name) == "weak"][:5],
        "recommended_next": focus,
    }
