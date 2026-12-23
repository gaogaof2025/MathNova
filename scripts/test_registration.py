"""Regression tests for the public student registration contract."""

import asyncio
import os
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import select

from server.infrastructure.database.mysql import (
    DatabaseConfig,
    create_engine,
    create_session_factory,
)
from server.infrastructure.database.mysql.models import UserModel, WorkspaceMemberModel
from server.modules.auth.errors import AuthenticationError
from server.modules.auth.schemas import UserRegister
from server.modules.auth.service import DatabaseSessionAuth, register_user
from server.modules.users.errors import UserAlreadyExistsError
from server.modules.users.service import UserService


@pytest.mark.parametrize("username", ["ab", "a" * 65, "a b", "a@example.com", "a-b"])
def test_invalid_id(username):
    with pytest.raises(ValidationError):
        UserRegister(username=username, password="Example123")


def test_student_id_normalization():
    assert UserRegister(username="Student001", password="Example123").username == "student001"


@pytest.mark.asyncio
async def test_concurrent_registration_and_login():
    url = os.getenv("MATHNOVA_TEST_DATABASE_URL")
    if not url:
        pytest.skip("An isolated MySQL test schema is required")
    engine = create_engine(DatabaseConfig(url))
    factory = create_session_factory(engine)
    username = uuid4().hex * 2
    password = "Example123"
    auth = DatabaseSessionAuth(cookie_name="test", ttl_s=1800)

    async def register(name):
        try:
            async with factory.begin() as session:
                return await register_user(session, UserRegister(username=name, password=password))
        except UserAlreadyExistsError:
            return None

    try:
        results = await asyncio.gather(register(username), register(username.upper()))
        accounts = [user for user in results if user is not None]
        assert len(accounts) == 1
        user = accounts[0]
        assert user.display_name == username
        assert await register(username) is None
        async with factory.begin() as session:
            membership = await session.scalar(
                select(WorkspaceMemberModel).where(WorkspaceMemberModel.user_id == user.id)
            )
            assert membership.member_type == "owner"
        _, claims = await auth.login(factory, username.upper(), password)
        assert claims.user_id == user.id
        for name, secret in [(username, "incorrect"), (uuid4().hex, password)]:
            with pytest.raises(AuthenticationError):
                await auth.login(factory, name, secret)
        async with factory.begin() as session:
            existing = await session.get(UserModel, user.id)
            existing.registration_source = "email"
            existing.email = existing.email_normalized = username + "@example.com"
        await auth.login(factory, username, password)
        with pytest.raises(AuthenticationError):
            await auth.login(factory, existing.email, password)
        async with factory.begin() as session:
            await UserService(session).change_password(user.id, "NewPassword123")
        await auth.login(factory, username, "NewPassword123")
        async with factory.begin() as session:
            existing = await session.get(UserModel, user.id)
            existing.status = "disabled"
        with pytest.raises(AuthenticationError):
            await auth.login(factory, username, "NewPassword123")
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_public_registration_and_login():
    from server.interfaces.http.app import create_app

    url = os.getenv("MATHNOVA_TEST_DATABASE_URL")
    if not url:
        pytest.skip("An isolated MySQL test schema is required")
    engine = create_engine(DatabaseConfig(url))
    app = create_app(allowed_hosts=["localhost"])
    app.state.gateway = SimpleNamespace(authorization_session_factory=create_session_factory(engine))
    credentials = {"username": uuid4().hex, "password": "Example123"}
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://localhost",
            headers={"origin": "http://localhost"},
        ) as client:
            response = await client.post("/api/v1/auth/register", json=credentials)
            assert response.status_code == 201
            assert response.json()["display_name"] == credentials["username"]
            duplicate = await client.post("/api/v1/auth/register", json=credentials)
            assert duplicate.status_code == 409
            response = await client.post("/api/v1/auth/login", json=credentials)
            assert response.status_code == 200
            assert response.json()["username"] == credentials["username"]
            assert app.state.database_auth.cookie_name in response.cookies
    finally:
        await engine.dispose()
