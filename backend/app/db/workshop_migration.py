"""Install the durable queue in an existing database inside the caller's startup transaction."""

# Frozen first-release schema. The upgrade test checks it against a freshly initialized database.
TABLE = """CREATE TABLE IF NOT EXISTS workshop_generation_jobs (
    id INTEGER PRIMARY KEY REFERENCES request_executions(id) ON DELETE CASCADE,
    guardian_session_id INTEGER REFERENCES auth_sessions(id) ON DELETE SET NULL,
    request_id TEXT NOT NULL,
    phase TEXT NOT NULL CHECK (phase IN ('TEXT','IMAGE','FINALIZE','DONE')),
    art_mode TEXT NOT NULL CHECK (art_mode IN ('TEMPLATE','AI','NOT_CONFIGURED','CAST_MISMATCH','PROVIDER_UNAVAILABLE')),
    payload_json TEXT,
    draft_json TEXT,
    images_json TEXT NOT NULL DEFAULT '[]',
    total_pages INTEGER NOT NULL CHECK (total_pages BETWEEN 1 AND 6),
    decision_page INTEGER,
    new_page_count INTEGER NOT NULL CHECK (new_page_count BETWEEN 1 AND 6),
    completed_images INTEGER NOT NULL DEFAULT 0,
    text_attempts INTEGER NOT NULL DEFAULT 0,
    image_attempts INTEGER NOT NULL DEFAULT 0,
    unconfirmed_calls INTEGER NOT NULL DEFAULT 0,
    prompt_tokens INTEGER CHECK (prompt_tokens BETWEEN 0 AND 1000000),
    completion_tokens INTEGER CHECK (completion_tokens BETWEEN 0 AND 1000000),
    lease TEXT,
    lease_until INTEGER NOT NULL DEFAULT 0,
    dispatched INTEGER NOT NULL DEFAULT 0 CHECK (dispatched IN (0,1)),
    finalize_retries INTEGER NOT NULL DEFAULT 0 CHECK (finalize_retries IN (0,1)),
    text_diagnostics_json TEXT,
    page_results_json TEXT NOT NULL DEFAULT '[]',
    retry_specs_json TEXT,
    retry_page INTEGER
) STRICT"""
INDEX = """CREATE INDEX IF NOT EXISTS idx_workshop_jobs_ready ON workshop_generation_jobs(lease_until, id) WHERE phase <> 'DONE'"""
RETRY_INDEX = """CREATE INDEX IF NOT EXISTS idx_workshop_jobs_retry ON workshop_generation_jobs(lease_until, id) WHERE retry_page IS NOT NULL"""


def migrate_workshop_jobs(db):
    db.execute("""CREATE TABLE IF NOT EXISTS illustration_probe (
        id INTEGER PRIMARY KEY CHECK (id=1), config_hash TEXT NOT NULL, started_at INTEGER NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('CONFIGURED','AVAILABLE','UNAVAILABLE'))
    ) STRICT""")
    db.execute(TABLE)
    columns = {row[1] for row in db.execute("PRAGMA table_info(workshop_generation_jobs)")}
    for name, definition in (
        ("text_diagnostics_json", "TEXT"),
        ("page_results_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("retry_specs_json", "TEXT"),
        ("retry_page", "INTEGER"),
    ):
        if name not in columns:
            db.execute(f"ALTER TABLE workshop_generation_jobs ADD COLUMN {name} {definition}")
    db.execute(INDEX)
    db.execute(RETRY_INDEX)
