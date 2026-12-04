"""B3b simulated ASK business result; no provider or production route.

Install RESULT_DDL only in disposable fixtures. The fixed FALLBACK text is a
simulation, not a generated reply or an approved production safety fallback.
The existing event origin table outlives device receipts. Never bind a device
ASK to Web agent history consent or expose it as a Web voice source.
"""
import hashlib
import json
import secrets

from app.services import device_paid_draft as paid
from app.services.device_ask_draft import inspect_ask
from app.services.device_ask_execution_draft import binding, finish_simulated_ask
from app.services.device_auth import DeviceAuthError, authenticate_device, require_transaction
from app.services.device_pairing import valid_id

RESULT_DDL = """
CREATE TABLE draft_ask_results (
    execution_id TEXT PRIMARY KEY REFERENCES draft_device_paid_receipts(execution_id) ON DELETE CASCADE,
    event_id INTEGER NOT NULL UNIQUE REFERENCES interaction_events(id) ON DELETE CASCADE
) STRICT;
"""
SIMULATED_TEXT = "我们一起看看这一页吧。"


def _fail(status, code):
    raise DeviceAuthError(status, code)


def _internal_key(db, session):
    for _ in range(8):
        key = secrets.token_urlsafe(32)
        if not db.execute("""SELECT 1 FROM interaction_events WHERE session_id=? AND request_key=?
            UNION ALL SELECT 1 FROM request_executions WHERE scope_type='SESSION_EVENT' AND scope_id=?
            AND client_request_id=?""", (session,key,session,key)).fetchone():
            return key
    _fail(503,"DEPENDENCY_UNAVAILABLE")


def commit_simulated_result(db, marker, config, settings, *, actual_micros=0, **kwargs):
    """Atomically settle, advance revision, insert origin/event and link receipt.

    No result if authority changed or lease expired. Caller owns write transaction.
    An outer savepoint rolls back *all* changes on unexpected DB failures.
    """
    require_transaction(db)
    c = marker.candidate
    row = db.execute("SELECT * FROM draft_device_paid_receipts WHERE execution_id=?",
                     (marker.execution_id,)).fetchone()
    if row is None or row["state"] != "DISPATCHED":
        return None
    if (row["generation"] != c.generation or row["operation"] != "ask"
            or row["client_key"] != kwargs["body"]["clientEventId"]
            or row["digest"] != paid.question_request(kwargs["body"])
            or row["revision"] != c.revision
            or paid._lookup(db,binding(c),"ask",row["client_key"])["execution_id"] != marker.execution_id):
        _fail(409,"SESSION_CONFLICT")
    db.execute("SAVEPOINT draft_ask_business")
    try:
        if not finish_simulated_ask(db,marker,config,settings,outcome="SUCCEEDED",
                                    actual_micros=actual_micros,**kwargs):
            _fail(503,"DEPENDENCY_UNAVAILABLE")
        state = db.execute("SELECT state FROM draft_device_paid_receipts WHERE execution_id=?",
                           (marker.execution_id,)).fetchone()[0]
        result = None
        if state == "SUCCEEDED":
            revision = c.revision + 1
            if db.execute("""UPDATE reading_sessions SET revision=? WHERE id=? AND version_id=?
                AND profile_id=? AND current_page_no=? AND revision=? AND status='IN_PROGRESS'
                AND mode='PARENT_CHILD' AND grant_id IS NULL""",
                (revision,c.session_id,c.version_id,c.profile_id,c.page_no,c.revision)).rowcount != 1:
                _fail(409,"SESSION_CONFLICT")
            event = db.execute("""INSERT INTO interaction_events
                (session_id,version_id,request_key,request_digest,response_json,page_no,event_type,
                 input_text,output_text,strategy_type,result_status,revision_after,created_at)
                VALUES (?,?,?,?,'{}',?,'ASK',?,?,'DEVICE_DRAFT','FALLBACK',?,?)""",
                (c.session_id,c.version_id,_internal_key(db,c.session_id),row["digest"],
                 c.page_no,c.question,SIMULATED_TEXT,revision,kwargs["now_ms"])).lastrowid
            if not valid_id(event):
                _fail(503,"DEPENDENCY_UNAVAILABLE")
            result = {"interactionEventId":event,"revision":revision,"status":"FALLBACK",
                      "outputText":SIMULATED_TEXT}
            db.execute("UPDATE interaction_events SET response_json=? WHERE id=?",
                       (json.dumps({"data":result},ensure_ascii=False),event))
            db.execute("INSERT INTO device_event_origins(interaction_event_id,pairing_generation) VALUES (?,?)",
                       (event,c.generation))
            db.execute("INSERT INTO draft_ask_results(execution_id,event_id) VALUES (?,?)",
                       (marker.execution_id,event))
    except BaseException:
        db.execute("ROLLBACK TO draft_ask_business")
        db.execute("RELEASE draft_ask_business")
        raise
    db.execute("RELEASE draft_ask_business")
    return result


def read_simulated_receipt(db,config,settings,*,authorization,cookies,key,now_ms,policy,expected_digest=None):
    """Read only, by original key; revalidate current visit and original permission.
    No arbitrary body, no history, no budget reservation, no dispatch.
    """
    require_transaction(db)
    principal=authenticate_device(db,config,authorization=authorization,cookies=cookies,
                                  required_scope="assignment:read",now_ms=now_ms)
    key=paid.request_key(key)
    row=db.execute("""SELECT * FROM draft_device_paid_receipts
        WHERE generation=? AND operation='ask' AND client_key=?""",(principal.generation,key)).fetchone()
    if row is None:
        _fail(404,"RESOURCE_NOT_FOUND")
    question=next((q for q in paid.QUESTIONS if hashlib.sha256(q.encode()).hexdigest()==row["source_tag"]),None)
    if question is None:
        _fail(503,"DEPENDENCY_UNAVAILABLE")
    current=db.execute("SELECT current_page_no,revision FROM reading_sessions WHERE id=?",
                       (principal.session_id,)).fetchone()
    if current is None or current[0]!=row["page_no"]:
        _fail(404,"RESOURCE_NOT_FOUND")
    candidate=inspect_ask(db,config,settings,authorization=authorization,cookies=cookies,
                          body={"pageNumber":current[0],"expectedRevision":current[1],
                                "clientEventId":key,"inputText":question},
                          now_ms=now_ms,policy=policy,for_receipt=True)
    paid._lookup(db,binding(candidate),"ask",key)
    if expected_digest is not None and row["digest"]!=expected_digest:
        _fail(409,"IDEMPOTENCY_CONFLICT")
    result=paid.receipt(db,binding(candidate),"ask",key)
    if result["state"]!="SUCCEEDED":
        return result
    event=db.execute("""SELECT e.id,e.revision_after,e.output_text,e.response_json
        FROM draft_ask_results l JOIN interaction_events e ON e.id=l.event_id
        JOIN device_event_origins o ON o.interaction_event_id=e.id
        WHERE l.execution_id=? AND o.pairing_generation=? AND e.session_id=? AND e.version_id=?
        AND e.page_no=? AND e.event_type='ASK' AND e.result_status='FALLBACK'
        AND e.revision_after=? AND e.revision_after<=? AND e.input_text=?""",
        (row["execution_id"],principal.generation,principal.session_id,principal.version_id,
         candidate.page_no,row["revision"]+1,candidate.revision,question)).fetchone()
    if event is None:
        return result
    expected={"interactionEventId":event[0],"revision":event[1],"status":"FALLBACK","outputText":SIMULATED_TEXT}
    if event[2]!=SIMULATED_TEXT or json.loads(event[3]).get("data")!=expected:
        _fail(503,"DEPENDENCY_UNAVAILABLE")
    return {"state":"SUCCEEDED","result":expected}
