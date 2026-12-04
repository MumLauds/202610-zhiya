CREATE TABLE IF NOT EXISTS library_edition_reviews (
    version_id INTEGER PRIMARY KEY REFERENCES story_versions(id),
    previous_version_id INTEGER REFERENCES story_versions(id),
    cover_ref TEXT,
    quality_grade TEXT CHECK (quality_grade IN ('A','B','C')),
    work_stage TEXT NOT NULL DEFAULT 'ASSESSMENT' CHECK (work_stage IN ('ASSESSMENT','SCRIPT','ART','REVIEW')),
    review_notes TEXT NOT NULL DEFAULT '',
    CHECK (previous_version_id IS NULL OR previous_version_id <> version_id),
    CHECK ((previous_version_id IS NULL) = (cover_ref IS NULL))
) STRICT;
