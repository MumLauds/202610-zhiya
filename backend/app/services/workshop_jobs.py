"""Recoverable SQLite workshop steps. Only the lease owner may checkpoint an outbound call."""

import asyncio
from contextlib import closing, contextmanager
import json
import logging
import re
import time
from types import SimpleNamespace
from uuid import uuid4

from fastapi.responses import JSONResponse

from app.api.v1 import story_generations as stories
from app.api.v1.auth import error
from app.db.connection import connect
from app.db.operational_events import capture_job_step
from app.services import workshop_metadata
from app.services.story_media import GENERATED_PAGE_LICENSE, ensure_generation_illustrations_readable

POLL_SECONDS = 1
LEASE_MS = 120_000  # Each step makes at most one bounded text or image request.
RETRY_WINDOW_MS = 24 * 60 * 60 * 1000
logger = logging.getLogger("zhiya.workshop_jobs")
JOIN = """FROM workshop_generation_jobs j JOIN request_executions e ON e.id=j.id"""
PUBLIC = """j.id,j.phase,j.completed_images,j.new_page_count,j.text_attempts,j.image_attempts,j.unconfirmed_calls,
            j.prompt_tokens,j.completion_tokens,e.status,e.source_reading_session_id,e.owner_account_id,
            j.page_results_json,j.retry_page,j.total_pages,e.completed_at,
            json_extract(e.response_body,'$.error.code') AS error_code,
            CASE WHEN e.status='SUCCEEDED' THEN EXISTS (
                SELECT 1 FROM story_versions v WHERE v.id=json_extract(e.response_body,'$.data.storyVersionId')
                AND v.status='PENDING_REVIEW') ELSE 0 END AS pending_review"""


def millis():
    return time.time_ns() // 1_000_000


@contextmanager
def transaction():
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        yield db


def public_page_reason(item):
    if item.get("metadataIssue") == "MISSING_STORY_ROLE" and item.get("status") in ("FAILED", "UNKNOWN"):
        return "MISSING_STORY_ROLE"
    return item.get("reason")


def public_pages(row):
    retry_open = bool(row["pending_review"]) and row["completed_at"] and millis() - row["completed_at"] < RETRY_WINDOW_MS
    pages = []
    for item in json.loads(row["page_results_json"] or "[]"):
        page = {key: item[key] for key in ("pageNumber", "status") if item.get(key) is not None}
        page["retryable"] = bool(retry_open and item.get("retryable") and not row["retry_page"])
        if reason := public_page_reason(item):
            page["reason"] = reason
        pages.append(page)
    return pages


def summary(row):
    return {"jobId": row["id"], "phase": "IMAGE" if row["retry_page"] else row["phase"], "status": row["status"],
            "completedImages": row["completed_images"], "newPageCount": row["new_page_count"],
            "pages": public_pages(row), "errorCode": row["error_code"],
            "sourceReadingSessionId": row["source_reading_session_id"], "reviewable": bool(row["pending_review"]),
            "usage": {"textAttempts": row["text_attempts"], "imageAttempts": row["image_attempts"],
                      "unconfirmedCalls": row["unconfirmed_calls"], "promptTokens": row["prompt_tokens"],
                      "completionTokens": row["completion_tokens"], "actualCost": None}}


def job_receipt(db, request, row, status_code=200):
    data = summary(row)
    if row["status"] == "SUCCEEDED":
        result = json.loads(row["response_body"])["data"]
        version = stories.owned_generation_version(db, row["owner_account_id"], result["storyVersionId"])
        if version is None:
            return error(request, 404, "RESOURCE_NOT_FOUND", "生成的绘本不可用")
        result["status"] = version["status"]
        result.update(jobId=row["id"], illustrationPages=data["pages"])
        data["result"] = result
    elif row["status"] in {"FAILED", "UNKNOWN"}:
        data["error"] = json.loads(row["response_body"])["error"]
        data["httpStatus"] = row["response_status"]
    return JSONResponse(status_code=status_code, content={"data": data, "requestId": request.state.request_id})


def existing_receipt(db, request, owner, client_key, digest):
    row = db.execute(f"""SELECT {PUBLIC},e.request_digest,e.response_body,e.response_status {JOIN}
                     WHERE e.owner_account_id=? AND e.client_request_id=?""",
                     (owner, client_key)).fetchone()
    if row is None:
        return None
    if row["request_digest"] != digest:
        return error(request, 409, "IDEMPOTENCY_CONFLICT", "请求标识已用于其他操作")
    return job_receipt(db, request, row, 202 if row["status"] == "RUNNING" else 200)


def claim():
    now = millis()
    available = """SELECT id,lease_until FROM workshop_generation_jobs WHERE phase<>'DONE' AND lease_until<=?
                   UNION ALL SELECT id,lease_until FROM workshop_generation_jobs WHERE retry_page IS NOT NULL AND lease_until<=?
                   ORDER BY lease_until,id LIMIT 1"""
    with closing(connect()) as db, db:
        if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='workshop_generation_jobs'").fetchone():
            return None
        candidate = db.execute(available, (now, now)).fetchone()
        if candidate is None:
            return None
        lease = uuid4().hex
        cur = db.execute("""UPDATE workshop_generation_jobs SET lease=?,lease_until=?
                            WHERE id=? AND (phase<>'DONE' OR retry_page IS NOT NULL) AND lease_until<=?""",
                         (lease, now + LEASE_MS, candidate["id"], now))
        return (candidate["id"], lease) if cur.rowcount else None


def remove_expired_retry_material():
    with closing(connect()) as db, db:
        if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='workshop_generation_jobs'").fetchone():
            return
        db.execute("""UPDATE workshop_generation_jobs SET retry_specs_json=NULL
                      WHERE retry_page IS NULL AND retry_specs_json IS NOT NULL AND EXISTS (
                          SELECT 1 FROM request_executions e WHERE e.id=workshop_generation_jobs.id AND e.completed_at<=?
                      )""", (millis() - RETRY_WINDOW_MS,))


def guardian_session_active(db, row):
    owner = row["owner_account_id"]
    return db.execute("""SELECT 1 FROM auth_sessions s JOIN accounts a ON a.id=s.account_id
        WHERE s.id=? AND a.id=? AND a.role='GUARDIAN' AND s.revoked_at IS NULL AND s.expires_at>?""",
                        (row["guardian_session_id"], owner, millis())).fetchone() is not None


def authorization(db, row, spec, request):
    owner = row["owner_account_id"]
    if not guardian_session_active(db, row):
        return None, [], error(request, 403, "FORBIDDEN", "本次创作的家长授权已失效")
    if spec.sourceReadingSessionId is None:
        return None, [], None
    source = stories.source_session(db, owner, spec.sourceReadingSessionId)
    if source is None:
        return None, [], error(request, 404, "RESOURCE_NOT_FOUND", "可续写的原创亲子会话不可用")
    if source["status"] != "IN_PROGRESS" or source["revision"] != spec.expectedRevision:
        return None, [], error(request, 409, "CONTINUATION_STALE", "源会话进度已更新")
    prefix = json.loads(source["visited_pages_json"])
    pages = {p["page_no"]: p for p in db.execute("SELECT * FROM story_pages WHERE version_id=?", (source["version_id"],))}
    if not prefix or any(n not in pages for n in prefix) or len(prefix) != row["total_pages"]-row["new_page_count"]:
        return None, [], error(request, 409, "CONTINUATION_STALE", "源会话进度不可用")
    return source, [pages[n] for n in prefix], None


def settle(db, row, response, status, *, unconfirmed=0, retry_specs=None):
    db.execute("""UPDATE request_executions SET status=?,completed_at=?,response_status=?,response_body=? WHERE id=?""",
               (status, millis(), response.status_code, response.body.decode(), row["id"]))
    db.execute("""UPDATE workshop_generation_jobs SET phase='DONE',payload_json=NULL,draft_json=NULL,
               images_json='[]',lease=NULL,lease_until=0,dispatched=0,unconfirmed_calls=unconfirmed_calls+?,
               retry_specs_json=? WHERE id=?""", (unconfirmed, retry_specs, row["id"]))


def finalize(db, row, request, spec, source, carried):
    draft = stories.GeneratedText.model_validate_json(row["draft_json"])
    mode = spec.illustration_mode
    images = json.loads(row["images_json"])
    outcomes = json.loads(row["page_results_json"])
    if mode == "AI":
        for index in range(row["new_page_count"]):
            if index >= len(outcomes):
                page = {"pageNumber": page_number(row, index), "status": "SUCCEEDED"}
                if index >= len(images) or not images[index] or not images[index]["rawRef"].startswith("generated:"):
                    page.update(status="FAILED", reason="IMAGE_NOT_CONFIGURED" if row["art_mode"] == "NOT_CONFIGURED"
                                else "IMAGE_PROVIDER_ERROR")
                outcomes.append(page)
            elif outcomes[index]["status"] == "FALLBACK":
                outcomes[index]["status"] = "FAILED"
        db.execute("UPDATE workshop_generation_jobs SET page_results_json=? WHERE id=?", (json.dumps(outcomes), row["id"]))
    illustration = illustration_summary(mode, outcomes)
    materials = json.loads(row["retry_specs_json"] or "{}")
    retry_specs = {}
    for outcome in outcomes:
        if outcome.get("retryable"):
            index = outcome["pageNumber"] - len(carried) - 1
            retry_specs[str(outcome["pageNumber"])] = materials.get(str(outcome["pageNumber"])) or page_spec(draft, spec, index)
    db.execute("SAVEPOINT workshop_draft")
    try:
        images.extend([None] * (row["new_page_count"] - len(images)))
        response = stories.save_draft(db, request, spec, row["owner_account_id"], source, carried, row["total_pages"],
                                      row["decision_page"], draft, images, millis(), illustration)
    except stories.MediaDependencyError:
        if not row["finalize_retries"]:
            # Only the local transaction is retried; text and charged image checkpoints survive.
            db.execute("ROLLBACK TO workshop_draft")
            db.execute("RELEASE workshop_draft")
            db.execute("""UPDATE workshop_generation_jobs SET lease=NULL,lease_until=?,finalize_retries=1
                          WHERE id=?""", (millis() + 1000, row["id"]))
            return
        response = error(request, 503, "DEPENDENCY_UNAVAILABLE", "绘本媒体暂不可用")
    if response.status_code != 201:
        db.execute("ROLLBACK TO workshop_draft")
    db.execute("RELEASE workshop_draft")
    succeeded = response.status_code == 201
    settle(db, row, response, "SUCCEEDED" if succeeded else "FAILED",
           retry_specs=json.dumps(retry_specs, ensure_ascii=False) if succeeded and retry_specs else None)


def illustration_summary(mode, outcomes):
    failed = [item for item in outcomes if item["status"] in ("FAILED", "UNKNOWN", "FALLBACK")]
    if mode != "AI":
        return {"mode": mode, "status": mode}
    if failed:
        return {"mode": "AI", "status": "INCOMPLETE", "reason": public_page_reason(failed[0]),
                "missingPageNumbers": [item["pageNumber"] for item in failed]}
    return {"mode": "AI", "status": "AI_GENERATED"}


def page_spec(draft, spec, index):
    return {"description": draft.imageScenes[index],
            "cast": {name: draft.imageCharacters[name] for name in draft.imageCast[index]},
            "topic": spec.catalog_topic, "scene": spec.scene or "依照本页画面描述"}


def leased(db, job, lease):
    return db.execute(f"""SELECT j.*,e.owner_account_id,e.response_body,e.completed_at {JOIN}
                    WHERE j.id=? AND j.lease=? AND (e.status='RUNNING' OR j.retry_page IS NOT NULL) AND j.lease_until>?""",
                      (job, lease, millis())).fetchone()


def page_number(row, index):
    return row["total_pages"] - row["new_page_count"] + index + 1


def page_results(row):
    results = json.loads(row["page_results_json"])
    if not results:  # Original jobs stored only a contiguous prefix of successful pages.
        results = [{"pageNumber": page_number(row, index),
                    "status": "SUCCEEDED" if index < row["completed_images"] else "PENDING"}
                   for index in range(row["new_page_count"])]
    return results


def record_page(db, row, asset=None, reason=None, *, unknown=False, diagnostics=None):
    images = json.loads(row["images_json"])
    results = page_results(row)
    index = len(images)
    results[index].update(status="UNKNOWN" if unknown else "FAILED" if reason else "SUCCEEDED", reason=reason,
                          retryable=reason == "IMAGE_RATE_LIMITED" or str(page_number(row, index)) in json.loads(row["retry_specs_json"] or "{}"),
                          diagnostic=image_storage_receipt(diagnostics, asset, reason))
    images.append(asset)
    db.execute("""UPDATE workshop_generation_jobs SET phase=?,images_json=?,page_results_json=?,
               completed_images=completed_images+?,unconfirmed_calls=unconfirmed_calls+?,
               lease=NULL,lease_until=0,dispatched=0 WHERE id=?""",
               ("FINALIZE" if len(images) == row["new_page_count"] else "IMAGE", json.dumps(images),
                json.dumps(results), int(asset is not None), int(unknown), row["id"]))


def skip_images(db, row, reason):
    results = page_results(row)
    for item in results:
        if item["status"] == "PENDING":
            item.update(status="FAILED", reason=reason)
    db.execute("""UPDATE workshop_generation_jobs SET phase='FINALIZE',page_results_json=?,
                  lease=NULL,lease_until=0,dispatched=0 WHERE id=?""", (json.dumps(results), row["id"]))


def metadata_reason(issue):
    if issue.startswith("ILLUSTRATION_"):
        return issue
    if issue.startswith("MISSING_"):
        return "ILLUSTRATION_ROLE_MISSING"
    if issue in ("SCENE_EMPTY", "SCENE_COUNT_MISMATCH"):
        return "ILLUSTRATION_SCENE_MISSING"
    if "CAST" in issue or issue in ("SPECIES_MISMATCH", "CHARACTER_PROFILE_DUPLICATE", "CHARACTER_PROFILE_MISSING",
                                   "DUPLICATE_CHARACTER"):
        return "ILLUSTRATION_CAST_MISMATCH"
    return "ILLUSTRATION_METADATA_INVALID"


def image_storage_receipt(diagnostics, asset, reason):
    result = dict(diagnostics or {})
    if asset is not None or reason == "IMAGE_STORAGE_FAILED":
        result["stored"] = asset is not None
    return result


def enqueue_retry(db, request, owner, job_id, page_no):
    row = db.execute(f"""SELECT j.*,e.owner_account_id,e.response_body,e.completed_at {JOIN}
                       WHERE j.id=? AND e.owner_account_id=? AND e.status='SUCCEEDED'""", (job_id, owner)).fetchone()
    if row is None or retry_version(db, row) is None:
        return error(request, 404, "RESOURCE_NOT_FOUND", "待审核草稿不可用")
    if row["retry_page"] == page_no:
        return JSONResponse(status_code=202, content={"data": {"jobId": job_id}, "requestId": request.state.request_id})
    specs = json.loads(row["retry_specs_json"] or "{}")
    if (row["retry_page"] or millis() - row["completed_at"] >= RETRY_WINDOW_MS or str(page_no) not in specs
            or not guardian_session_active(db, row)):
        return error(request, 409, "ILLUSTRATION_RETRY_UNAVAILABLE", "这一页现在不能重新生成")
    results = page_results(row)
    result = next(item for item in results if item["pageNumber"] == page_no)
    result.update(status="PENDING", retryable=False)
    db.execute("""UPDATE workshop_generation_jobs SET retry_page=?,page_results_json=?,lease_until=0 WHERE id=?""",
               (page_no, json.dumps(results), job_id))
    return JSONResponse(status_code=202, content={"data": {"jobId": job_id}, "requestId": request.state.request_id})


def retry_version(db, row):
    version_id = json.loads(row["response_body"])["data"]["storyVersionId"]
    version = stories.owned_generation_version(db, row["owner_account_id"], version_id)
    return version if version is not None and version["status"] == "PENDING_REVIEW" else None


def reserve_page_repair(db, row, request, material, pages):
    results = page_results(row)
    number = row["retry_page"] or page_number(row, len(json.loads(row["images_json"])))
    item = next(p for p in results if p["pageNumber"] == number)
    item.update(status="GENERATING", repairInFlight=True, repairAttempts=item.get("repairAttempts", 0) + 1)
    db.execute("""UPDATE workshop_generation_jobs SET dispatched=1,text_attempts=text_attempts+1,
                  page_results_json=? WHERE id=?""", (json.dumps(results), row["id"]))
    request.state.page_repair = (material, pages)
    return request, None, row, None, [], None


def finish_page_repair(db, row, result, reason, diagnostic):
    results = page_results(row)
    specs = json.loads(row["retry_specs_json"] or "{}")
    index = len(json.loads(row["images_json"]))
    number = row["retry_page"] or page_number(row, index)
    item = next(p for p in results if p["pageNumber"] == number)
    item.pop("repairInFlight", None)
    item.update(repairReason=reason, repairDiagnostic=diagnostic)
    if not row["retry_page"]:
        item["automaticRepair"] = {"reason": reason, "diagnostic": diagnostic}
    if reason in ("TEXT_MODEL_TIMEOUT", "METADATA_REPAIR_OUTCOME_UNKNOWN"):
        item["repairOutcomeUnknown"] = True
    token_counts = [diagnostic.get(key) for key in ("prompt_tokens", "completion_tokens")]
    db.execute("""UPDATE workshop_generation_jobs SET
        prompt_tokens=CASE WHEN prompt_tokens+? <= 1000000 THEN prompt_tokens+? END,
        completion_tokens=CASE WHEN completion_tokens+? <= 1000000 THEN completion_tokens+? END WHERE id=?""",
               (token_counts[0], token_counts[0], token_counts[1], token_counts[1], row["id"]))
    material = specs.get(str(number), {})
    if result:
        scene, cast = result["scene"], result["cast"]
        item.pop("metadataIssue", None)
        item.update(status="PENDING", metadataChecks={"scene": None, "cast": None, "profile": None})
        if row["retry_page"]:
            specs[str(number)] = {"description": scene, "cast": {n: material["context"]["profiles"][n] for n in cast},
                                  "topic": material["topic"], "scene": material["scene"]}
        else:
            draft = stories.GeneratedText.model_validate_json(row["draft_json"])
            draft.imageScenes[index], draft.imageCast[index] = scene, cast
            if result["body"] is not None:
                draft.pages[index] = result["body"]
                draft.imageCharacters.update(result["profiles"])
            db.execute("UPDATE workshop_generation_jobs SET draft_json=? WHERE id=?", (draft.model_dump_json(), row["id"]))
            del specs[str(number)]
    elif material.get("context", {}).get("missingRoles"):
        # A manual redraw of a saved review version must never rewrite its text.
        del specs[str(number)]
    db.execute("""UPDATE workshop_generation_jobs SET page_results_json=?,retry_specs_json=?,dispatched=0
                  WHERE id=?""", (json.dumps(results), json.dumps(specs), row["id"]))
    if result:
        db.execute("UPDATE workshop_generation_jobs SET lease=NULL,lease_until=0 WHERE id=?", (row["id"],))
        return
    row = leased(db, row["id"], row["lease"])
    unknown = reason in ("METADATA_REPAIR_OUTCOME_UNKNOWN", "TEXT_MODEL_TIMEOUT")
    if row["retry_page"]:
        finish_retry(db, row, None, reason)
    else:
        record_page(db, row, reason=reason)
    if unknown:
        db.execute("UPDATE workshop_generation_jobs SET unconfirmed_calls=unconfirmed_calls+1 WHERE id=?", (row["id"],))


def prepare_retry(db, row, request):
    if row["dispatched"]:
        finish_retry(db, row, None, "IMAGE_OUTCOME_UNKNOWN", unknown=True)
        return None
    if (not guardian_session_active(db, row) or retry_version(db, row) is None
            or millis() - row["completed_at"] >= RETRY_WINDOW_MS):
        finish_retry(db, row, None, "ILLUSTRATION_RETRY_UNAVAILABLE")
        return None
    settings = stories.image_generation_settings()
    if settings is None:
        finish_retry(db, row, None, "IMAGE_NOT_CONFIGURED")
        return None
    page = json.loads(row["retry_specs_json"])[str(row["retry_page"])]
    if "context" in page:
        version = retry_version(db, row)
        pages = [p[0] for p in db.execute("SELECT body_text FROM story_pages WHERE version_id=? ORDER BY page_no", (version["id"],))]
        return reserve_page_repair(db, row, request, page, pages)
    results = page_results(row)
    next(item for item in results if item["pageNumber"] == row["retry_page"]).update(status="GENERATING", providerDispatched=True)
    db.execute("""UPDATE workshop_generation_jobs SET dispatched=1,image_attempts=image_attempts+1,
                  page_results_json=? WHERE id=?""", (json.dumps(results), row["id"]))
    return request, page, row, None, [], settings


def finish_retry(db, row, asset, reason, *, unknown=False, diagnostics=None):
    page_no = row["retry_page"]
    version = retry_version(db, row)
    if asset and (version is None or not guardian_session_active(db, row)):
        asset, reason = None, "ILLUSTRATION_RETRY_UNAVAILABLE"
    if asset:
        try:
            ensure_generation_illustrations_readable([asset])
        except stories.MediaDependencyError:
            asset, reason = None, "IMAGE_STORAGE_FAILED"
    results = page_results(row)
    result = next(item for item in results if item["pageNumber"] == page_no)
    result["initialReason"] = result.get("reason")
    result["retry"] = {"reason": reason, "diagnostic": image_storage_receipt(diagnostics, asset, reason)}
    saved = json.loads(row["response_body"])
    data = saved["data"]
    status = "UNKNOWN" if unknown else "FAILED"
    if asset:
        status = "SUCCEEDED"
    elif page_no in data["illustration"].get("fallbackPageNumbers", []):
        status = "FALLBACK"
    result.update(status=status, reason=reason, retryable=False)
    if asset:
        version_id = version["id"]
        manifest = json.loads(version["approved_page_media_json"])
        manifest[str(page_no)] = asset
        db.execute("UPDATE story_pages SET image_ref=?,image_license_note=? WHERE version_id=? AND page_no=?",
                   (asset["rawRef"], GENERATED_PAGE_LICENSE, version_id, page_no))
        note = version["license_note"]
        if GENERATED_PAGE_LICENSE not in note:
            note += f"；{GENERATED_PAGE_LICENSE}"
        db.execute("UPDATE story_versions SET approved_page_media_json=?,license_note=? WHERE id=?",
                   (json.dumps(manifest), note, version_id))
        for page in data["pages"]:
            page["imageRef"] = stories.page_image_ref_from_manifest(version_id, page["pageNumber"], {"pages": manifest})
            if page["pageNumber"] == page_no:
                page["imageSource"] = "AI_GENERATED"
        data["coverRef"] = next((page["imageRef"] for page in data["pages"] if page["imageRef"]), None)
        data["illustrationReviewToken"] = uuid4().hex
    completed = row["completed_images"] + int(asset is not None)
    if data["illustration"].get("mode") == "AI":
        data["illustration"] = illustration_summary("AI", results)
    elif asset:
        # A historical draft may still have material already written under the old policy.
        missing = [page for page in data["illustration"].get("fallbackPageNumbers", []) if page != page_no]
        if missing:
            data["illustration"].update(status="PARTIAL_FALLBACK", fallbackPageNumbers=missing)
        else:
            data["illustration"] = {"status": "AI_GENERATED"}
    db.execute("UPDATE request_executions SET response_body=? WHERE id=?", (json.dumps(saved, ensure_ascii=False), row["id"]))
    specs = json.loads(row["retry_specs_json"] or "{}")
    if reason and "context" in specs.get(str(page_no), {}) and reason != "ILLUSTRATION_RETRY_UNAVAILABLE":
        # Another guardian-initiated attempt is possible within the original window.
        result["retryable"] = True
    else:
        specs.pop(str(page_no), None)
    db.execute("""UPDATE workshop_generation_jobs SET completed_images=?,unconfirmed_calls=unconfirmed_calls+?,
                  page_results_json=?,retry_specs_json=?,retry_page=NULL,lease=NULL,lease_until=0,dispatched=0 WHERE id=?""",
               (completed, int(unknown), json.dumps(results), json.dumps(specs, ensure_ascii=False) if specs else None, row["id"]))


def prepare(app, job, lease):
    with transaction() as db:
        row = leased(db, job, lease)
        if row is None:
            return None
        request = SimpleNamespace(app=app, state=SimpleNamespace(request_id=row["request_id"]))
        if row["dispatched"] and any(p.get("repairInFlight") for p in page_results(row)):
            finish_page_repair(db, row, None, "METADATA_REPAIR_OUTCOME_UNKNOWN", {})
            return None
        if row["retry_page"]:
            return prepare_retry(db, row, request)
        spec = stories.StoryCreationSpec.model_validate_json(row["payload_json"])
        source, carried, failure = authorization(db, row, spec, request)
        if failure is not None:
            settle(db, row, failure, "FAILED", unconfirmed=row["dispatched"])
            return None
        if row["dispatched"]:
            # A stopped worker may have been charged. Never send the same call a second time.
            if row["phase"] == "IMAGE":
                record_page(db, row, reason="IMAGE_OUTCOME_UNKNOWN", unknown=True)
            else:
                diagnostic = json.loads(row["text_diagnostics_json"] or "{}")
                diagnostic["terminal_reason"] = "TEXT_OUTCOME_UNKNOWN"
                diagnostic.setdefault("reason", "TEXT_OUTCOME_UNKNOWN")
                db.execute("UPDATE workshop_generation_jobs SET text_diagnostics_json=? WHERE id=?",
                           (json.dumps(diagnostic), job))
                settle(db, row, error(request, 504, "REQUEST_OUTCOME_UNKNOWN", "文字生成结果未知"), "UNKNOWN", unconfirmed=1)
            return None
        if row["phase"] == "FINALIZE":
            finalize(db, row, request, spec, source, carried)
            return None
        text_step = row["phase"] == "TEXT"
        settings = stories.image_generation_settings() if not text_step else None
        if not text_step and settings is None:
            skip_images(db, row, "IMAGE_NOT_CONFIGURED")
            return None
        if not text_step:
            results = page_results(row)
            index = len(json.loads(row["images_json"]))
            if reason := results[index].get("metadataIssue"):
                material = json.loads(row["retry_specs_json"] or "{}").get(str(results[index]["pageNumber"]))
                if material and not results[index].get("repairAttempts"):
                    draft = stories.GeneratedText.model_validate_json(row["draft_json"])
                    pages = [p["body_text"] for p in carried] + draft.pages
                    return reserve_page_repair(db, row, request, material, pages)
                record_page(db, row, reason=reason if "metadataChecks" in results[index] else metadata_reason(reason))
                return None
            results[index].update(status="GENERATING", providerDispatched=True)
            db.execute("UPDATE workshop_generation_jobs SET page_results_json=? WHERE id=?", (json.dumps(results), job))
        db.execute("""UPDATE workshop_generation_jobs SET dispatched=1,text_attempts=text_attempts+?,
                      image_attempts=image_attempts+? WHERE id=?""", (int(text_step), int(not text_step), job))

    return request, spec, row, source, carried, settings


async def run_one(app):
    claimed = await asyncio.to_thread(claim)
    if claimed is None:
        return False
    prepared = await asyncio.to_thread(prepare, app, *claimed)
    if prepared is None:
        return True
    request, spec, row, source, carried, settings = prepared
    async with capture_job_step(row["id"], request.state.request_id):
        issue = draft = images = None
        image_diagnostic = {}
        try:
            if hasattr(request.state, "page_repair"):
                draft, issue = await workshop_metadata.repair(request, *request.state.page_repair, image_diagnostic)
            elif row["phase"] == "TEXT" and not row["retry_page"]:
                request.state.durable_workshop = True
                async def before_repair():
                    return await asyncio.to_thread(reserve_text_repair, *claimed, spec, request)
                request.state.before_workshop_repair = before_repair
                draft = await stories.generate_text(request, spec, source, carried, row["total_pages"], row["decision_page"],
                                                   include_illustrations=row["art_mode"] == "AI")
            else:
                if row["retry_page"]:
                    page = spec
                else:
                    draft = stories.GeneratedText.model_validate_json(row["draft_json"])
                    page = page_spec(draft, spec, len(json.loads(row["images_json"])))
                label = getattr(settings, "model", None)
                if label and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}", label):
                    image_diagnostic["model"] = label
                images = await stories.generate_story_illustrations(
                    settings, [page["description"]], page_casts=[page["cast"]],
                    topic=page["topic"], scene=page["scene"], diagnostics=image_diagnostic)
                if (len(images) != 1 or not isinstance(images[0], dict)
                        or not str(images[0].get("rawRef", "")).startswith("generated:")):
                    raise stories.ImageGenerationError("IMAGE_RESULT_INVALID", unknown=True)
        except Exception as exc:
            issue = exc
            code = exc.code if isinstance(exc, (stories.WorkshopTextError, stories.ImageGenerationError)) else type(exc).__name__
            logger.warning("workshop step failed job=%d phase=%s error=%s", row["id"], row["phase"], code)

        await asyncio.to_thread(checkpoint, *claimed, request, draft, images, issue, image_diagnostic, spec)
    return True


def reserve_text_repair(job, lease, spec, request):
    with transaction() as db:
        row = leased(db, job, lease)
        if row is None or row["phase"] != "TEXT" or row["text_attempts"] != 1:
            return False
        _, _, failure = authorization(db, row, spec, request)
        if failure is not None:
            return False
        first = safe_text_diagnostic(request.state.workshop_usage)
        db.execute("""UPDATE workshop_generation_jobs SET text_attempts=2,text_diagnostics_json=?,
                      prompt_tokens=?,completion_tokens=? WHERE id=?""",
                   (json.dumps(first), first.get("prompt_tokens"), first.get("completion_tokens"), job))
        return True


def safe_text_diagnostic(usage):
    return {key: usage[key] for key in (
        "model_name", "provider_request_id", "provider_http_status", "effective_max_tokens",
        "finish_reason", "prompt_tokens", "completion_tokens", "duration_ms", "json_parse_valid",
        "generated_text_valid", "story_schema_valid", "story_structure_valid", "content_safety_passed",
        "illustration_metadata_valid", "scenes_shape", "scenes_count", "cast_shape", "cast_count", "profiles_shape", "profiles_count",
        "illustration_issue", "response_bytes", "expected_page_count", "actual_page_count", "page_count_match",
        "expected_choice_count", "actual_choice_count", "choice_count_match", "duplicate_choices", "structure_issue",
        "total_page_count", "carried_page_count", "decision_page", "reason",
    ) if key in usage}


def checkpoint(job, lease, request, draft, images, issue, image_diagnostic=None, spec=None):
    with transaction() as db:
        row = leased(db, job, lease)
        if row is None:
            return
        if hasattr(request.state, "page_repair"):
            finish_page_repair(db, row, draft, issue if isinstance(issue, str) or issue is None
                               else "METADATA_REPAIR_OUTCOME_UNKNOWN", image_diagnostic)
            return
        if row["retry_page"] or row["phase"] == "IMAGE":
            reason = None
            unknown = False
            if issue is not None:
                if not isinstance(issue, stories.ImageGenerationError):
                    issue = stories.ImageGenerationError(unknown=True)
                reason, unknown = issue.code, issue.unknown
            asset = images[0] if reason is None else None
            if row["retry_page"]:
                finish_retry(db, row, asset, reason, unknown=unknown, diagnostics=image_diagnostic)
            else:
                record_page(db, row, asset, reason, unknown=unknown, diagnostics=image_diagnostic)
            return
        usage = getattr(request.state, "workshop_usage", {})
        stored = safe_text_diagnostic(usage)
        attempts = [usage]
        if "repair" in usage:
            repair = usage["repair"]
            attempts.append(repair)
            stored["repair"] = {**safe_text_diagnostic(repair), "actualCost": None}
        totals = []
        for key in ("prompt_tokens", "completion_tokens"):
            values = [attempt.get(key) for attempt in attempts]
            total = sum(values) if all(type(value) is int for value in values) else None
            totals.append(total if total is not None and 0 <= total <= 1_000_000 else None)
        if issue is not None:
            if not isinstance(issue, stories.WorkshopTextError):
                issue = stories.WorkshopTextError("TEXT_MODEL_PROVIDER_ERROR", 503, unknown=True)
            stored["terminal_reason"] = issue.code
            stored.setdefault("reason", issue.code)
        db.execute("""UPDATE workshop_generation_jobs SET prompt_tokens=?,completion_tokens=?,text_diagnostics_json=?
                      WHERE id=?""", (*totals, json.dumps(stored), job))
        if issue is not None:
            settle(db, row, error(request, issue.status, issue.code, stories.TEXT_ERROR_MESSAGES[issue.code]),
                   "UNKNOWN" if issue.unknown else "FAILED", unconfirmed=int(issue.unknown))
        else:
            spec = spec or stories.StoryCreationSpec.model_validate_json(row["payload_json"])
            mode = "CAST_MISMATCH" if draft._illustration_role_issue else row["art_mode"]
            reason = metadata_reason(draft._illustration_role_issue) if draft._illustration_role_issue else (
                "IMAGE_NOT_CONFIGURED" if mode == "NOT_CONFIGURED" else None)
            results = page_results(row)
            materials = {}
            for i, checks in draft._page_checks.items():
                results[i].update(metadataChecks=checks, providerDispatched=False)
            for i, material in draft._repair_specs.items():
                material.update(topic=spec.catalog_topic, scene=spec.scene or "依照本页画面描述")
                materials[str(results[i]["pageNumber"])] = material
            db.execute("UPDATE workshop_generation_jobs SET retry_specs_json=? WHERE id=?",
                       (json.dumps(materials, ensure_ascii=False) if materials else None, job))
            for index, page_issue in draft._illustration_page_issues.items():
                results[index]["initialMetadataIssue"] = page_issue
                results[index]["metadataIssue"] = page_issue
            if mode != "AI":
                for item in results:
                    item.update(status="FAILED" if reason else spec.illustration_mode, reason=reason)
            db.execute("""UPDATE workshop_generation_jobs SET phase=?,art_mode=?,draft_json=?,lease=NULL,
                       lease_until=0,dispatched=0,page_results_json=? WHERE id=?""",
                       ("IMAGE" if mode == "AI" else "FINALIZE", mode, draft.model_dump_json(), json.dumps(results), job))


async def worker(app):
    next_cleanup = 0
    while True:
        try:
            if time.monotonic() >= next_cleanup:
                next_cleanup = time.monotonic() + 3600
                await asyncio.to_thread(remove_expired_retry_material)
            if await run_one(app):
                await asyncio.sleep(0)
                continue
        except Exception as exc:
            logger.warning("workshop worker step unavailable error=%s", type(exc).__name__)
        await asyncio.sleep(POLL_SECONDS)
