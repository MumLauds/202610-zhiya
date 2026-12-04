"""Synthetic editorial fixtures for the old and structured report projections."""

import json
import sqlite3
from contextlib import closing

import pytest

from app.services.reading_report_content import report_context, selected_content
from app.services.reading_reports import answer_based_report, fact_summary, validated_summary

STORIES = [
    ("小兔借伞", "小兔在门口撑起蓝伞。", "好朋友并排走过水洼。", "伞尖上的雨滴停了。", "ACT"),
    ("田里的种子", "明明把种子放进泥土。", "她提起水壶浇了一点水。", "第二天种子冒出小芽。", "DRAW"),
    ("石头桥", "小熊把圆石头摆在溪边。", "小鹿把扁石头放进浅水。", "大家沿着石头走过小溪。", "LOOK"),
    ("纸船旅行", "爸爸和小雨折了纸船。", "小雨把纸船放在水盆里。", "纸船停在水盆另一边。", "TALK"),
    ("蜗牛回家", "蜗牛沿着叶子的边缘爬。", "它从大叶子爬上矮树枝。", "蜗牛在枝头的叶子下休息。", "LOOK"),
    ("小熊面包铺", "小熊把面团揉成圆球。", "小熊把烤好的面包摆上桌。", "朋友们各选了一块面包。", "ACT"),
    ("风里的围巾", "风把黄色围巾吹到矮篱笆上。", "小猫找到了围巾露出来的一角。", "小猫把围巾交还给小羊。", "DRAW"),
    ("灯下的影子", "米米把玩具兔放在灯前。", "墙上的影子比玩具兔大。", "米米把玩具兔挪近了墙。", "LOOK"),
    ("秋天的篮子", "奶奶带着圆篮子走到树下。", "孩子捡起一片红叶子。", "奶奶和孩子把叶子摆成一条路。", "TALK"),
    ("门口的脚印", "小狗看见门口有泥脚印。", "它顺着脚印找到了来访的小鸭。", "小鸭站在门口抖掉了水珠。", "ACT"),
]
SCENARIOS = ("静静读完", "读到第二页并作答", "选择分支并回看")


def compare(story, scenario):
    name, first, middle, last, activity = story
    age = ("AGE_3_4", "AGE_4_5", "AGE_5_6")[SCENARIOS.index(scenario)]
    path = [1, 2, 3] if scenario == SCENARIOS[0] else [1, 2] if scenario == SCENARIOS[1] else [1, 3, 1]
    quote = "我想试试看这个办法"
    marks = {
        SCENARIOS[0]: [],
        SCENARIOS[1]: [(11, 1, 2, "QUESTION", None, "接下来你希望发生什么？", "SUCCESS"),
                       (12, 1, 2, "ANSWER", quote, None, "SUCCESS")],
        SCENARIOS[2]: [(11, 1, 1, "STARTED", None, None, "SUCCESS"),
                       (12, 1, 1, "BRANCH_CHOSEN", None, None, "SUCCESS"),
                       (13, 1, 3, "ASK", "为什么它要这样做", None, "SUCCESS"),
                       (14, 1, 1, "PAGE_CHANGED", None, None, "SUCCESS")],
    }[scenario]
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("""
            CREATE TABLE story_versions(id, storybook_id, title);
            CREATE TABLE story_pages(version_id, page_no, body_text);
            CREATE TABLE story_branches(id, version_id, next_page_no);
            INSERT INTO story_branches VALUES (1, 1, 3);
            CREATE TABLE child_profiles(id, age_band);
            CREATE TABLE interaction_events(id, session_id, version_id DEFAULT 1, page_no, event_type, input_text, output_text, result_status, branch_id);
        """)
        db.execute("INSERT INTO story_versions VALUES (1,1,?)", (name,))
        db.execute("INSERT INTO child_profiles VALUES (1,?)", (age,))
        db.executemany("INSERT INTO story_pages VALUES (1,?,?)", enumerate([first, middle, last], 1))
        db.executemany("""INSERT INTO interaction_events(id,session_id,page_no,event_type,input_text,output_text,result_status)
                        VALUES (?,?,?,?,?,?,?)""",
                       [*marks, (99, 2, 1, "ANSWER", "另一个档案的回答", None, "SUCCESS")])
        db.execute("UPDATE interaction_events SET branch_id=1 WHERE event_type='BRANCH_CHOSEN'")
        context = report_context(db, {"id": 1, "version_id": 1, "profile_id": 1, "mode": "PARENT_CHILD",
                                      "started_at": 1000}, path, 421000)
    choice = {
        "beats": [block["id"] for block in context.blocks],
        "questionId": context.questions[-1]["id"], "activity": activity, "activityPage": path[-1],
    }
    if marks:
        choice["momentEventId"] = 12
    if scenario == SCENARIOS[2]:
        choice["observationEventIds"] = [13, 14]
    old_moment = [first, middle, last][path[-1] - 1].rstrip("。")
    old, _ = validated_summary(json.dumps({"suggestionId": "NONE", "storyMoment": old_moment}),
                               fact_summary(path), context.page_texts)
    new = selected_content(json.dumps(choice), context)
    return name, path, old, new, context, choice


@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.parametrize("story", STORIES, ids=[row[0] for row in STORIES])
def test_editorial_comparison_has_only_visited_story_and_owned_evidence(story, scenario):
    name, path, old, new, context, choice = compare(story, scenario)
    assert old.startswith("本次共读阅读了第 ")
    assert new is not None
    assert new["storyRecap"] == "".join(story[page] for page in dict.fromkeys(path))
    assert new["facts"]["visitedPages"] == len(set(path))
    assert new["nextConversation"]["relatedPageNumbers"][0] in path
    assert "接下来你希望发生什么" not in new["nextConversation"]["question"]
    assert new["familyActivity"]["relatedPageNumbers"] == [path[-1]]
    assert len(new["familyActivity"]["steps"]) == 2
    assert new["facts"]["durationSeconds"] == 420
    assert "另一个档案的回答" not in json.dumps(new, ensure_ascii=False)
    assert "我想试试看这个办法" not in context.prompt_context()
    assert "为什么它要这样做" not in context.prompt_context()
    if scenario == SCENARIOS[0]:
        assert new["readingMoments"] == new["observations"] == []
    elif scenario == SCENARIOS[1]:
        assert new["readingMoments"][0]["quote"] == "我想试试看这个办法"
        assert new["facts"]["yayaQuestions"] == 1
    else:
        assert [item["evidenceEventId"] for item in new["observations"]] == [13, 14]
    assert selected_content(json.dumps(choice | {"momentEventId": 99}), context) is None


def test_report_counts_saved_followups_and_does_not_quote_filtered_answers():
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE story_versions(id, storybook_id, title);
            CREATE TABLE story_pages(version_id, page_no, body_text);
            CREATE TABLE story_branches(id, version_id, next_page_no);
            CREATE TABLE child_profiles(id, age_band);
            CREATE TABLE interaction_events(id, session_id, version_id, page_no, event_type, input_text,
                                            output_text, result_status, branch_id);
            INSERT INTO story_versions VALUES (1,1,'雨伞');
            INSERT INTO story_pages VALUES (1,1,'小兔在门口撑起蓝伞。');
            INSERT INTO interaction_events VALUES (1,1,1,1,'ANSWER','小兔在门口','接下来你希望发生什么？','SUCCESS',NULL);
            INSERT INTO interaction_events VALUES (2,1,1,1,'ASK',NULL,'请家长来帮忙。','FALLBACK',NULL);
        """)
        session = {"id": 1, "version_id": 1, "profile_id": 1, "mode": "PARENT_CHILD", "started_at": 1000}
        content = report_context(db, session, [1], 2000)
        assert content.facts["yayaQuestions"] == 1
        assert all("接下来你希望发生什么" not in item["question"] for item in content.questions)
        assert content.facts["interactions"] == 1
        assert 2 not in content.events
        db.execute("UPDATE interaction_events SET input_text='我的密码是123456' WHERE id=1")
        assert answer_based_report(db, session, [1]) is None
