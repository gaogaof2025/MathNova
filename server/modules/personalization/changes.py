"""Apply checked facts and preferences under the job owner's row lock."""

import time
from sqlalchemy import delete
from server.infrastructure.database.mysql.models import (
    PersonalizationEvidenceModel as Evidence,
)
from server.modules.student_profile import repository as profiles
from server.modules.student_profile.service import stage
from server.modules.preferences import repository as prefs
from .evidence import sufficient
from server.modules.student_profile.schemas import StudentProfile
from server.modules.preferences.schemas import TeachingPreferences


def record(c, job, slot, item, outcome):
    if outcome == "forgotten":
        c.execute(
            delete(Evidence).where(
                Evidence.user_id == job.user_id, Evidence.slot == slot
            )
        )
        data = {"action": "forget"}
    else:
        data = item.model_dump(mode="json")
    c.execute(
        Evidence.__table__.insert().values(
            job_id=job.id,
            user_id=job.user_id,
            slot=slot,
            data_json=dict(data, outcome=outcome),
        )
    )


def structured(c, job, items):
    facts = profiles.load(c, job.user_id)
    preferences = prefs.load(c, job.user_id)
    for item in items:
        if item.category == "all":
            c.execute(delete(Evidence).where(Evidence.user_id == job.user_id))
            facts.clear()
            preferences.clear()
            record(c, job, "all", item, "forgotten")
            break
        if item.category not in ("profile", "preference"):
            continue
        table = facts if item.category == "profile" else preferences
        if item.action == "forget" and item.field == "*":
            fields = (
                StudentProfile.model_fields
                if item.category == "profile"
                else TeachingPreferences.model_fields
            )
            table.clear()
            # Include observations that did not yet reach the inference threshold.
            for field in fields:
                c.execute(
                    delete(Evidence).where(
                        Evidence.user_id == job.user_id,
                        Evidence.slot.startswith(field + ":", autoescape=True),
                    )
                )
            record(c, job, item.category + ":*", item, "forgotten")
            continue
        old = table.get(item.key, {})
        if job.kind == "legacy" and (
            (old and old.get("origin") != "legacy")
            or item.source != "explicit"
            or item.action != "save"
        ):
            continue
        if item.action == "forget":
            table[item.key] = {"status": "forgotten", "barrier": job.id}
            record(c, job, item.key, item, "forgotten")
            continue
        if not sufficient(c, job, item, old):
            record(c, job, item.key, item, "observed")
            continue
        same = old.get("value") == item.value
        if item.field == "grade":
            previous = facts.get("education_stage:always", {})
            if previous.get("status") == "active" and previous["value"] != stage(
                item.value
            ):
                previous["status"] = "superseded"
        if item.field == "education_stage":
            previous = facts.get("grade:always", {})
            if (
                previous.get("status") == "active"
                and stage(previous["value"]) != item.value
            ):
                previous["status"] = "superseded"
        table[item.key] = {
            "status": "active",
            "field": item.field,
            "value": item.value,
            "source": item.source,
            "origin": job.kind,
            "condition": item.condition,
            "confirmed_at": time.time(),
            "count": old.get("count", 0) + 1 if same else 1,
            "barrier": old.get("barrier", 0),
        }
        record(
            c,
            job,
            item.key,
            item,
            "confirmed" if same else "superseded" if old else "added",
        )
    if any(i.category in ("profile", "all") for i in items):
        profiles.save(c, job.user_id, facts)
    if any(i.category in ("preference", "all") for i in items):
        prefs.update(c, job.user_id, "teaching", preferences)
