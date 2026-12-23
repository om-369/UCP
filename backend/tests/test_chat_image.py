"""The composer's image search (POST /api/chat/image) and the chat message limits.

The agent is replaced by a recorder, so nothing here calls the AI gateway or a store.
"""

import base64

import pytest
from fastapi.testclient import TestClient

import client
from conftest import PASSWORD, USER

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 64
GIF = b"GIF89a" + b"\x00" * 64


@pytest.fixture
def calls(monkeypatch):
    """Every agent.reply call as (args, kwargs); the reply is a minimal valid one."""
    recorded = []

    async def reply(*args, **kwargs):
        recorded.append(args)
        return {"session_id": "s1", "blocks": [{"type": "text", "text": "ok"}], "suggestions": [], "state": {}}

    monkeypatch.setattr(client.agent, "reply", reply)
    return recorded


@pytest.fixture
def api():
    http = TestClient(client.app)
    token = http.post("/api/login", json={"username": USER, "password": PASSWORD}).json()["token"]
    http.headers["Authorization"] = f"Bearer {token}"
    return http


def upload(api, data: bytes, message="like this", session_id="s1", filename="photo.jpg", content_type="image/jpeg"):
    form = {"message": message} | ({"session_id": session_id} if session_id is not None else {})
    return api.post("/api/chat/image", data=form, files={"image": (filename, data, content_type)})


@pytest.mark.parametrize("data, media_type", [(JPEG, "image/jpeg"), (PNG, "image/png"),
                                               (WEBP, "image/webp"), (GIF, "image/gif")])
def test_a_supported_image_reaches_the_agent_as_a_data_url(api, calls, data, media_type):
    response = upload(api, data)
    assert response.status_code == 200
    message, session_id, username, _signals, image = calls[0]
    assert (message, session_id, username) == ("like this", "s1", USER)
    assert image == f"data:{media_type};base64," + base64.b64encode(data).decode()


def test_the_type_comes_from_the_content_not_the_name_or_declared_type(api, calls):
    upload(api, PNG, filename="photo.jpg", content_type="image/jpeg")
    assert calls[0][4].startswith("data:image/png;base64,")


def test_a_new_chat_has_no_session_id(api, calls):
    assert upload(api, JPEG, session_id=None).status_code == 200
    assert calls[0][1] is None


def test_an_image_over_the_limit_is_refused_before_the_agent(api, calls, monkeypatch):
    monkeypatch.setattr(client, "MAX_IMAGE_BYTES", 100)
    response = upload(api, JPEG + b"\x00" * 100)
    assert response.status_code == 413
    assert "too large" in response.json()["detail"]
    assert calls == []


def test_an_image_exactly_at_the_limit_is_accepted(api, calls, monkeypatch):
    monkeypatch.setattr(client, "MAX_IMAGE_BYTES", len(JPEG))
    assert upload(api, JPEG).status_code == 200


@pytest.mark.parametrize("data", [b"%PDF-1.7 not an image", b"<svg xmlns='http://www.w3.org/2000/svg'/>",
                                  b"just text"])
def test_a_file_that_is_not_a_supported_image_is_refused(api, calls, data):
    response = upload(api, data, content_type="image/jpeg")
    assert response.status_code == 415
    assert "JPEG, PNG, WebP or GIF" in response.json()["detail"]
    assert calls == []


def test_an_empty_file_is_refused(api, calls):
    response = upload(api, b"")
    assert response.status_code == 422
    assert calls == []


def test_a_message_over_the_limit_is_refused(api, calls):
    response = upload(api, JPEG, message="x" * (client.MAX_MESSAGE_LENGTH + 1))
    assert response.status_code == 422
    assert calls == []


def test_a_missing_image_is_refused(api, calls):
    response = api.post("/api/chat/image", data={"message": "like this"})
    assert response.status_code == 422
    assert calls == []


def test_the_image_route_needs_a_token(calls):
    response = upload(TestClient(client.app), JPEG)
    assert response.status_code == 401
    assert calls == []


# ------------------------------------------------------------------ plain chat limits


def test_a_chat_message_over_the_limit_is_refused(api, calls):
    response = api.post("/api/chat", json={"message": "x" * (client.MAX_MESSAGE_LENGTH + 1)})
    assert response.status_code == 422
    assert calls == []


def test_a_chat_message_at_the_limit_is_accepted(api, calls):
    response = api.post("/api/chat", json={"message": "x" * client.MAX_MESSAGE_LENGTH, "session_id": "s1"})
    assert response.status_code == 200
    assert calls[0][1] == "s1"
