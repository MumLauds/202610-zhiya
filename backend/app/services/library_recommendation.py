"""Ground memory-based recommendations in published library topic tags."""

import json

from app.services.yaya_memory.validator import safe_text

# Seed catalog themes are broader than the words children use. A mapped theme
# requires the actual subject in the title or a published page as well.
SUBJECT_THEMES = {"森林": ("自然观察", "勇气"), "冒险": ("勇气",), "鲸鱼": ("自然观察",)}

AGES = {"AGE_3_4": (3, 4), "AGE_4_5": (4, 5), "AGE_5_6": (5, 6)}


def match_interest(db, profile_id, memories):
    interests = [value for _, _, kind, value in memories if kind in {"INTEREST", "STORY_PREFERENCE"}]
    if not interests:
        return None
    profile = db.execute("SELECT age_band FROM child_profiles WHERE id=?", (profile_id,)).fetchone()
    if not profile or profile[0] not in AGES:
        return None
    low, high = AGES[profile[0]]
    queries = []
    for order, interest in enumerate(interests):
        queries.append([order, interest, None, None])
        for subject, themes in SUBJECT_THEMES.items():
            if subject in interest:
                queries.extend([order, interest, subject, theme] for theme in themes)
    rows = db.execute("""WITH wants AS (
            SELECT json_extract(value,'$[0]') AS rank, json_extract(value,'$[1]') AS interest,
                   json_extract(value,'$[2]') AS subject, json_extract(value,'$[3]') AS theme
            FROM json_each(?))
        SELECT v.id, v.storybook_id, v.title, w.interest
        FROM story_versions v JOIN storybooks b ON b.id=v.storybook_id
        JOIN json_each(v.topics_json) topic CROSS JOIN wants w
        WHERE b.source_type='LIBRARY' AND v.status='PUBLISHED' AND v.age_min<=? AND v.age_max>=?
          AND EXISTS (SELECT 1 FROM story_pages p WHERE p.version_id=v.id AND p.page_no=1)
          AND topic.type='text' AND length(trim(topic.value))>0 AND (
              (w.subject IS NULL AND instr(w.interest,trim(topic.value))>0)
              OR (w.theme=topic.value AND (instr(v.title,w.subject)>0 OR EXISTS (
                    SELECT 1 FROM story_pages p WHERE p.version_id=v.id AND instr(p.body_text,w.subject)>0))))
        ORDER BY w.rank, w.subject IS NOT NULL, length(trim(topic.value)) DESC, v.storybook_id, v.version_no DESC""",
        (json.dumps(queries, ensure_ascii=False), high, low))
    for version, book, title, interest in rows:
        if safe_text(title):
            return interest, {"storybookId": book, "storyVersionId": version, "title": title}
    return None
