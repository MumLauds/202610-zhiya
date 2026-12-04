import sqlite3
import time
from contextlib import closing

from reading_fixtures import enter_child_mode, env, started_session

URL = "/api/v1/reading-history/books"
SESSIONS = "/api/v1/reading-history/sessions"


def test_history_groups_versions_before_paging_and_keeps_each_session(started_session, env):
    first, headers, path, sid = started_session
    _, other, _ = env
    second_profile = first.post("/api/v1/child-profiles", headers=headers, json={
        "ageBand": "AGE_4_5", "preferredMinutes": 15,
    }).json()["data"]["childProfileId"]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        profile, = db.execute("SELECT profile_id FROM reading_sessions WHERE id=?", (sid,)).fetchone()
        db.execute("UPDATE story_versions SET status='RETIRED' WHERE id=11")
        db.execute("""INSERT INTO story_versions
            (id,storybook_id,version_no,title,topics_json,age_min,age_max,license_note,status,
             reviewed_by_id,reviewed_at,created_at,branching) VALUES
             (12,1,2,'新版本','["互助","自然"]',3,5,'ok','PUBLISHED',1,1,1,0)""")
        for page in (1, 2, 3):
            db.execute("INSERT INTO story_pages(version_id,page_no,body_text,image_ref) VALUES(12,?,'页','none')", (page,))
        for _ in range(51):
            db.execute("""INSERT INTO reading_sessions(profile_id,version_id,mode,status,created_at)
                          VALUES (?,11,'PARENT_CHILD','CREATED',1)""", (profile,))
        later = 2100000000000
        detail_id = db.execute("""INSERT INTO reading_sessions(profile_id,version_id,current_page_no,mode,status,
            end_reason,visited_pages_json,start_page_number,carried_prefix_page_count,created_at,started_at,ended_at)
            VALUES (?,12,3,'PARENT_CHILD','FINISHED','USER_FINISH','[1,2,3]',3,2,?,?,?)""",
            (profile, later, later, later+600000)).lastrowid
        db.execute("INSERT INTO reading_reports (session_id,status,summary,activities_json,updated_at) VALUES (?,'READY','已读第三页。','[]',?)", (detail_id,later))
        for vid in (21,42):
            db.execute("INSERT INTO reading_sessions(profile_id,version_id,mode,status,created_at) VALUES (?,?,'PARENT_CHILD','CREATED',?)",
                       (second_profile,vid,later+600000))
    books = first.get(URL, params={"pageSize": 1}).json()["data"]
    assert [item["storybookId"] for item in books["items"]] == [2]
    assert books["hasMore"]
    assert books["summary"]["sessions"] == 54
    assert books["summary"]["books"] == 2
    assert books["summary"]["pages"] == 2
    assert books["summary"]["reports"] == 1
    assert books["summary"]["goalDaysMet"] == 1
    assert {t["topic"]: t["sessions"] for t in books["summary"]["topics"]} == {"互助": 53, "自然": 1, "动物": 1}
    book, = first.get(URL, params={"pageSize": 1,"page": 2}).json()["data"]["items"]
    assert (book["storybookId"], book["sessionCount"], book["pageCount"], book["title"]) == (1,53,2,"新版本")
    rows = []
    for page in (1, 2, 3):
        data = first.get(f"{URL}/1/sessions", params={"pageSize": 20,"page":page}).json()["data"]
        rows += data["items"]
        assert data["hasMore"] == (page < 3)
    assert len({row["readingSessionId"] for row in rows}) == len(rows) == 53
    assert rows[0]["readingSessionId"] == detail_id and rows[0]["summary"] == "已读第三页。"
    assert rows[0]["pageCount"] == 1
    assert first.get(URL, params={"status":"FINISHED"}).json()["data"]["summary"]["sessions"] == 1
    assert first.get(URL, params={"status":"other"}).status_code == 422
    assert other.get(URL).json()["data"]["items"] == []
    filtered = first.get(URL, params={"childProfileId": second_profile}).json()["data"]
    assert [row["storybookId"] for row in filtered["items"]] == [2]
    assert filtered["summary"]["sessions"] == 1
    assert first.get(f"{URL}/1/sessions", params={"childProfileId": second_profile}).json()["data"]["items"] == []
    timeline = first.get(SESSIONS, params={"childProfileId": profile, "pageSize": 1})
    assert timeline.headers["Cache-Control"] == "private, no-store"
    assert timeline.json()["data"]["hasMore"]
    assert timeline.json()["data"]["items"][0]["readingSessionId"] == detail_id
    oldest = first.get(SESSIONS, params={"childProfileId": profile, "pageSize": 1, "order": "asc"}).json()["data"]
    next_oldest = first.get(SESSIONS, params={"childProfileId": profile, "pageSize": 1, "order": "asc", "page": 2}).json()["data"]
    assert oldest["items"][0]["readingSessionId"] < next_oldest["items"][0]["readingSessionId"]
    matches = first.get(SESSIONS, params={"query": " 新版本 ", "status": "FINISHED"}).json()["data"]
    assert [row["readingSessionId"] for row in matches["items"]] == [detail_id]
    assert not matches["hasMore"]
    assert first.get(SESSIONS, params={"query": "新版本", "childProfileId": second_profile}).json()["data"]["items"] == []
    assert other.get(URL, params={"childProfileId":profile}).status_code == 404
    assert other.get(SESSIONS, params={"childProfileId": profile}).status_code == 404
    assert other.get(f"{URL}/1/sessions").json()["data"]["items"] == []
    enter_child_mode(first, 12)
    assert first.get(URL).status_code == 403
    assert first.get(SESSIONS).status_code == 403
    assert first.get(f"{URL}/1/sessions").status_code == 403


def test_growth_summary_counts_all_selected_records_and_refreshes_after_delete(started_session, env):
    first, headers, path, sid = started_session
    _, other, _ = env
    yesterday = (int(time.time()) // 86400 * 86400 - 86400 + 12 * 3600) * 1000
    with closing(sqlite3.connect(path)) as db, db:
        profile, = db.execute("SELECT profile_id FROM reading_sessions WHERE id=?", (sid,)).fetchone()
        db.execute("UPDATE reading_sessions SET created_at=?, started_at=? WHERE id=?", (yesterday, yesterday, sid))
        db.execute("UPDATE story_versions SET title=(SELECT title FROM story_versions WHERE id=11) WHERE id=21")
        db.execute("UPDATE story_versions SET status='PUBLISHED' WHERE id=42")
        deleted = db.execute("""INSERT INTO reading_sessions(profile_id,version_id,mode,status,current_page_no,
            visited_pages_json,created_at,started_at,ended_at,end_reason)
            VALUES (?,21,'PARENT_CHILD','FINISHED',1,'[1]',?,?,?,'USER_FINISH')""",
            (profile, yesterday, yesterday + 60000, yesterday + 120000)).lastrowid
        db.execute("""INSERT INTO reading_sessions(profile_id,version_id,mode,status,created_at)
            VALUES (?,42,'PARENT_CHILD','CREATED',?)""", (profile, yesterday))
    params = {"growth": "true", "childProfileId": profile, "pageSize": 1}
    data = first.get(URL, params=params).json()["data"]
    assert len(data["items"]) == 1 and data["hasMore"]
    totals = data["summary"]
    assert (totals["sessions"], totals["books"], totals["readBooks"], totals["pages"], totals["finished"]) == (3, 3, 2, 2, 1)
    assert (totals["finishedLast7Days"], totals["readingLast30Days"], totals["commonStartHour"]) == (1, 2, 20)
    assert totals["statusCounts"] == {"CREATED": 1, "FINISHED": 1, "IN_PROGRESS": 1}
    assert {book["storybookId"] for book in totals["topBooks"]} == {1, 2}
    assert len({book["title"] for book in totals["topBooks"]}) == 1
    assert first.get(URL, params=params | {"page": 2}).json()["data"].get("summary") is None
    assert other.get(URL, params=params).status_code == 404
    assert other.get(URL, params={"growth": "true"}).json()["data"]["summary"]["topBooks"] == []
    response = first.delete(f"/api/v1/reading-sessions/{deleted}", headers=headers)
    assert response.is_success, response.text
    after = first.get(URL, params=params).json()["data"]["summary"]
    assert (after["sessions"], after["readBooks"], after["pages"], after["finishedLast7Days"]) == (2, 1, 1, 0)
    assert after["commonStartHour"] is None
    assert first.get(f"{URL}/2/sessions", params={"childProfileId": profile}).json()["data"]["items"] == []
