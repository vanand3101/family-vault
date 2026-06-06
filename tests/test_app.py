from __future__ import annotations

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.database import Database
from app.main import create_app


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    cfg = Settings(
        data_dir=data_dir,
        db_path=data_dir / "test.db",
        secret_key="test-secret-key",
    )
    cfg.users_root.mkdir(parents=True, exist_ok=True)
    cfg.shared_root.mkdir(parents=True, exist_ok=True)
    return cfg


@pytest.fixture()
def admin(settings: Settings):
    db = Database(settings.db_path)
    user = db.create_user("admin", "Administrator", "secret123", is_admin=True)
    (settings.users_root / user.username).mkdir(parents=True, exist_ok=True)
    db.close()
    return user


@pytest.fixture()
def client(settings: Settings, admin) -> TestClient:
    app = create_app(settings)
    return TestClient(app)


def login(client: TestClient, username: str = "admin", password: str = "secret123"):
    return client.post(
        "/login",
        data={"username": username, "password": password},
        follow_redirects=False,
    )


def test_requires_login(client: TestClient) -> None:
    resp = client.get("/browse/shared", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/login"


def test_login_success_and_failure(client: TestClient) -> None:
    bad = client.post(
        "/login",
        data={"username": "admin", "password": "wrong"},
        follow_redirects=False,
    )
    assert bad.status_code == 303
    assert bad.headers["location"] == "/login"

    good = login(client)
    assert good.status_code == 303
    assert good.headers["location"] == "/browse/shared"

    page = client.get("/browse/shared")
    assert page.status_code == 200
    assert "Family Shared" in page.text


def test_upload_download_and_list(client: TestClient) -> None:
    login(client)
    content = b"hello family"
    resp = client.post(
        "/upload/shared",
        data={"path": ""},
        files={"files": ("note.txt", io.BytesIO(content), "text/plain")},
        follow_redirects=False,
    )
    assert resp.status_code == 303

    listing = client.get("/browse/shared")
    assert "note.txt" in listing.text

    download = client.get("/download/shared", params={"path": "note.txt"})
    assert download.status_code == 200
    assert download.content == content


def test_create_folder_and_nested_navigation(client: TestClient) -> None:
    login(client)
    client.post("/folders/shared", data={"path": "", "name": "Photos"}, follow_redirects=False)
    listing = client.get("/browse/shared")
    assert "Photos" in listing.text

    nested = client.get("/browse/shared", params={"path": "Photos"})
    assert nested.status_code == 200
    assert "This folder is empty" in nested.text


def test_path_traversal_is_blocked(client: TestClient) -> None:
    login(client)
    resp = client.get(
        "/download/shared", params={"path": "../../secret.key"}, follow_redirects=False
    )
    # Traversal is rejected -> redirected back, never a 200 file response.
    assert resp.status_code == 303


def test_private_space_is_per_user(settings: Settings, admin) -> None:
    db = Database(settings.db_path)
    db.create_user("kid", "Kid", "pw123456")
    (settings.users_root / "kid").mkdir(parents=True, exist_ok=True)
    db.close()

    app = create_app(settings)
    admin_client = TestClient(app)
    login(admin_client)
    admin_client.post(
        "/upload/mine",
        data={"path": ""},
        files={"files": ("admin-only.txt", io.BytesIO(b"x"), "text/plain")},
    )

    kid_client = TestClient(app)
    login(kid_client, "kid", "pw123456")
    listing = kid_client.get("/browse/mine")
    assert "admin-only.txt" not in listing.text


def test_admin_can_create_member_non_admin_cannot(settings: Settings, admin) -> None:
    db = Database(settings.db_path)
    db.create_user("kid", "Kid", "pw123456")
    (settings.users_root / "kid").mkdir(parents=True, exist_ok=True)
    db.close()

    app = create_app(settings)

    kid_client = TestClient(app)
    login(kid_client, "kid", "pw123456")
    blocked = kid_client.get("/admin", follow_redirects=False)
    assert blocked.status_code == 303
    assert blocked.headers["location"] == "/browse/shared"

    admin_client = TestClient(app)
    login(admin_client)
    admin_client.post(
        "/admin/users",
        data={"username": "mom", "display_name": "Mom", "password": "pw123456"},
        follow_redirects=False,
    )
    members = admin_client.get("/admin")
    assert "@mom" in members.text


def test_delete_and_rename(client: TestClient) -> None:
    login(client)
    client.post(
        "/upload/shared",
        data={"path": ""},
        files={"files": ("a.txt", io.BytesIO(b"a"), "text/plain")},
    )
    client.post(
        "/rename/shared",
        data={"path": "a.txt", "new_name": "b.txt", "return_path": ""},
        follow_redirects=False,
    )
    listing = client.get("/browse/shared")
    assert "b.txt" in listing.text
    assert ">a.txt<" not in listing.text

    client.post(
        "/delete/shared",
        data={"path": "b.txt", "return_path": ""},
        follow_redirects=False,
    )
    listing = client.get("/browse/shared")
    assert "b.txt" not in listing.text
