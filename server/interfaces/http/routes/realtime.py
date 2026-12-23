from fastapi import FastAPI, WebSocket

from server.interfaces.websocket.endpoint import websocket_endpoint


def register_realtime(
    app: FastAPI,
    auth,
    database_auth,
    hub,
    resolve_principal,
    max_ws_message_bytes,
    stream_queue_size,
    ws_send_queue_size,
    ws_send_timeout_s,
):
    @app.websocket("/ws/v1")
    async def websocket_route(websocket: WebSocket):
        await websocket_endpoint(
            websocket,
            gateway=websocket.app.state.gateway,
            auth=auth,
            hub=hub,
            max_message_bytes=max_ws_message_bytes,
            max_queue=stream_queue_size,
            send_queue_size=ws_send_queue_size,
            send_timeout_s=ws_send_timeout_s,
            principal_resolver=lambda claims: resolve_principal(websocket, claims),
            database_auth=database_auth if not app.state.auth_injected else None,
            authorization_session_factory=getattr(
                websocket.app.state.gateway, "authorization_session_factory", None
            ),
        )
