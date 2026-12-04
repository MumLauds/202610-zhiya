"""The same per-page constraints govern draft admission and repair admission."""
import json

import pytest

from app.api.v1.story_generations import StoryCore
from app.services.workshop_metadata import repair_context, repaired_ending, validate_draft_metadata
from app.services.workshop_jobs import metadata_reason


@pytest.mark.parametrize(("issue", "reason"), [
    ("SCENE_TOO_LONG", "ILLUSTRATION_METADATA_INVALID"), ("SCENE_EMPTY", "ILLUSTRATION_SCENE_MISSING"),
    ("SCENE_CAST_MISMATCH", "ILLUSTRATION_CAST_MISMATCH"), ("DUPLICATE_CHARACTER", "ILLUSTRATION_CAST_MISMATCH"),
])
def test_legacy_metadata_reason_keeps_the_fault_dimension(issue, reason):
    assert metadata_reason(issue) == reason


@pytest.mark.parametrize(("field", "value", "issues"), [
    ("imageScenes", ["门边小兔伸爪", "桥上小熊举灯"], {}),
    ("imageScenes", ["  ", "桥上小熊举灯"], {0: "SCENE_EMPTY"}),
    ("imageScenes", ["叶" * 241, "桥上小熊举灯"], {0: "SCENE_TOO_LONG"}),
    ("imageScenes", ["小兔\n开门", "桥上小熊举灯"], {0: "SCENE_INVALID_FORMAT"}),
    ("imageScenes", ["小兔说“你好”", "桥上小熊举灯"], {0: "SCENE_INVALID_FORMAT"}),
    ("imageScenes", ["相遇", "桥上小熊举灯"], {0: "SCENE_INVALID_FORMAT"}),
    ("imageScenes", ["小兔在门口等了一会。", "桥上小熊举灯"], {0: "SCENE_COPIES_TEXT"}),
    ("imageScenes", ["门边小兔伸爪"], {1: "SCENE_COUNT_MISMATCH"}),
    ("imageScenes", ["门边小兔伸爪", "桥上小熊举灯", "无对应正文页"], {1: "SCENE_COUNT_MISMATCH"}),
    ("imageCast", [["小兔"], ["小鹿"]], {1: "CAST_UNDEFINED_CHARACTER"}),
    ("imageCast", [["小兔", "小兔"], ["小熊"]], {0: "CAST_DUPLICATE_CHARACTER"}),
    ("imageCast", ["小兔", ["小熊"]], {0: "CAST_INVALID_FORMAT"}),
    ("imageCast", [["小兔"]], {1: "CAST_COUNT_MISMATCH"}),
    ("imageCharacters", {"小兔": "白兔"}, {1: "CHARACTER_PROFILE_MISSING"}),
    ("imageCharacters", {"小兔": "白兔", "小熊": []}, {1: "CHARACTER_PROFILE_MISSING"}),
])
def test_metadata_is_local_to_new_pages(field, value, issues):
    core = StoryCore(title="相遇", pages=["小兔在门口等了一会。", "小熊走到桥边。"])
    data = {**core.model_dump(), "imageScenes": ["门边小兔伸爪", "桥上小熊举灯"],
            "imageCast": [["小兔"], ["小熊"]], "imageCharacters": {"小兔": "白兔", "小熊": "棕色的小熊"}}
    data[field] = value
    result = validate_draft_metadata(json.dumps(data), data, core, ["小兔", "小熊", "小鹿"], ["小鹿带他们出门。"])
    assert result.pages == core.pages
    assert result._illustration_page_issues == issues
    assert all(i in issues for i in result._repair_specs)


def test_repair_cannot_introduce_an_ambiguous_profile_from_another_page():
    core = StoryCore(title="相遇", pages=["小兔在门边等。", "河面漾起波纹。"])
    raw = '{"imageCharacters":{"小兔":"白兔","小兔":"灰兔"},"imageCast":[["小兔"],[]],"imageScenes":["门外小兔伸爪",""]}'
    draft = validate_draft_metadata(raw, json.loads(raw), core, ["小兔"], [])
    assert draft._illustration_page_issues == {0: "CHARACTER_PROFILE_DUPLICATE", 1: "SCENE_EMPTY"}
    assert "小兔" not in draft._repair_specs[1]["context"]["profiles"]
    assert "小兔" not in draft._repair_specs[1]["rules"]["defined"]


def test_colour_qualified_role_must_be_unique_grounded_and_not_a_second_selection():
    core = StoryCore(title="森林", pages=["小白兔捡起一片叶子。"])
    data = {**core.model_dump(), "imageScenes": ["草坪右侧小白兔弯腰"], "imageCast": [["小白兔"]],
            "imageCharacters": {"小白兔": "兔子穿绿背心"}}
    def check(selected):
        return validate_draft_metadata(json.dumps(data), data, core, selected, [])
    assert check(["小兔"])._illustration_page_issues == {}
    assert check(["小兔", "小白兔"])._illustration_page_issues == {0: "MISSING_STORY_ROLE"}
    data["imageCharacters"]["小灰兔"] = "兔子穿红衣"
    assert check(["小兔"])._illustration_page_issues == {0: "MISSING_STORY_ROLE"}
    data["imageCharacters"]["小白兔"] = "物种：小熊"
    assert check(["小白兔"])._illustration_page_issues == {0: "SPECIES_MISMATCH"}


@pytest.mark.parametrize(("body_name", "cast_name"), [("mimi", "mimi"), ("Ｍｉｍｉ", "MIMI")])
def test_selected_role_reuses_its_existing_profile(body_name, cast_name):
    core = StoryCore(title="蓝篮子", pages=[f"{body_name}提着篮子走到桥头。"])
    data = {**core.model_dump(), "imageScenes": ["木桥右侧的mimi穿着绿衣"], "imageCast": [[cast_name]],
            "imageCharacters": {"mimi": "灰兔，穿绿衣"}}
    draft = validate_draft_metadata(json.dumps(data), data, core, ["Mimi"], [])
    assert draft._illustration_page_issues == {} and not draft._repair_specs
    assert draft.pages == core.pages and draft.imageCast == [["mimi"]]
    assert draft.imageCharacters == data["imageCharacters"]

    data["imageCast"] = [["mimi", "MIMI"]]
    repeated_cast = validate_draft_metadata(json.dumps(data), data, core, ["Mimi"], [])
    assert repeated_cast._illustration_page_issues == {0: "CAST_DUPLICATE_CHARACTER"}

    data["imageCharacters"]["Mimi"] = "白兔，穿蓝衣"
    duplicate = validate_draft_metadata(json.dumps(data), data, core, ["Mimi"], [])
    assert duplicate._illustration_page_issues == {0: "CHARACTER_PROFILE_DUPLICATE"}


def test_older_role_repair_cannot_save_a_second_spelling_of_an_existing_profile():
    material = {"context": {"page": "mimi走到桥头。", "missingRoles": ["Mimi"], "needProfiles": ["Mimi"]},
                "rules": {"defined": ["mimi"], "required": [], "allowed": ["mimi"]}}
    response = {"actions": {"Mimi": "递回蓝篮子"}, "newProfiles": {"Mimi": "白兔，穿蓝衣"}}
    with pytest.raises(ValueError):
        repaired_ending(response, material)


def test_repair_uses_only_grounded_hints_from_older_checkpoints():
    material = {"context": {"page": "小狐狸看见了红苹果。", "profiles": {"小狐狸": "橙毛狐狸"},
                            "originalScene": "小熊和小狐狸拿着苹果", "originalCast": ["小狐狸", "小熊"],
                            "requiredCast": ["小狐狸"], "adjacentPages": ["小熊站在草地上。"]},
                "rules": {"names": ["小狐狸", "小熊"]}}
    prompt = repair_context(material)
    assert prompt["page"] == material["context"]["page"] and prompt["requiredCast"] == ["小狐狸"]
    assert prompt["originalScene"] is None and prompt["originalCast"] == ["小狐狸"] and prompt["adjacentPages"] == []
    assert material["context"]["originalCast"] == ["小狐狸", "小熊"]
