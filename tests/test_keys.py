"""API keys: the secret is shown once and never kept, and a key acts only as its own profile until revoked."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from matinee.store import KeyPass, Store, StoreError
from test_web_library import make_world


def browser_with_profile(tmp_path: Path, name: str = "Marvin") -> tuple[TestClient, int]:
    client = make_world(tmp_path)[0]
    return client, client.post("/api/profiles", json={"name": name}).json()["id"]


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def test_secret_is_shown_once_and_only_its_digest_is_kept(tmp_path: Path) -> None:
    client, pid = browser_with_profile(tmp_path)
    made = client.post(f"/api/profiles/{pid}/keys", json={"name": "Voice"}).json()
    secret = made["key"]
    assert secret.startswith("mat_") and made["name"] == "Voice" and made["last_used_at"] is None
    listed = client.get(f"/api/profiles/{pid}/keys")
    assert [k["name"] for k in listed.json()] == ["Voice"]
    assert secret not in listed.text and "key" not in listed.json()[0]
    store_bytes = b"".join(p.read_bytes() for p in tmp_path.glob("store.sqlite*"))
    assert secret.encode() not in store_bytes
    assert client.post("/api/client/choices", json={}, headers=bearer(secret)).status_code == 200
    assert client.get(f"/api/profiles/{pid}/keys").json()[0]["last_used_at"] is not None


def test_revoked_key_is_refused_at_once(tmp_path: Path) -> None:
    client, pid = browser_with_profile(tmp_path)
    made = client.post(f"/api/profiles/{pid}/keys", json={"name": "Voice"}).json()
    assert client.post("/api/client/pick", json={}, headers=bearer(made["key"])).status_code == 200
    assert client.delete(f"/api/profiles/{pid}/keys/{made['id']}").json() == {"id": made["id"], "revoked": True}
    refused = client.post("/api/client/pick", json={}, headers=bearer(made["key"]))
    assert refused.status_code == 401 and refused.json()["error"] == "unauthorized"
    assert client.get(f"/api/profiles/{pid}/keys").json() == []


def test_only_a_device_holding_the_profile_sees_or_revokes_its_keys(tmp_path: Path) -> None:
    client, pid = browser_with_profile(tmp_path)
    made = client.post(f"/api/profiles/{pid}/keys", json={"name": "Voice"}).json()
    stranger = TestClient(client.app)
    stranger.post("/api/profiles", json={"name": "Stranger"})
    assert stranger.get(f"/api/profiles/{pid}/keys").status_code == 403
    assert stranger.post(f"/api/profiles/{pid}/keys", json={"name": "Mine now"}).status_code == 403
    assert stranger.delete(f"/api/profiles/{pid}/keys/{made['id']}").status_code == 403
    # A key is never a device token: it opens no profile route.
    stranger.cookies.set("matinee_tokens", made["key"])
    assert stranger.get(f"/api/profiles/{pid}/keys").status_code == 403
    assert client.post("/api/client/pick", json={}, headers=bearer(made["key"])).status_code == 200


def test_a_key_reads_only_its_own_profile(tmp_path: Path) -> None:
    client, marvin = browser_with_profile(tmp_path)
    other = client.post("/api/profiles", json={"name": "Pat"}).json()["id"]
    client.put(f"/api/profiles/{other}/hidden/5", json={"length": "good"})
    marvin_key = client.post(f"/api/profiles/{marvin}/keys", json={"name": "Voice"}).json()["key"]
    seen = client.post("/api/client/choices", json={}, headers=bearer(marvin_key)).json()
    pat_key = client.post(f"/api/profiles/{other}/keys", json={"name": "Voice"}).json()["key"]
    pats = client.post("/api/client/choices", json={}, headers=bearer(pat_key)).json()
    assert seen["profile"]["id"] == marvin and pats["profile"]["id"] == other
    assert (seen["pool_count"], pats["pool_count"]) == (40, 39)  # Pat's hidden film stays Marvin's to see
    store = Store(tmp_path / "store.sqlite")
    with pytest.raises(StoreError) as refused, store.reading(other, KeyPass(marvin_key)):
        pass
    assert refused.value.code == "not_held"


def test_deleting_the_profile_revokes_its_keys(tmp_path: Path) -> None:
    client, pid = browser_with_profile(tmp_path)
    key = client.post(f"/api/profiles/{pid}/keys", json={"name": "Voice"}).json()["key"]
    client.delete(f"/api/profiles/{pid}")
    assert client.post("/api/client/choices", json={}, headers=bearer(key)).status_code == 401
