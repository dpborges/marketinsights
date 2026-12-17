"""Admin cache switch endpoints. Run: uv run pytest tests/api/test_admin.py --no-cov -q"""

from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from mi_api.config import APISettings, Environment
from mi_api.main import create_app

KEY = "k" * 40
URL = "/api/v1/admin/cache"


def make_app(**overrides: object) -> FastAPI:
    settings = APISettings(app_env=Environment.TEST, _env_file=None, **overrides)
    app: FastAPI = create_app(settings)
    return app


@pytest.fixture
def application() -> FastAPI:
    return make_app(admin_api_key=SecretStr(KEY), redis_url="redis://localhost:6379/0")


@pytest.fixture
async def client(application: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=application), base_url="http://testserver"
    ) as http:
        yield http


async def test_get_status(client: httpx.AsyncClient) -> None:
    response = await client.get(URL, headers={"X-Admin-Key": KEY})
    assert response.status_code == 200
    assert response.json() == {"enabled": False, "redisConfigured": True}


async def test_toggle_updates_in_memory_switch(
    client: httpx.AsyncClient, application: FastAPI
) -> None:
    response = await client.put(URL, json={"enabled": True}, headers={"X-Admin-Key": KEY})
    assert response.status_code == 200
    assert response.json()["enabled"] is True
    assert application.state.cache_switch.enabled is True

    response = await client.put(URL, json={"enabled": False}, headers={"X-Admin-Key": KEY})
    assert response.json()["enabled"] is False
    assert application.state.cache_switch.enabled is False


@pytest.mark.parametrize("headers", [{}, {"X-Admin-Key": "wrong"}])
async def test_rejects_missing_or_wrong_key(
    client: httpx.AsyncClient, application: FastAPI, headers: dict[str, str]
) -> None:
    response = await client.put(URL, json={"enabled": True}, headers=headers)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"
    assert application.state.cache_switch.enabled is False


async def test_admin_disabled_without_key() -> None:
    app = make_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as http:
        response = await http.get(URL, headers={"X-Admin-Key": KEY})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ADMIN_DISABLED"


async def test_bad_body_is_422(client: httpx.AsyncClient) -> None:
    response = await client.put(URL, json={"enabled": "maybe"}, headers={"X-Admin-Key": KEY})
    assert response.status_code == 422


def test_initial_state_from_settings() -> None:
    assert make_app(cache_enabled=True).state.cache_switch.enabled is True


def test_production_requires_long_admin_key() -> None:
    with pytest.raises(ValueError, match="ADMIN_API_KEY"):
        APISettings(
            _env_file=None,
            app_env=Environment.PRODUCTION,
            database_url="postgresql://x",
            enable_docs=False,
            secret_key=SecretStr("s" * 32),
            trusted_hosts=["api.example.com"],
            admin_api_key=SecretStr("short"),
        )
