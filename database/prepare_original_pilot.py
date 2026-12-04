"""Prepare a reviewed pilot draft payload from an actual administrator version-detail response."""
import argparse
import json
from pathlib import Path

SEED = Path(__file__).resolve().parents[1] / "data" / "seed"


def prepare(detail: dict) -> dict:
    if detail["status"] != "PUBLISHED" or detail["versionNumber"] != 1:
        raise ValueError("试点仅适用于当前发布的 v1，请重新核对目标环境")
    pilots = json.loads((SEED / "original_upgrade_pilots.json").read_text(encoding="utf-8"))
    candidates = [p for p in pilots if p["title"] == detail["title"]]
    if len(candidates) != 1:
        raise ValueError("此书不在三本试点内")
    pilot = candidates[0]
    versions = json.loads((SEED / "story_versions.json").read_text(encoding="utf-8"))
    original = next(v for v in versions if v["title"] == pilot["title"] and v["version_no"] == 1)
    seed_pages = json.loads((SEED / "story_pages.json").read_text(encoding="utf-8"))
    expected = [(p["page_no"], p["body_text"], p["default_next_page_number"])
                for p in seed_pages if p["version_id"] == original["id"]]
    observed = [(p["pageNumber"], p["text"], p["defaultNextPageNumber"]) for p in detail["pages"]]
    if expected != observed or detail["branches"] or detail["ageBand"] != pilot["ageBand"]:
        raise ValueError("现有版本与试点底本不同，须先人工复核")
    return {key: value for key, value in pilot.items() if key != "coverRef"} | {
        "storybookId": detail["storybookId"],
        "upgrade": {"previousVersionId": detail["storyVersionId"], "coverRef": pilot["coverRef"]},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("detail", type=Path, help="管理员版本详情 GET 响应的 JSON 文件")
    parser.add_argument("output", type=Path, help="待创建的草稿 JSON，使用新文件名")
    args = parser.parse_args()
    try:
        payload = prepare(json.loads(args.detail.read_text(encoding="utf-8-sig"))["data"])
        with args.output.open("x", encoding="utf-8") as target:
            json.dump(payload, target, ensure_ascii=False, indent=2)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(1, f"{exc}\n")
