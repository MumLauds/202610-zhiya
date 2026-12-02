"""The same per-page constraints govern draft admission and repair admission."""
import json

import pytest

from app.api.v1.story_generations import StoryCore
from app.services.workshop_metadata import validate_draft_metadata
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
