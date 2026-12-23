from fastapi import FastAPI, Request

from server.interfaces.http.helpers import _public_learning_topic
from server.modules.permissions.authorization import Permission, authorization_service


def register_learning(app: FastAPI, Principal):
    @app.get("/api/v1/learning/catalog/{workspace_id}", tags=["learning"])
    async def get_learning_catalog(workspace_id: str, request: Request, principal: Principal):
        authorization_service.require(
            principal, Permission.LEARNING_CONTENT_READ_WORKSPACE, workspace_id=workspace_id
        )
        catalog = dict(
            (await request.app.state.gateway.get_teaching_catalog(principal, workspace_id))["catalog"]
        )
        catalog["topics"] = [
            _public_learning_topic(topic)
            for topic in catalog.get("topics", [])
            if topic.get("status", "enabled") == "enabled"
        ]
        catalog.pop("exercise_blueprints", None)
        catalog.pop("review_blueprints", None)
        enabled_topic_ids = {topic["id"] for topic in catalog["topics"]}
        catalog["guided_blueprints"] = [
            item
            for item in catalog.get("guided_blueprints", [])
            if item.get("status") == "enabled" and item.get("topic_id") in enabled_topic_ids
        ]
        return {"catalog": catalog}
