"""TokenHandler against the twitch-cli mock server: user token grant and validate."""
import aiohttp
import pytest

from conftest import FakeStorage
from poolguy.core.oauth import (
    AUTHORIZATION_CODE_GRANT,
    USER_TOKEN_GRANT,
    TokenHandler,
)

MOCK_BASE = "http://127.0.0.1:8000"


def make_mock_handler(client, user_id, scopes=None, validate_path="/auth/validate"):
    return TokenHandler(
        client_id=client["ID"],
        client_secret=client["Secret"],
        scopes=scopes or [],
        storage=FakeStorage(),
        token_endpoint=f"{MOCK_BASE}/auth/token",
        oauth_endpoint=f"{MOCK_BASE}/auth/authorize",
        validate_endpoint=f"{MOCK_BASE}{validate_path}",
        token_grant=USER_TOKEN_GRANT,
        token_user_id=user_id,
    )


def test_grant_defaults_to_authorization_code():
    handler = TokenHandler(client_id="client-abc", storage=FakeStorage())
    assert handler.token_grant == AUTHORIZATION_CODE_GRANT
    assert handler._grant_user_id is None


def test_unknown_grant_is_rejected():
    with pytest.raises(ValueError, match="Unknown token grant"):
        TokenHandler(client_id="client-abc", storage=FakeStorage(), token_grant="implicit")


def test_user_token_grant_needs_a_user_id():
    handler = TokenHandler(
        client_id="client-abc",
        client_secret="secret-abc",
        storage=FakeStorage(),
        token_grant=USER_TOKEN_GRANT,
    )
    with pytest.raises(ValueError, match="user_id required"):
        import asyncio

        asyncio.run(handler._get_user_token())


async def test_user_token_grant_needs_a_client_secret():
    handler = TokenHandler(
        client_id="client-abc",
        storage=FakeStorage(),
        token_grant=USER_TOKEN_GRANT,
        token_user_id="78910",
    )
    with pytest.raises(ValueError, match="Client secret required"):
        await handler._get_user_token()


async def test_validate_reports_non_json_error_bodies(mock_units, monkeypatch):
    handler = make_mock_handler(mock_units["client"], mock_units["default_partner"]["id"])
    handler._token = {"access_token": "not-a-real-token", "expires_in": 86400}
    result, output = await handler._validate_auth()
    assert result is False
    assert output["status"] == 401


async def test_validate_reports_plain_text_errors_without_raising():
    handler = TokenHandler(
        client_id="client-abc",
        storage=FakeStorage(),
        validate_endpoint="http://127.0.0.1:8000/oauth2/validate",
    )
    handler._token = {"access_token": "abc", "expires_in": 86400}
    result, output = await handler._validate_auth()
    assert result is False
    assert output["status"] == 404
    assert "body" in output


async def test_user_token_grant_signs_in_against_the_mock(mock_units):
    client = mock_units["client"]
    partner = mock_units["default_partner"]
    handler = make_mock_handler(client, partner["id"], scopes=["bits:read"])
    token = await handler._get_new_token()
    assert token["access_token"]
    assert token["expires_in"] > 0
    assert token["requested_scopes"] == ["bits:read"]
    assert "refresh_token" in token
    result, output = await handler._validate_auth()
    assert result is True
    assert output["user_id"] == partner["id"]
    assert output["client_id"] == client["ID"]
    assert output["expires_in"] > 0
    await handler.stop()


async def test_login_recovers_from_a_dead_token_on_the_mock(mock_units, monkeypatch):
    import poolguy.core.oauth as oauth_mod

    monkeypatch.setattr(oauth_mod, "REFRESH_BACKOFF_BASE_SECONDS", 0.01)
    monkeypatch.setattr(oauth_mod, "REFRESH_BACKOFF_MAX_SECONDS", 0.01)
    monkeypatch.setattr(oauth_mod, "REFRESH_FAILURE_LIMIT", 2)
    client = mock_units["client"]
    partner = mock_units["default_partner"]
    handler = make_mock_handler(client, partner["id"])
    handler._token = {"access_token": "expired-token", "expires_in": 86400}
    await handler._login(token=handler._token)
    assert handler._token["access_token"] != "expired-token"
    assert handler.user_id == partner["id"]
    await handler.stop()


async def test_app_token_grant_works_against_the_mock(mock_units):
    client = mock_units["client"]
    handler = make_mock_handler(client, mock_units["default_partner"]["id"])
    app = await handler.get_app_token()
    assert app["access_token"]
    assert app["token_type"] == "app"
    assert app["expires_in"] > 0


async def test_api_forwards_grant_settings_to_its_token_handler(mock_units):
    from poolguy.twitchapi import TwitchApi

    client = mock_units["client"]
    partner = mock_units["default_partner"]
    api = TwitchApi(
        client_id=client["ID"],
        client_secret=client["Secret"],
        storage=FakeStorage(),
        api_prefix=f"{MOCK_BASE}/mock",
        token_endpoint=f"{MOCK_BASE}/auth/token",
        oauth_endpoint=f"{MOCK_BASE}/auth/authorize",
        validate_endpoint=f"{MOCK_BASE}/auth/validate",
        token_grant=USER_TOKEN_GRANT,
        token_user_id=partner["id"],
    )
    assert api.token.token_grant == USER_TOKEN_GRANT
    assert api.token._grant_user_id == partner["id"]
    token = await api.token.get_token()
    assert token["access_token"]
    result, output = await api.token._validate_auth()
    assert result is True
    assert output["user_id"] == partner["id"]
    await api.token.stop()


async def test_api_without_grant_settings_keeps_the_browser_flow():
    from poolguy.twitchapi import TwitchApi

    api = TwitchApi(client_id="client-abc", storage=FakeStorage())
    assert api.token.token_grant == AUTHORIZATION_CODE_GRANT
    assert api.token._grant_user_id is None
    assert api.token.validate_endpoint.endswith("/oauth2/validate")


async def test_a_helix_call_succeeds_with_an_absolute_api_prefix(mock_units):
    from poolguy.twitchapi import TwitchApi

    client = mock_units["client"]
    partner = mock_units["default_partner"]
    api = TwitchApi(
        client_id=client["ID"],
        client_secret=client["Secret"],
        storage=FakeStorage(),
        api_prefix=f"{MOCK_BASE}/mock",
        token_endpoint=f"{MOCK_BASE}/auth/token",
        oauth_endpoint=f"{MOCK_BASE}/auth/authorize",
        validate_endpoint=f"{MOCK_BASE}/auth/validate",
        token_grant=USER_TOKEN_GRANT,
        token_user_id=partner["id"],
    )
    await api.login(None)
    users = await api.getUsers(ids=[partner["id"]])
    assert users[0]["id"] == partner["id"]
    await api.shutdown()


async def test_a_relative_api_prefix_cannot_be_requested(mock_units):
    from poolguy.twitchapi import TwitchApi

    client = mock_units["client"]
    partner = mock_units["default_partner"]
    api = TwitchApi(
        client_id=client["ID"],
        client_secret=client["Secret"],
        storage=FakeStorage(),
        api_prefix="/mock",
        token_endpoint=f"{MOCK_BASE}/auth/token",
        oauth_endpoint=f"{MOCK_BASE}/auth/authorize",
        validate_endpoint=f"{MOCK_BASE}/auth/validate",
        token_grant=USER_TOKEN_GRANT,
        token_user_id=partner["id"],
    )
    await api.login(None)
    assert api.apiEndpoints["user"] == "/mock/users"
    with pytest.raises(Exception):
        await api.getUsers(ids=[partner["id"]])
    await api.shutdown()
