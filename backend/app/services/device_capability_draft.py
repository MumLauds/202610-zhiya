"""B6b-1 durable capability projection for isolated simulation ONLY.

Not registered by main or read by production assignment. No network, supplier,
credential loading or permission grant. A capability is an advisory snapshot;
later adapters must check the matching durable epoch and live authority again.
"""
import hashlib
import hmac
import json
import sqlite3

from app.db import yaya_agent as ledger
from app.services.device_auth import DeviceAuthError, authenticate_device, require_transaction
from app.services.device_ask_draft import inspect_ask, SimulationPolicy
from app.services.device_paid_draft import QUESTIONS
from app.services.device_pairing import MAX_ID
from app.services.device_tts_draft import inspect_tts
from app.services.device_voice_draft import VoicePolicy, inspect_voice

OPERATIONS=("ask","asr","tts")


def set_simulated_gate(db,operation,enabled):
    """Explicit test/operator simulation switch. Never a production enable."""
    require_transaction(db)
    if operation not in OPERATIONS or type(enabled) is not bool:
        raise ValueError("invalid simulation gate")
    row=db.execute("SELECT enabled,epoch FROM draft_device_b_gate WHERE operation=?",(operation,)).fetchone()
    if not row or row[1]>=MAX_ID:
        raise DeviceAuthError(503,"DEPENDENCY_UNAVAILABLE")
    # Every explicit policy change advances its durable dependency even if a
    # second poll sees the same bit value (disable + re-enable between polls).
    db.execute("UPDATE draft_device_b_gate SET enabled=?,epoch=epoch+1 WHERE operation=?",
               (int(enabled),operation))


def _eligible(call):
    try:
        call()
        return True
    except DeviceAuthError as exc:
        if exc.status==401:
            raise
        return False


def project_simulated_capabilities(db,config,settings,*,authorization,cookies,now_ms,
                                   ask_policy=SimulationPolicy(),voice_policy=VoicePolicy()):
    """Compute and persist only the public bits/version in one write transaction.

    Caller holds BEGIN IMMEDIATE. Dependency changes include hidden approval
    generations even if availability bits do not change. No reading revision
    or visit content is persisted in this table. A corrupt/missing version
    store fails the snapshot rather than returning a fabricated revision.
    """
    require_transaction(db)
    principal=authenticate_device(db,config,authorization=authorization,cookies=cookies,
                                  required_scope="assignment:read",now_ms=now_ms)
    try:
        gates={row[0]:(row[1],row[2]) for row in db.execute(
            "SELECT operation,enabled,epoch FROM draft_device_b_gate")}
        if set(gates)!=set(OPERATIONS):
            raise DeviceAuthError(503,"DEPENDENCY_UNAVAILABLE")
        page,revision=db.execute("SELECT current_page_no,revision FROM reading_sessions WHERE id=?",
                                 (principal.session_id,)).fetchone()
        common=dict(authorization=authorization,cookies=cookies,now_ms=now_ms)
        active={"ask":False,"asr":False,"tts":False}
        if gates["ask"][0]:
            active["ask"]=_eligible(lambda:inspect_ask(db,config,settings,
                body={"pageNumber":page,"expectedRevision":revision,"clientEventId":"capability-probe",
                      "inputText":QUESTIONS[0]},policy=ask_policy,**common))
        if gates["asr"][0]:
            active["asr"]=_eligible(lambda:inspect_voice(db,config,operation="asr",
                session=principal.session_id,page=page,revision=revision,policy=voice_policy,**common))
        if gates["tts"][0]:
            active["tts"]=_eligible(lambda:inspect_tts(db,config,
                body={"readingSessionId":principal.session_id,"pageNumber":page,"revision":revision},
                policy=voice_policy,**common))
        # Capture hidden dependency changes, including revoke/regrant and
        # independent gate toggles that occur between polls. Only a keyed
        # digest is stored, never the consent records or proof.
        consent=ledger.input_consent(db,principal.profile_id)
        voice=[tuple(row) for row in db.execute("""SELECT operation,generation,policy_generation,granted_at,expires_at
             FROM draft_device_voice_consents WHERE profile_id=? ORDER BY operation""",(principal.profile_id,))]
        epoch=db.execute("SELECT epoch FROM draft_device_voice_epochs WHERE profile_id=?",
                         (principal.profile_id,)).fetchone()
        dependency=[principal.generation,principal.auth_epoch,gates,active,
                    [ask_policy.approved,ask_policy.generation],
                    [sorted(voice_policy.approved_operations),voice_policy.generation],
                    settings.authorizes_model_input(principal.guardian_id,principal.profile_id),
                    ledger.pinned(db,principal.session_id),consent,voice,epoch[0] if epoch else 0]
        tag=hmac.new(config.keys[0],b"zhiya-device-capability-draft-v1\0"+
                     json.dumps(dependency,sort_keys=True,separators=(",",":")).encode(),hashlib.sha256).hexdigest()
        prior=db.execute("SELECT revision,dependency_tag FROM draft_device_capability_state WHERE generation=?",
                         (principal.generation,)).fetchone()
        if prior is None:
            value=0
            db.execute("INSERT INTO draft_device_capability_state VALUES (?,?,?)",(principal.generation,value,tag))
        elif not hmac.compare_digest(prior[1],tag):
            if not 0<=prior[0]<MAX_ID:
                raise DeviceAuthError(503,"DEPENDENCY_UNAVAILABLE")
            value=prior[0]+1
            db.execute("UPDATE draft_device_capability_state SET revision=?,dependency_tag=? WHERE generation=?",
                       (value,tag,principal.generation))
        else:
            value=prior[0]
        return {"capabilities":{op:"AVAILABLE" if active[op] else "UNAVAILABLE" for op in OPERATIONS},
                "capabilityRevision":value}
    except sqlite3.Error:
        raise DeviceAuthError(503,"DEPENDENCY_UNAVAILABLE") from None
