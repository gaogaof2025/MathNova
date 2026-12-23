from fastapi import FastAPI, Query, Request, Response, status

from server.interfaces.http.contracts import CreateSessionBody, RenameSessionBody
from server.interfaces.websocket.protocol import control_event
from server.modules.permissions.authorization import Permission, authorization_service


def register_sessions(app: FastAPI, hub, Principal, WriteClaims):
    @app.get("/api/v1/sessions", tags=["sessions"])
    async def list_sessions(
        request: Request,
        principal: Principal,
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0, le=1_000_000),
    ):
        authorization_service.require(principal, Permission.AGENT_SESSION_READ)
        service = request.app.state.gateway.sessions
        list_page = getattr(service, "list_page", None)
        if list_page is not None:
            return await list_page(principal, limit=limit, offset=offset)
        items = await service.list(principal)
        page = items[offset : offset + limit]
        return {
            "items": page,
            "total": len(items),
            "offset": offset,
            "limit": limit,
            "has_more": offset + len(page) < len(items),
        }

    @app.post("/api/v1/sessions", status_code=status.HTTP_201_CREATED, tags=["sessions"])
    async def create_session(
        body: CreateSessionBody,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        session = await request.app.state.gateway.create_session(
            principal,
            workspace_id=body.workspace_id,
            channel="web",
        )
        await hub.broadcast(
            control_event(
                "session.created",
                session_id=session.session_id,
                payload={"workspace_id": session.workspace_id},
            ),
            user_id=principal.user_id,
        )
        return session.model_dump(mode="json")

    @app.get("/api/v1/sessions/{session_id}", tags=["sessions"])
    async def get_session(session_id: str, request: Request, principal: Principal):
        authorization_service.require(principal, Permission.AGENT_SESSION_READ)
        context = await request.app.state.gateway.sessions.resolve(principal, session_id)
        return context.model_dump(mode="json")

    @app.patch("/api/v1/sessions/{session_id}", tags=["sessions"])
    async def rename_session(
        session_id: str,
        body: RenameSessionBody,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        result = await request.app.state.gateway.sessions.rename(principal, session_id, body.title)
        await hub.broadcast(
            control_event(
                "session.updated",
                session_id=session_id,
                payload={"scope": "title"},
            ),
            user_id=principal.user_id,
        )
        return result

    @app.get("/api/v1/sessions/{session_id}/messages", tags=["sessions"])
    async def get_messages(session_id: str, request: Request, principal: Principal):
        authorization_service.require(principal, Permission.AGENT_SESSION_READ)
        return {"items": await request.app.state.gateway.sessions.messages(principal, session_id)}

    @app.get("/api/v1/sessions/{session_id}/summary", tags=["sessions"])
    async def get_conversation_summary(
        session_id: str, request: Request, response: Response, principal: Principal
    ):
        response.headers["Cache-Control"] = "no-store"
        return await request.app.state.gateway.conversation_summary(principal, session_id)

    @app.get("/api/v1/sessions/{session_id}/turns", tags=["sessions"])
    async def list_turns(
        session_id: str,
        request: Request,
        principal: Principal,
        limit: int = Query(default=100, ge=1, le=500),
    ):
        turns = await request.app.state.gateway.list_turns(
            principal,
            session_id,
            limit=limit,
        )
        return {"items": [turn.model_dump(mode="json") for turn in turns]}

    @app.delete("/api/v1/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["sessions"])
    async def delete_session(
        session_id: str,
        request: Request,
        principal: Principal,
        _claims: WriteClaims,
    ):
        await request.app.state.gateway.delete_session(principal, session_id)
        await hub.broadcast(
            control_event("session.deleted", session_id=session_id),
            user_id=principal.user_id,
        )
