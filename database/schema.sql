-- Field dictionary and indexes: database design v1.1, sections 4.3.1–4.3.8.
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY CHECK (id BETWEEN 1 AND 9007199254740991),
    account TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('GUARDIAN', 'ADMIN')),
    created_at INTEGER NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS auth_sessions (
    id INTEGER PRIMARY KEY CHECK (id BETWEEN 1 AND 9007199254740991),
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    token_digest TEXT NOT NULL UNIQUE,
    expires_at INTEGER NOT NULL,
    revoked_at INTEGER,
    authenticated_at INTEGER
) STRICT;

CREATE TABLE IF NOT EXISTS child_profiles (
    id INTEGER PRIMARY KEY CHECK (id BETWEEN 1 AND 9007199254740991),
    guardian_id INTEGER NOT NULL REFERENCES accounts(id),
    nickname TEXT,
    age_band TEXT NOT NULL CHECK (age_band IN ('AGE_3_4', 'AGE_4_5', 'AGE_5_6')),
    interests_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(interests_json) AND json_type(interests_json) = 'array'),
    preferred_minutes INTEGER NOT NULL CHECK (preferred_minutes BETWEEN 1 AND 30),
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS storybooks (
    id INTEGER PRIMARY KEY CHECK (id BETWEEN 1 AND 9007199254740991),
    owner_guardian_id INTEGER REFERENCES accounts(id),
    source_type TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    CHECK ((source_type = 'LIBRARY' AND owner_guardian_id IS NULL)
        OR (source_type = 'ORIGINAL' AND owner_guardian_id IS NOT NULL))
) STRICT;

CREATE TABLE IF NOT EXISTS story_versions (
    id INTEGER PRIMARY KEY CHECK (id BETWEEN 1 AND 9007199254740991),
    storybook_id INTEGER NOT NULL REFERENCES storybooks(id),
    version_no INTEGER NOT NULL CHECK (version_no > 0),
    title TEXT NOT NULL,
    topics_json TEXT NOT NULL CHECK (json_valid(topics_json) AND json_type(topics_json) = 'array'),
    age_min INTEGER NOT NULL CHECK (age_min >= 3),
    age_max INTEGER NOT NULL CHECK (age_max BETWEEN age_min AND 6),
    source_ref TEXT,
    license_note TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN (
        'DRAFT', 'CHECK_FAILED', 'PENDING_REVIEW', 'APPROVED_PRIVATE', 'PUBLISHED', 'RETIRED', 'WITHDRAWN'
    )),
    reviewed_by_id INTEGER REFERENCES accounts(id),
    reviewed_at INTEGER,
    created_at INTEGER NOT NULL,
    source_version_id INTEGER REFERENCES story_versions(id),
    source_session_id INTEGER REFERENCES reading_sessions(id),
    source_revision INTEGER CHECK (source_revision >= 0),
    source_page_no INTEGER CHECK (source_page_no > 0),
    resume_page_no INTEGER CHECK (resume_page_no > 0),
    source_visited_pages_json TEXT CHECK (
        source_visited_pages_json IS NULL OR (
            json_valid(source_visited_pages_json) AND json_type(source_visited_pages_json) = 'array'
        )
    ),
    branching INTEGER NOT NULL CHECK (branching IN (0, 1)),
    approved_page_media_json TEXT CHECK (approved_page_media_json IS NULL OR
        (json_valid(approved_page_media_json) AND json_type(approved_page_media_json) = 'object')),
    UNIQUE (storybook_id, version_no),
    CHECK (status NOT IN ('APPROVED_PRIVATE', 'PUBLISHED')
        OR (reviewed_by_id IS NOT NULL AND reviewed_at IS NOT NULL)),
    CHECK (
        (source_version_id IS NULL AND source_session_id IS NULL AND source_revision IS NULL
            AND source_page_no IS NULL AND resume_page_no IS NULL AND source_visited_pages_json IS NULL)
        OR
        (source_version_id IS NOT NULL AND source_session_id IS NOT NULL AND source_revision IS NOT NULL
            AND source_page_no IS NOT NULL AND resume_page_no IS NOT NULL AND source_visited_pages_json IS NOT NULL)
    )
) STRICT;

CREATE TABLE IF NOT EXISTS story_pages (
    version_id INTEGER NOT NULL REFERENCES story_versions(id),
    page_no INTEGER NOT NULL CHECK (page_no > 0),
    body_text TEXT NOT NULL,
    image_ref TEXT NOT NULL,
    audio_ref TEXT,
    image_license_note TEXT,
    default_next_page_number INTEGER,
    PRIMARY KEY (version_id, page_no),
    FOREIGN KEY (version_id, default_next_page_number)
        REFERENCES story_pages(version_id, page_no) DEFERRABLE INITIALLY DEFERRED
) STRICT;

CREATE TABLE IF NOT EXISTS story_branches (
    id INTEGER PRIMARY KEY CHECK (id BETWEEN 1 AND 9007199254740991),
    version_id INTEGER NOT NULL REFERENCES story_versions(id),
    from_page_no INTEGER NOT NULL,
    next_page_no INTEGER NOT NULL,
    choice_label TEXT NOT NULL,
    review_status TEXT NOT NULL CHECK (review_status IN ('PENDING', 'APPROVED', 'REJECTED')),
    UNIQUE (id, version_id, from_page_no),
    UNIQUE (version_id, from_page_no, choice_label),
    FOREIGN KEY (version_id, from_page_no) REFERENCES story_pages(version_id, page_no),
    FOREIGN KEY (version_id, next_page_no) REFERENCES story_pages(version_id, page_no)
) STRICT;

CREATE TABLE IF NOT EXISTS child_grants (
    id INTEGER PRIMARY KEY CHECK (id BETWEEN 1 AND 9007199254740991),
    profile_id INTEGER NOT NULL REFERENCES child_profiles(id),
    issued_by_session_id INTEGER NOT NULL UNIQUE REFERENCES auth_sessions(id),
    token_digest TEXT NOT NULL UNIQUE,
    issued_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL CHECK (expires_at - issued_at BETWEEN 60000 AND 1800000),
    revoked_at INTEGER,
    UNIQUE (id, profile_id)
) STRICT;

CREATE TABLE IF NOT EXISTS child_grant_books (
    grant_id INTEGER NOT NULL REFERENCES child_grants(id),
    version_id INTEGER NOT NULL REFERENCES story_versions(id),
    PRIMARY KEY (grant_id, version_id)
) STRICT;

CREATE TABLE IF NOT EXISTS reading_sessions (
    id INTEGER PRIMARY KEY CHECK (id BETWEEN 1 AND 9007199254740991),
    profile_id INTEGER NOT NULL REFERENCES child_profiles(id),
    version_id INTEGER NOT NULL REFERENCES story_versions(id),
    grant_id INTEGER,
    current_page_no INTEGER,
    mode TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('CREATED', 'IN_PROGRESS', 'FINISHED', 'INTERRUPTED')),
    end_reason TEXT,
    revision INTEGER NOT NULL DEFAULT 0 CHECK (revision >= 0),
    visited_pages_json TEXT NOT NULL DEFAULT '[]' CHECK (
        json_valid(visited_pages_json) AND json_type(visited_pages_json) = 'array'
    ),
    source_reading_session_id INTEGER UNIQUE REFERENCES reading_sessions(id) ON DELETE SET NULL,
    start_page_number INTEGER NOT NULL DEFAULT 1,
    carried_prefix_page_count INTEGER NOT NULL DEFAULT 0
        CHECK (carried_prefix_page_count >= 0 AND carried_prefix_page_count < start_page_number),
    created_at INTEGER NOT NULL,
    started_at INTEGER,
    ended_at INTEGER,
    UNIQUE (id, version_id),
    FOREIGN KEY (grant_id, profile_id) REFERENCES child_grants(id, profile_id),
    FOREIGN KEY (grant_id, version_id) REFERENCES child_grant_books(grant_id, version_id),
    FOREIGN KEY (version_id, current_page_no) REFERENCES story_pages(version_id, page_no),
    FOREIGN KEY (version_id, start_page_number) REFERENCES story_pages(version_id, page_no),
    CHECK ((mode = 'PARENT_CHILD' AND grant_id IS NULL) OR (mode = 'CHILD_SOLO' AND grant_id IS NOT NULL)),
    CHECK (source_reading_session_id IS NULL OR source_reading_session_id <> id),
    CHECK (status <> 'CREATED' OR started_at IS NULL),
    CHECK (status <> 'IN_PROGRESS' OR started_at IS NOT NULL),
    CHECK (started_at IS NULL OR current_page_no IS NOT NULL),
    CHECK (
        (status IN ('CREATED', 'IN_PROGRESS') AND end_reason IS NULL AND ended_at IS NULL)
        OR (status = 'FINISHED' AND ended_at IS NOT NULL AND end_reason IS NOT NULL
            AND end_reason IN ('USER_FINISH', 'TIME_LIMIT', 'CONTINUED'))
        OR (status = 'INTERRUPTED' AND ended_at IS NOT NULL AND end_reason IS NOT NULL
            AND end_reason IN ('USER_CANCEL', 'GRANT_REVOKED', 'CONTENT_WITHDRAWN'))
    )
) STRICT;

CREATE TABLE IF NOT EXISTS interaction_events (
    id INTEGER PRIMARY KEY CHECK (id BETWEEN 1 AND 9007199254740991),
    session_id INTEGER NOT NULL,
    version_id INTEGER NOT NULL,
    request_key TEXT CHECK (length(request_key) BETWEEN 1 AND 64),
    request_digest TEXT NOT NULL,
    response_json TEXT NOT NULL CHECK (json_valid(response_json) AND json_type(response_json) = 'object'),
    page_no INTEGER NOT NULL,
    branch_id INTEGER,
    event_type TEXT NOT NULL CHECK (event_type IN (
        'STARTED', 'PAGE_CHANGED', 'QUESTION', 'ANSWER', 'ASK', 'FEEDBACK', 'BRANCH_CHOSEN'
    )),
    feedback TEXT CHECK (feedback IN ('UNDERSTOOD', 'NOT_UNDERSTOOD', 'SKIPPED')),
    input_text TEXT CHECK (length(trim(input_text)) BETWEEN 1 AND 200),
    output_text TEXT,
    strategy_type TEXT,
    result_status TEXT NOT NULL CHECK (result_status IN ('SUCCESS', 'FALLBACK', 'FAILED')),
    error_code TEXT,
    revision_after INTEGER NOT NULL CHECK (revision_after >= 0),
    created_at INTEGER NOT NULL,
    UNIQUE (session_id, request_key),
    CHECK (request_key IS NOT NULL OR event_type = 'STARTED'),
    FOREIGN KEY (session_id, version_id) REFERENCES reading_sessions(id, version_id),
    FOREIGN KEY (version_id, page_no) REFERENCES story_pages(version_id, page_no),
    FOREIGN KEY (branch_id, version_id, page_no) REFERENCES story_branches(id, version_id, from_page_no)
) STRICT;

CREATE TABLE IF NOT EXISTS reading_reports (
    session_id INTEGER PRIMARY KEY REFERENCES reading_sessions(id),
    status TEXT NOT NULL CHECK (status IN ('PENDING', 'READY', 'FAILED')),
    summary TEXT,
    activities_json TEXT CHECK (activities_json IS NULL OR
        (json_valid(activities_json) AND json_type(activities_json) = 'array')),
    updated_at INTEGER NOT NULL,
    details_json TEXT CHECK (details_json IS NULL OR (json_valid(details_json) AND json_type(details_json) = 'object')),
    CHECK (status <> 'READY' OR summary IS NOT NULL)
) STRICT;

CREATE TABLE IF NOT EXISTS request_executions (
    id INTEGER PRIMARY KEY CHECK (id BETWEEN 1 AND 9007199254740991),
    owner_account_id INTEGER NOT NULL REFERENCES accounts(id),
    session_id INTEGER REFERENCES reading_sessions(id),
    scope_type TEXT NOT NULL CHECK (scope_type IN ('SESSION_EVENT', 'STORY_GENERATION', 'SESSION_CREATE')),
    scope_id INTEGER NOT NULL,
    client_request_id TEXT NOT NULL CHECK (length(client_request_id) BETWEEN 1 AND 64),
    request_digest TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('RUNNING', 'SUCCEEDED', 'FAILED', 'UNKNOWN')),
    execution_token TEXT NOT NULL,
    started_at INTEGER NOT NULL,
    deadline_at INTEGER NOT NULL CHECK (deadline_at > started_at),
    completed_at INTEGER,
    response_status INTEGER,
    response_body TEXT CHECK (response_body IS NULL OR
        (json_valid(response_body) AND json_type(response_body) = 'object')),
    source_reading_session_id INTEGER REFERENCES reading_sessions(id) ON DELETE CASCADE,
    UNIQUE (scope_type, scope_id, client_request_id),
    CHECK (
        (scope_type = 'SESSION_EVENT' AND session_id IS NOT NULL AND scope_id = session_id)
        OR (scope_type <> 'SESSION_EVENT' AND session_id IS NULL AND scope_id = owner_account_id)
    ),
    CHECK (status = 'RUNNING' OR
        (completed_at IS NOT NULL AND response_status IS NOT NULL AND response_body IS NOT NULL))
) STRICT;

-- The execution owns the job and all private intermediate data, including continuation cleanup.
CREATE TABLE IF NOT EXISTS workshop_generation_jobs (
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
) STRICT;
CREATE INDEX IF NOT EXISTS idx_workshop_jobs_ready ON workshop_generation_jobs(lease_until, id) WHERE phase <> 'DONE';
CREATE INDEX IF NOT EXISTS idx_workshop_jobs_retry ON workshop_generation_jobs(lease_until, id) WHERE retry_page IS NOT NULL;

CREATE TABLE IF NOT EXISTS knowledge_items (
    id INTEGER PRIMARY KEY CHECK (id BETWEEN 1 AND 9007199254740991),
    version_no INTEGER NOT NULL CHECK (version_no > 0),
    item_key TEXT NOT NULL,
    title TEXT NOT NULL,
    source_title TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    locator TEXT NOT NULL,
    age_band TEXT CHECK (age_band IN ('AGE_3_4', 'AGE_4_5', 'AGE_5_6')),
    topics_json TEXT NOT NULL CHECK (json_valid(topics_json) AND json_type(topics_json) = 'array'),
    task_types_json TEXT NOT NULL CHECK (json_valid(task_types_json) AND json_type(task_types_json) = 'array'),
    content TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('DRAFT', 'APPROVED', 'RETIRED')),
    reviewed_at INTEGER,
    created_at INTEGER NOT NULL,
    UNIQUE (item_key, version_no),
    CHECK (status <> 'APPROVED' OR reviewed_at IS NOT NULL)
) STRICT;

CREATE TABLE IF NOT EXISTS admin_write_receipts (
    admin_id INTEGER NOT NULL REFERENCES accounts(id),
    request_key TEXT NOT NULL CHECK (length(request_key) BETWEEN 1 AND 64),
    digest TEXT NOT NULL,
    response_json TEXT NOT NULL CHECK (json_valid(response_json)),
    PRIMARY KEY (admin_id, request_key)
) STRICT;

CREATE TABLE IF NOT EXISTS illustration_probe (
    id INTEGER PRIMARY KEY CHECK (id=1), config_hash TEXT NOT NULL, started_at INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('CONFIGURED','AVAILABLE','UNAVAILABLE'))
) STRICT;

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

CREATE TABLE IF NOT EXISTS admin_audit_events (
    id INTEGER PRIMARY KEY,
    admin_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    resource_id INTEGER NOT NULL,
    request_id TEXT NOT NULL,
    occurred_at INTEGER NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome = 'SUCCESS')
) STRICT;

CREATE TABLE IF NOT EXISTS event_evidence (
    event_id INTEGER NOT NULL REFERENCES interaction_events(id),
    knowledge_item_id INTEGER NOT NULL REFERENCES knowledge_items(id),
    rank_no INTEGER NOT NULL CHECK (rank_no > 0),
    PRIMARY KEY (event_id, knowledge_item_id),
    UNIQUE (event_id, rank_no)
) STRICT;

CREATE INDEX IF NOT EXISTS idx_child_profiles_guardian ON child_profiles(guardian_id);
CREATE INDEX IF NOT EXISTS idx_admin_audit_request ON admin_audit_events(request_id);
CREATE INDEX IF NOT EXISTS idx_reading_sessions_profile_created ON reading_sessions(profile_id, created_at, id);
CREATE INDEX IF NOT EXISTS idx_interaction_events_session_created ON interaction_events(session_id, created_at, id);
CREATE INDEX IF NOT EXISTS idx_story_versions_status_age ON story_versions(status, age_min, age_max);
CREATE INDEX IF NOT EXISTS idx_request_executions_status_deadline ON request_executions(status, deadline_at);
CREATE UNIQUE INDEX IF NOT EXISTS uq_story_versions_active ON story_versions(storybook_id)
    WHERE status IN ('PUBLISHED', 'APPROVED_PRIVATE');
CREATE UNIQUE INDEX IF NOT EXISTS uq_knowledge_items_active ON knowledge_items(item_key)
    WHERE status = 'APPROVED';

-- H10-A1 additive device schema (synchronized with app/db/device_migration.py).
CREATE TABLE IF NOT EXISTS device_auth_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0,1)),
    auth_epoch INTEGER NOT NULL DEFAULT 0 CHECK (auth_epoch >= 0),
    key_version TEXT CHECK (key_version IS NULL OR length(key_version) = 64),
    CHECK (enabled = 0 OR key_version IS NOT NULL)
) STRICT;
INSERT OR IGNORE INTO device_auth_state(id) VALUES (1);
CREATE TABLE IF NOT EXISTS device_pairings (
    pairing_id TEXT PRIMARY KEY NOT NULL CHECK (length(pairing_id) BETWEEN 16 AND 64),
    generation TEXT NOT NULL UNIQUE CHECK (length(generation) BETWEEN 16 AND 64),
    guardian_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    issued_by_session_id INTEGER NOT NULL REFERENCES auth_sessions(id) ON DELETE CASCADE,
    profile_id INTEGER NOT NULL REFERENCES child_profiles(id) ON DELETE CASCADE,
    session_id INTEGER NOT NULL REFERENCES reading_sessions(id) ON DELETE CASCADE,
    version_id INTEGER NOT NULL REFERENCES story_versions(id) ON DELETE CASCADE,
    device_id TEXT NOT NULL CHECK (length(device_id) BETWEEN 16 AND 64),
    commitment TEXT NOT NULL CHECK (length(commitment) = 43),
    code_digest TEXT CHECK (code_digest IS NULL OR length(code_digest) = 64),
    token_digest TEXT CHECK (token_digest IS NULL OR length(token_digest) = 64),
    status TEXT NOT NULL CHECK (status IN ('PENDING','ACTIVE','EXPIRED','REVOKED')),
    auth_epoch INTEGER NOT NULL CHECK (auth_epoch >= 0),
    created_at INTEGER NOT NULL,
    code_expires_at INTEGER NOT NULL CHECK (code_expires_at > created_at AND code_expires_at-created_at <= 120000),
    claimed_at INTEGER,
    token_expires_at INTEGER,
    terminal_at INTEGER,
    terminal_reason TEXT CHECK (terminal_reason IN ('EXPIRED','CANCELLED','UPSTREAM','DISABLED','KEY_ROTATED','RESTORED','ATTEMPTS_EXHAUSTED')),
    failed_attempts INTEGER NOT NULL DEFAULT 0 CHECK (failed_attempts BETWEEN 0 AND 5),
    CHECK ((claimed_at IS NULL AND token_expires_at IS NULL) OR
           (claimed_at IS NOT NULL AND token_expires_at IS NOT NULL AND claimed_at >= created_at AND
            claimed_at < code_expires_at AND token_expires_at > claimed_at AND token_expires_at-claimed_at <= 900000)),
    CHECK ((status = 'PENDING' AND code_digest IS NOT NULL AND token_digest IS NULL AND claimed_at IS NULL AND terminal_at IS NULL AND terminal_reason IS NULL)
        OR (status = 'ACTIVE' AND code_digest IS NULL AND token_digest IS NOT NULL AND claimed_at IS NOT NULL AND terminal_at IS NULL AND terminal_reason IS NULL)
        OR (status IN ('EXPIRED','REVOKED') AND code_digest IS NULL AND token_digest IS NULL AND terminal_at IS NOT NULL AND terminal_reason IS NOT NULL)),
    FOREIGN KEY (session_id,version_id) REFERENCES reading_sessions(id,version_id) ON DELETE CASCADE
) STRICT;
CREATE UNIQUE INDEX IF NOT EXISTS uq_device_live_session ON device_pairings(session_id) WHERE status IN ('PENDING','ACTIVE');
CREATE UNIQUE INDEX IF NOT EXISTS uq_device_live_installation ON device_pairings(device_id) WHERE status IN ('PENDING','ACTIVE');
CREATE UNIQUE INDEX IF NOT EXISTS uq_device_pending_code ON device_pairings(code_digest) WHERE code_digest IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_device_token ON device_pairings(token_digest) WHERE token_digest IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_device_pairing_auth_session ON device_pairings(issued_by_session_id);
CREATE INDEX IF NOT EXISTS idx_device_pairing_profile ON device_pairings(profile_id);
CREATE INDEX IF NOT EXISTS idx_device_pairing_version ON device_pairings(version_id);
CREATE INDEX IF NOT EXISTS idx_device_pairing_terminal ON device_pairings(terminal_at);
CREATE TABLE IF NOT EXISTS device_pairing_issue_receipts (
    guardian_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    client_request_id TEXT NOT NULL CHECK (length(client_request_id) BETWEEN 1 AND 64),
    request_digest TEXT NOT NULL CHECK (length(request_digest) = 64),
    pairing_id TEXT NOT NULL REFERENCES device_pairings(pairing_id) ON DELETE CASCADE,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (guardian_id,client_request_id)
) STRICT;
CREATE TABLE IF NOT EXISTS device_event_receipts (
    pairing_id TEXT NOT NULL REFERENCES device_pairings(pairing_id) ON DELETE CASCADE,
    client_event_id TEXT NOT NULL CHECK (length(client_event_id) BETWEEN 1 AND 64),
    request_digest TEXT NOT NULL CHECK (length(request_digest) = 64),
    outcome TEXT NOT NULL CHECK (outcome IN ('SUCCEEDED','FAILED')),
    interaction_event_id INTEGER REFERENCES interaction_events(id) ON DELETE CASCADE,
    revision INTEGER CHECK (revision BETWEEN 0 AND 9007199254740991),
    response_status INTEGER NOT NULL,
    error_code TEXT CHECK (error_code IS NULL OR length(error_code) BETWEEN 1 AND 64),
    created_at INTEGER NOT NULL,
    PRIMARY KEY (pairing_id,client_event_id),
    CHECK ((outcome = 'SUCCEEDED' AND interaction_event_id IS NOT NULL AND revision IS NOT NULL AND response_status = 201 AND error_code IS NULL)
        OR (outcome = 'FAILED' AND interaction_event_id IS NULL AND revision IS NULL AND response_status IN (409,422) AND error_code IS NOT NULL))
) STRICT;
CREATE TABLE IF NOT EXISTS device_event_origins (
    interaction_event_id INTEGER PRIMARY KEY REFERENCES interaction_events(id) ON DELETE CASCADE,
    pairing_generation TEXT NOT NULL CHECK (length(pairing_generation) BETWEEN 16 AND 64),
    source TEXT NOT NULL DEFAULT 'DEVICE' CHECK (source = 'DEVICE')
) STRICT;
CREATE TRIGGER IF NOT EXISTS device_pairing_initial_state
BEFORE INSERT ON device_pairings WHEN NEW.status <> 'PENDING'
BEGIN SELECT RAISE(ABORT, 'device pairing must begin pending'); END;
CREATE TRIGGER IF NOT EXISTS device_pairing_transition
BEFORE UPDATE OF status ON device_pairings
WHEN NEW.status <> OLD.status AND NOT ((OLD.status = 'PENDING' AND NEW.status IN ('ACTIVE','EXPIRED','REVOKED')) OR
    (OLD.status = 'ACTIVE' AND NEW.status IN ('EXPIRED','REVOKED')))
BEGIN SELECT RAISE(ABORT, 'invalid device pairing transition'); END;
CREATE TRIGGER IF NOT EXISTS device_pairing_identity_immutable
BEFORE UPDATE OF pairing_id,generation,guardian_id,issued_by_session_id,profile_id,session_id,version_id,device_id,commitment,auth_epoch,created_at,code_expires_at ON device_pairings
BEGIN SELECT RAISE(ABORT, 'device pairing identity immutable'); END;
CREATE TRIGGER IF NOT EXISTS device_pairing_active_credentials_immutable
BEFORE UPDATE OF token_digest,claimed_at,token_expires_at ON device_pairings
WHEN OLD.status='ACTIVE' AND NEW.status='ACTIVE'
BEGIN SELECT RAISE(ABORT, 'active device credential immutable'); END;
CREATE TRIGGER IF NOT EXISTS device_pairing_terminal_immutable
BEFORE UPDATE ON device_pairings WHEN OLD.status IN ('EXPIRED','REVOKED')
BEGIN SELECT RAISE(ABORT, 'terminal device pairing immutable'); END;

-- H10-A2 persistent pairing rate limits and authority-transaction invalidation.
CREATE TABLE IF NOT EXISTS device_pairing_rate_events (
    id INTEGER PRIMARY KEY,
    bucket TEXT NOT NULL CHECK (length(bucket) BETWEEN 1 AND 96),
    occurred_at INTEGER NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS idx_device_pairing_rate_bucket_time ON device_pairing_rate_events(bucket,occurred_at);
CREATE INDEX IF NOT EXISTS idx_device_pairing_rate_time ON device_pairing_rate_events(occurred_at);
CREATE TRIGGER IF NOT EXISTS device_a2_auth_session_revoked
AFTER UPDATE OF revoked_at,expires_at,account_id,token_digest ON auth_sessions
WHEN NEW.revoked_at IS NOT NULL OR NEW.expires_at < OLD.expires_at OR NEW.account_id <> OLD.account_id OR NEW.token_digest <> OLD.token_digest
BEGIN
    UPDATE device_pairings SET status='REVOKED',terminal_at=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER),
        terminal_reason='UPSTREAM',code_digest=NULL,token_digest=NULL
    WHERE issued_by_session_id=OLD.id AND status IN ('PENDING','ACTIVE');
END;
CREATE TRIGGER IF NOT EXISTS device_a2_reading_ended
AFTER UPDATE OF status,mode,grant_id,profile_id,version_id ON reading_sessions
WHEN NEW.status <> 'IN_PROGRESS' OR NEW.mode <> 'PARENT_CHILD' OR NEW.grant_id IS NOT NULL OR NEW.profile_id <> OLD.profile_id OR NEW.version_id <> OLD.version_id
BEGIN
    UPDATE device_pairings SET status='REVOKED',terminal_at=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER),
        terminal_reason='UPSTREAM',code_digest=NULL,token_digest=NULL
    WHERE session_id=OLD.id AND status IN ('PENDING','ACTIVE');
END;
CREATE TRIGGER IF NOT EXISTS device_a2_version_invalid
AFTER UPDATE OF status,reviewed_by_id,reviewed_at,storybook_id ON story_versions
WHEN NEW.status NOT IN ('PUBLISHED','APPROVED_PRIVATE','RETIRED') OR NEW.reviewed_by_id IS NULL OR NEW.reviewed_at IS NULL OR NEW.storybook_id <> OLD.storybook_id
BEGIN
    UPDATE device_pairings SET status='REVOKED',terminal_at=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER),
        terminal_reason='UPSTREAM',code_digest=NULL,token_digest=NULL
    WHERE version_id=OLD.id AND status IN ('PENDING','ACTIVE');
END;
CREATE TRIGGER IF NOT EXISTS device_a2_version_source_status
AFTER UPDATE OF status ON story_versions
WHEN EXISTS (SELECT 1 FROM storybooks b WHERE b.id=NEW.storybook_id AND
    ((b.source_type='LIBRARY' AND NEW.status='APPROVED_PRIVATE') OR
     (b.source_type='ORIGINAL' AND NEW.status='PUBLISHED')))
BEGIN
    UPDATE device_pairings SET status='REVOKED',terminal_at=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER),
        terminal_reason='UPSTREAM',code_digest=NULL,token_digest=NULL
    WHERE version_id=OLD.id AND status IN ('PENDING','ACTIVE');
END;
CREATE TRIGGER IF NOT EXISTS device_a2_guardian_role
AFTER UPDATE OF role ON accounts
WHEN NEW.role <> 'GUARDIAN'
BEGIN
    UPDATE device_pairings SET status='REVOKED',terminal_at=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER),
        terminal_reason='UPSTREAM',code_digest=NULL,token_digest=NULL
    WHERE guardian_id=OLD.id AND status IN ('PENDING','ACTIVE');
END;
CREATE TRIGGER IF NOT EXISTS device_a2_profile_owner
AFTER UPDATE OF guardian_id ON child_profiles
WHEN NEW.guardian_id <> OLD.guardian_id
BEGIN
    UPDATE device_pairings SET status='REVOKED',terminal_at=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER),
        terminal_reason='UPSTREAM',code_digest=NULL,token_digest=NULL
    WHERE profile_id=OLD.id AND status IN ('PENDING','ACTIVE');
END;
CREATE TRIGGER IF NOT EXISTS device_a2_book_owner
AFTER UPDATE OF owner_guardian_id,source_type ON storybooks
WHEN NEW.owner_guardian_id IS NOT OLD.owner_guardian_id OR NEW.source_type <> OLD.source_type
BEGIN
    UPDATE device_pairings SET status='REVOKED',terminal_at=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER),
        terminal_reason='UPSTREAM',code_digest=NULL,token_digest=NULL
    WHERE version_id IN (SELECT id FROM story_versions WHERE storybook_id=OLD.id) AND status IN ('PENDING','ACTIVE');
END;
