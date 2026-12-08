import base64

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.main import create_app


def basic(user, password):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


@pytest.fixture
def client(tmp_path):
    settings = Settings(data_dir=tmp_path / "d", media_roots=[tmp_path], auth_user="me", auth_password="s3cret:pw")
    with TestClient(create_app(settings, start_runner=False)) as c:
        yield c


def test_requires_credentials(client):
    r = client.get("/api/jobs")
    assert r.status_code == 401 and "Basic" in r.headers["www-authenticate"]
    assert client.get("/").status_code in (401,)  # UI is protected too


def test_accepts_correct_credentials_including_colon_in_password(client):
    assert client.get("/api/jobs", headers=basic("me", "s3cret:pw")).status_code == 200


@pytest.mark.parametrize("user,password", [("me", "wrong"), ("you", "s3cret:pw"), ("", ""), ("me", "")])
def test_rejects_wrong_credentials(client, user, password):
    assert client.get("/api/jobs", headers=basic(user, password)).status_code == 401


@pytest.mark.parametrize("header", ["Bearer abc", "Basic !!!notbase64", "Basic", ""])
def test_rejects_malformed_headers(client, header):
    assert client.get("/api/jobs", headers={"Authorization": header}).status_code == 401


def test_health_is_public(client):
    assert client.get("/api/health").status_code == 200


def test_auth_is_off_by_default(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path / "d", media_roots=[tmp_path]), start_runner=False)) as c:
        assert c.get("/api/jobs").status_code == 200


def test_half_configured_auth_is_refused(tmp_path):
    with pytest.raises(ValidationError):
        Settings(data_dir=tmp_path, auth_user="me")
    with pytest.raises(ValidationError):
        Settings(data_dir=tmp_path, auth_password="x")
