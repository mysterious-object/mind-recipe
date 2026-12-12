"""Shared curriculum schema for the editor API and installer builds."""
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Optional

from pydantic import BaseModel, Field, StringConstraints, model_validator

Key = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9.\-]{0,63}$")]
Title = Annotated[str, StringConstraints(strip_whitespace=True, max_length=240)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=12000)]


class Lesson(BaseModel):
    id: Key
    title: Title
    summary: Text = ""
    hook: Text = ""
    practice: Text = ""
    caution: Text = ""
    prompts: list[Text] = Field(default_factory=list, max_length=30)
    dimensions: list[Title] = Field(default_factory=list, max_length=16)
    formerTitle: Optional[Title] = None


class Module(BaseModel):
    id: Key
    name: Title
    aim: Text = ""
    lessons: list[Lesson] = Field(max_length=100)

    @model_validator(mode="after")
    def validate_ids(self):
        if len({x.id for x in self.lessons}) != len(self.lessons):
            raise ValueError("Lesson IDs must be unique")
        return self


class Edit(BaseModel):
    revision: int = Field(ge=0)
    module: Module


@lru_cache
def seeds():
    root = Path(__file__).with_name("curriculum_data")
    lessons = json.loads((root / "recipe-lessons.json").read_text())
    modules = json.loads((root / "modules.json").read_text())
    return {m["id"]: Module(**m, lessons=[l for l in lessons if l["module"] == m["name"]])
            .model_dump(exclude_none=True) for m in modules}


def validate_module(module: Module, live: Optional[dict], publish: bool):
    original = seeds().get(module.id)
    if not original and not re.fullmatch(r"module-[0-9a-f]{18}", module.id):
        raise ValueError("Invalid module identifier.")
    legacy = {l["id"] for l in original["lessons"]} if original else set()
    # Namespacing makes new lesson IDs unique across modules and independent of titles.
    if any(l.id not in legacy and not re.fullmatch(re.escape(module.id) + r"-[0-9a-f]{18}", l.id) for l in module.lessons):
        raise ValueError("Invalid lesson identifier.")
    if live and not {l["id"] for l in live["lessons"]}.issubset({l.id for l in module.lessons}):
        raise ValueError("Published lessons must keep their identifiers.")
    if publish and (not module.name or not module.lessons or any(not l.title or not l.summary for l in module.lessons)):
        raise ValueError("Give the module a name and each lesson a title and lesson text before publishing.")
    body = module.model_dump_json(exclude_none=True)
    if len(body.encode()) > 512000:
        raise ValueError("This module is too large. Split it into smaller modules.")
    return body
