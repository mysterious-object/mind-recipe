from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from app.auth import _hash_password
from app.main import actor, app
from app.models import Role
from app.repository import store


@pytest.fixture
def api(monkeypatch):
    with store._connect() as conn:
        conn.execute("DELETE FROM curriculum_modules")
    monkeypatch.setenv("MIND_RECIPE_EDITOR_USER", "author")
    monkeypatch.setenv("MIND_RECIPE_EDITOR_PASSWORD_HASH", _hash_password("test-only-password"))
    app.dependency_overrides[actor] = lambda: ("reader", Role.member)
    yield TestClient(app)
    app.dependency_overrides.pop(actor)
    with store._connect() as conn:
        conn.execute("DELETE FROM curriculum_modules")


auth = ("author", "test-only-password")
base = "/v1/curriculum"


def test_private_draft_and_atomic_publication(api):
    assert api.get(base + "/editor").status_code == 401
    assert api.get(base + "/studio", headers={"X-Mind-Recipe-Role": "practitioner"}).status_code == 401
    assert api.get(base + "/published").status_code == 401
    reader = {"Authorization": "Bearer test-reader"}
    def live():
        return api.get(base + "/published", headers=reader).json()["modules"]
    original = live()
    assert [len(m["lessons"]) for m in original] == [5] * 6
    changed = deepcopy(original[0])
    changed["name"] = "New name"
    edit = {"module": changed, "revision": 0}
    assert api.put(base + "/draft", auth=auth, json=edit).json() == {"revision": 1}
    assert live() == original
    assert api.post(base + "/publish", auth=auth, json=edit).status_code == 409
    edit["revision"] = 1
    assert api.post(base + "/publish", auth=auth, json=edit).json() == {"revision": 2}
    assert live()[0] == changed
    edit["revision"] = 2
    changed["lessons"].pop()
    assert api.put(base + "/draft", auth=auth, json=edit).status_code == 422
    assert len(live()[0]["lessons"]) == 5


def test_new_module_and_invalid_publication(api):
    edit = {"revision": 0, "module": {"id": "module-000000000000000001", "name": "", "lessons": []}}
    assert api.put(base + "/draft", auth=auth, json=edit).status_code == 200
    edit["revision"] = 1
    assert api.post(base + "/publish", auth=auth, json=edit).status_code == 422
    m = edit["module"]
    m.update(name="Practice", lessons=[{"id": "lesson-1", "title": "Notice", "summary": "Pause."}])
    assert api.post(base + "/publish", auth=auth, json=edit).status_code == 422
    m["lessons"][0]["id"] = "module-000000000000000001-000000000000000002"
    assert api.post(base + "/publish", auth=auth, json=edit, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert api.post(base + "/publish", auth=auth, json=edit).status_code == 200
    assert api.get(base + "/published", headers={"Authorization": "Bearer test"}).json()["modules"][-1]["name"] == "Practice"
