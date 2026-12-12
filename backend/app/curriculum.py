"""Authoring and publication of member-facing modules."""
import hmac
import json
import os
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from .curriculum_models import Edit, seeds, validate_module

from .auth import _verify_password
from .repository import store

router = APIRouter(prefix="/v1/curriculum")
basic = HTTPBasic(auto_error=False, realm="MindRecipe module editor")


def editor(request: Request, credentials: Optional[HTTPBasicCredentials] = Depends(basic)):
    if request.method in {"POST", "PUT"} and (
        request.headers.get("sec-fetch-site") == "cross-site" or
        request.headers.get("content-type", "").split(";")[0].strip() != "application/json"
    ):
        raise HTTPException(403, "Open the module editor to make changes.")
    username = os.getenv("MIND_RECIPE_EDITOR_USER", "")
    password_hash = os.getenv("MIND_RECIPE_EDITOR_PASSWORD_HASH", "")
    if not username or not password_hash:
        raise HTTPException(503, "Module editor access has not been configured.")
    if not credentials or not hmac.compare_digest(credentials.username.encode(), username.encode()) or not _verify_password(credentials.password, password_hash):
        raise HTTPException(401, "Sign in to the module editor.", headers={"WWW-Authenticate": 'Basic realm="MindRecipe module editor"'})
    return username


@router.get("/editor", response_class=HTMLResponse)
def editor_page(_: str = Depends(editor)):
    return HTMLResponse((Path(__file__).with_name("curriculum_data") / "editor.html").read_text(),
                        headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY",
                                 "Referrer-Policy": "no-referrer"})


def catalog(drafts=False):
    result = {}
    for key, module in seeds().items():
        result[key] = {"module": module, "revision": 0, "hasDraft": False,
                       "publishedIds": [lesson["id"] for lesson in module["lessons"]]}
    for row in store.curriculum_modules():
        raw = row["draft"] if drafts else row["published"]
        if raw:
            live = json.loads(row["published"]) if row["published"] else seeds().get(row["id"])
            result[row["id"]] = {
                "module": json.loads(raw), "revision": row["revision"],
                "hasDraft": row["draft"] != row["published"],
                "publishedIds": [lesson["id"] for lesson in live["lessons"]] if live else [],
            }
    return list(result.values())


def published():
    return {"modules": [entry["module"] for entry in catalog()]}


@router.get("/studio")
def studio(_: str = Depends(editor)):
    return {"entries": catalog(drafts=True)}


def write(edit: Edit, publish: bool):
    module = edit.module
    previous = next((row for row in store.curriculum_modules() if row["id"] == module.id), None)
    live = json.loads(previous["published"]) if previous and previous["published"] else seeds().get(module.id)
    try:
        body = validate_module(module, live, publish)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not store.save_curriculum_module(module.id, edit.revision, body, publish):
        raise HTTPException(409, "This module changed elsewhere. Reopen the latest draft before saving.")
    return {"revision": edit.revision + 1}


@router.put("/draft")
def save(edit: Edit, _: str = Depends(editor)):
    return write(edit, False)


@router.post("/publish")
def publish(edit: Edit, _: str = Depends(editor)):
    return write(edit, True)
