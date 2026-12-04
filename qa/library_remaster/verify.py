"""Replay catalog upgrades through the admin and reader APIs on a fresh synthetic SQLite database."""
import argparse
import hashlib
import json
import sys
from contextlib import closing
from pathlib import Path
import sqlite3

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in ("backend", "backend/tests", "database")]
from import_seed import import_seed
from prepare_original_pilot import prepare
from test_admin_content import ADMIN, auth, editorial


def data(response, status=200):
    if response.status_code != status:
        raise RuntimeError(f"{response.request.method} {response.request.url.path}: {response.status_code} {response.text[:300]}")
    return response.json()["data"]


def new_session(parent, profile, version):
    result = data(parent.post("/api/v1/reading-sessions", headers=auth(parent), json={
        "storyVersionId": version, "childProfileId": profile, "mode": "PARENT_CHILD"}), 201)
    return result["readingSessionId"]


def detail(admin, version):
    return data(admin.get(f"{ADMIN}/story-versions/{version}"))


def switch(admin, version, previous, numbers=None):
    payload = {"status": "PUBLISHED", "expectedCurrentVersionId": previous}
    if numbers is not None:
        payload["reviewedPageNumbers"] = numbers
    return data(admin.patch(f"{ADMIN}/story-versions/{version}", headers=auth(admin), json=payload))


def media_digest(parent, ref):
    response = parent.get("/api/v1/media/" + ref)
    response.raise_for_status()
    assert response.headers["content-type"].startswith("image/"), ref
    return hashlib.sha256(response.content).hexdigest()


def compare_media(parent, version, package, *, preview=False):
    book = detail(parent, version) if preview else data(parent.get(f"/api/v1/story-versions/{version}"))
    if preview:
        assert book["status"] == "DRAFT"
        assert book["editionReview"]["previousVersionId"] == package["upgrade"]["previousVersionId"]
        assert book["storybookId"] == package["storybookId"]
        for field in ("title", "ageBand", "topics", "licenseNote"):
            assert book[field] == package[field], field
    assert len(book["pages"]) == len(package["pages"])
    cover = package["upgrade"]["coverRef"] if preview else package["coverRef"]
    pairs = [(book["coverRef"], cover)]
    for actual, expected in zip(book["pages"], package["pages"], strict=True):
        for field in ("pageNumber", "text", "defaultNextPageNumber"):
            assert actual[field] == expected[field], (book["title"], actual["pageNumber"], field)
        pairs.append((actual["imageRef"], expected["imageRef"]))
    digests = []
    for url, filename in pairs:
        response = parent.get("/api/v1/media/" + url)
        assert response.status_code == 200 and response.content == (ROOT / filename).read_bytes(), filename
        digests.append(hashlib.sha256(response.content).hexdigest())
    assert len(set(digests)) == len(pairs)
    return digests


def install(admin, old):
    draft = prepare(old)
    key = f"catalog-{old['storybookId']}-{old['storyVersionId']}-v{old['versionNumber'] + 1}"
    def post(status):
        return data(admin.post(ADMIN + "/storybooks", headers=auth(admin, key), json=draft), status)
    created = post(201)
    version = created["storyVersionId"]
    assert version == post(200)["storyVersionId"] and created["storybookId"] == old["storybookId"]
    compare_media(admin, version, draft, preview=True)
    data(admin.put(f"{ADMIN}/original-editions/{version}/review", headers=auth(admin), json={
        "qualityGrade": "A", "workStage": "REVIEW", "reviewNotes": "隔离演练：草稿元数据、全页正文及图片字节已核对。此记录仅用于测试。"}))
    switch(admin, version, old["storyVersionId"], [p["pageNumber"] for p in draft["pages"]])
    return version


def run(folder, only):
    folder.mkdir(exist_ok=False, parents=True)
    packs = sorted((ROOT / "data/seed/library_upgrades").glob("*.json"))
    if only:
        packs = [p for p in packs if p.stem in only]
    assert packs and (only or len(packs) == 20)
    historic = json.loads((ROOT / "data/seed/original_upgrade_pilots.json").read_text("utf-8"))
    receipts, errors = [], {}
    with pytest.MonkeyPatch.context() as patch:
        fixture = editorial.__wrapped__(folder, patch)
        try:
            admin, parent, db, _ = next(fixture)
            patch.setenv("ZHIYA_MEDIA_ROOT", str(ROOT / "knowledge-base_v2.5/图片"))
            assert import_seed(db)
            catalog = data(admin.get(ADMIN + "/original-editions", params={"pageSize": 50}))["items"]
            assert len(catalog) == 20
            profiles = {}
            for pack in packs:
                try:
                    book = json.loads(pack.read_text("utf-8"))
                    entry, = [x for x in catalog if x["title"] == book["title"]]
                    original = detail(admin, entry["storyVersionId"])
                    first = original["storyVersionId"]
                    book_id = original["storybookId"]
                    band = book["ageBand"]
                    if band not in profiles:
                        profiles[band] = data(parent.post("/api/v1/child-profiles", headers=auth(parent),
                            json={"ageBand": band, "preferredMinutes": 10}), 201)["childProfileId"]
                    profile = profiles[band]
                    old_session = new_session(parent, profile, first)
                    old_url = f"/api/v1/reading-sessions/{old_session}"
                    data(parent.post(old_url+"/events", headers=auth(parent), json={"eventType":"STARTED",
                         "clientEventId":"old-start","expectedRevision":0,"pageNumber":1}), 201)
                    baseline = data(parent.get(f"/api/v1/story-versions/{first}"))
                    original_media = {ref: media_digest(parent, ref)
                                      for ref in [baseline["coverRef"], *[p["imageRef"] for p in baseline["pages"]]]}
                    previous = first
                    if pack.stem.endswith("-v3"):
                        previous = install(admin, original)
                        prior, = [p for p in historic if p["title"] == book["title"]]
                        compare_media(parent, previous, prior)
                    current = install(admin, detail(admin, previous))
                    assert current != previous
                    digests = compare_media(parent, current, book)
                    switch(admin, previous, current)
                    assert detail(admin, previous)["status"] == "PUBLISHED"
                    switch(admin, current, previous)
                    assert detail(admin, current)["versionNumber"] == int(pack.stem.split("-v")[1])
                    assert data(parent.get(f"/api/v1/story-versions/{first}"))["pages"] == baseline["pages"]
                    for ref, digest in original_media.items():
                        assert media_digest(parent, ref) == digest
                    data(parent.post(old_url+"/events", headers=auth(parent), json={"eventType":"PAGE_CHANGED",
                        "clientEventId":"old-continue","expectedRevision":1,"pageNumber":2}), 201)
                    api_books = data(parent.get("/api/v1/storybooks", params={"pageSize":50}))["items"]
                    assert [b["storyVersionId"] for b in api_books if b["storybookId"] == book_id] == [current]
                    receipts.append(dict(key=pack.stem,title=book["title"],bookId=book_id,oldVersionId=first,
                        previousVersionId=previous,versionId=current,profileId=profile,oldSessionId=old_session,
                        desktopSessionId=new_session(parent,profile,current),mobileSessionId=new_session(parent,profile,current),
                        mediaSha256=digests,pages=len(book["pages"])))
                except Exception as exc:
                    errors[pack.stem] = str(exc) or repr(exc)
                (folder/"versions.json").write_text(json.dumps(receipts,ensure_ascii=False,indent=2),encoding="utf-8")
                (folder/"errors.json").write_text(json.dumps(errors,ensure_ascii=False,indent=2),encoding="utf-8")
                print(pack.stem, errors.get(pack.stem, "PASS"), flush=True)
            with closing(sqlite3.connect(db)) as conn:
                assert not conn.execute("PRAGMA foreign_key_check").fetchall()
                assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        finally:
            fixture.close()
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path,help="Must be a new directory, reserved for synthetic data.")
    parser.add_argument("--only",nargs="+")
    args=parser.parse_args()
    run(args.output, args.only)
