"""Prepare a reviewed library-edition draft payload from an actual administrator version-detail response."""
import argparse
import json
from pathlib import Path

SEED = Path(__file__).resolve().parents[1] / "data" / "seed"


def prepare(detail: dict) -> dict:
    """Prepare the next catalog edition using the actual server-side book/version IDs."""
    if detail["status"] != "PUBLISHED" or not detail.get("isTeamOriginal"):
        raise ValueError("请选择当前发布的团队馆藏原创版本")
    editions = json.loads((SEED / "original_upgrade_pilots.json").read_text(encoding="utf-8"))
    version = detail["versionNumber"]
    if any(row["versionNumber"] > version for row in detail["versions"]):
        raise ValueError("本书已有更高版本，请先核对并复用已有草稿或已归档版本")
    versions = json.loads((SEED / "story_versions.json").read_text(encoding="utf-8"))
    original, = [row for row in versions if row["title"] == detail["title"] and row["version_no"] == 1]
    mapping = json.loads((SEED / "cover_mapping.json").read_text(encoding="utf-8"))
    book, = [row for row in mapping if row["storybook_id"] == original["storybook_id"]]
    key = book["book_no"].replace("-", "")
    pilot = next((item for item in editions if item["title"] == original["title"]), None)
    if version == 1:
        pages = json.loads((SEED / "story_pages.json").read_text(encoding="utf-8"))
        expected = [(p["page_no"], p["body_text"], p["default_next_page_number"], p["image_ref"])
                    for p in pages if p["version_id"] == original["id"]]
        expected_cover = book["cover_path"]
        expected_topics = original["topics_json"]
        expected_license = original["license_note"]
    elif version == 2 and pilot:
        expected = [(p["pageNumber"], p["text"], p["defaultNextPageNumber"], p["imageRef"]) for p in pilot["pages"]]
        expected_cover = pilot["coverRef"]
        expected_topics = pilot["topics"]
        expected_license = pilot["licenseNote"]
    else:
        raise ValueError("没有适用于此底本的下一版资料")

    if version == 1 and pilot:
        target = pilot
    else:
        pack = SEED / "library_upgrades" / f"{key}-v{version + 1}.json"
        if not pack.is_file():
            raise ValueError("没有适用于此底本的升级资料")
        target = json.loads(pack.read_text(encoding="utf-8"))
    observed = [(p["pageNumber"], p["text"], p["defaultNextPageNumber"], p["sourceImageRef"]) for p in detail["pages"]]
    if detail.get("licenseNote") != expected_license:
        raise ValueError("底本授权说明已变化，请重新核实使用范围")
    if (expected != observed or detail["branches"] or detail["ageBand"] != target["ageBand"]
            or sorted(detail["topics"]) != sorted(expected_topics)
            or target["title"] != detail["title"] or detail.get("upgradeCoverRef") != expected_cover):
        raise ValueError("当前版本与编辑底本不同，请核对书目、主题、封面、正文、页图与页序")
    return {key: value for key, value in target.items() if key != "coverRef"} | {
        "storybookId": detail["storybookId"],
        "upgrade": {"previousVersionId": detail["storyVersionId"], "coverRef": target["coverRef"]},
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
