"""DRAFT / 待团队评审 / 未实现. MOCK 样本一致性校验。

2026-12-01, main cf9c405e51bd703e9766bd63a80692eb2f18aa4a, review 7def841c27dfd937943d581b2e2dffa540b8f31b.
DCL-025 / D-HW-03. H00 已合并，H09-01～13 与 H10-A/B 仍待团队批准。
本工具只读取测试资料，无 HTTP、数据库、固件或供应商调用。
"""

import argparse
import base64
import hashlib
import json
import re
from copy import deepcopy
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parent
MAX_ID = 9007199254740991
PREFIX = "/api/v1/devices"
PAGE_TEXT_MAX = 768
MEDIA_KEY_MAX = 256
WRITE_JSON_MAX = 2048
RESPONSE_JSON_MAX = 32768
JSON_DEPTH_MAX = 12
JSON_TOKENS_MAX = 2048
CONTAINER_ITEMS_MAX = 128
URL_PATH_MAX = 383
PAIRING_CODE_SECONDS = 120
ACCESS_TOKEN_SECONDS = 900
RECENT_AUTH_SECONDS = 300
JPEG_MAX_BYTES = 262144
JPEG_MAX_WIDTH = 400
JPEG_MAX_HEIGHT = 300
MEDIA_SEGMENT = rf"[A-Za-z0-9_-]{{1,{MEDIA_KEY_MAX}}}"
PAID_OPERATIONS = {"ask": "questions", "asr": "asr", "tts": "tts"}
ROUTES = {
    "issue": ("POST", "/pairing-sessions", "WEB_GUARDIAN_RECENT_AUTH_CSRF", 201),
    "lookup": ("GET", "/pairing-sessions", "WEB_GUARDIAN_COOKIE", 200),
    "claim": ("POST", "/pairings/claim", "PAIRING_PROOF", 201),
    "assignment": ("GET", "/me/assignment", "DEVICE_BEARER", 200),
    "events": ("POST", "/me/events", "DEVICE_BEARER", 201),
    "questions": ("POST", "/me/questions", "DEVICE_BEARER", 201),
    "asr": ("POST", "/me/voice/transcriptions", "DEVICE_BEARER", 200),
    "tts": ("POST", "/me/voice/syntheses", "DEVICE_BEARER", 201),
    "media": ("GET", rf"/me/media/{MEDIA_SEGMENT}", "DEVICE_BEARER", 200),
    "receipt": ("GET", r"/me/paid-operations/(?:ask|asr|tts)", "DEVICE_BEARER", 200),
    "revoke": ("DELETE", "/pairing-sessions/{pairing_id}", "WEB_GUARDIAN_CSRF", 204),
}
ERROR_STATUS = {
    "AUTH_REQUIRED": 401,
    "FORBIDDEN": 403,
    "CSRF_INVALID": 403,
    "REAUTH_REQUIRED": 403,
    "CAPABILITY_UNAVAILABLE": 403,
    "RESOURCE_NOT_FOUND": 404,
    "SESSION_CONFLICT": 409,
    "PAIRING_CONFLICT": 409,
    "PAIRING_ALREADY_ISSUED": 409,
    "IDEMPOTENCY_CONFLICT": 409,
    "REQUEST_IN_PROGRESS": 409,
    "PAID_RESULT_UNAVAILABLE": 409,
    "PAID_SOURCE_UNRESOLVED": 409,
    "REQUEST_TOO_LARGE": 413,
    "UNSUPPORTED_MEDIA_TYPE": 415,
    "DEVICE_CONTENT_UNSUPPORTED": 422,
    "PAID_BUDGET_EXHAUSTED": 429,
    "DEPENDENCY_UNAVAILABLE": 503,
    "VALIDATION_ERROR": 422,
    "RATE_LIMITED": 429,
    "REQUEST_OUTCOME_UNKNOWN": 504,
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def exact(value, *fields):
    require(isinstance(value, dict) and set(value) == set(fields), f"expected fields {fields}")


def integer(value, minimum=1):
    return type(value) is int and minimum <= value <= MAX_ID


def text(value, maximum=64, *, allow_empty=False):
    if not isinstance(value, str) or "\x00" in value or (not value and not allow_empty):
        return False
    try:
        return len(value.encode("utf-8")) <= maximum
    except UnicodeEncodeError:
        return False

def json_tokens(value, depth=0):
    if isinstance(value, (dict, list)):
        require(depth < JSON_DEPTH_MAX and len(value) <= CONTAINER_ITEMS_MAX, "JSON container limit exceeded")
        if isinstance(value, dict):
            return 2 + sum(json_tokens(key, depth + 1) + json_tokens(item, depth + 1)
                           for key, item in value.items())
        return 2 + sum(json_tokens(item, depth + 1) for item in value)
    require(not isinstance(value, str) or text(value, RESPONSE_JSON_MAX, allow_empty=True),
            "JSON contains invalid Unicode")
    return 1


def unique_object(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate JSON key")
    return result


def reject_constant(value):
    raise ValueError(f"invalid JSON constant: {value}")


def load_json_document(path):
    """Parse the outer examples document with duplicate-key and constant rejection."""
    try:
        text = path.read_text(encoding="utf-8")
        document = json.loads(text, object_pairs_hook=unique_object, parse_constant=reject_constant)
    except (UnicodeError, ValueError) as exc:
        raise ValueError(f"invalid top-level JSON document: {exc}") from exc
    require(isinstance(document, dict), "top-level JSON must be an object")
    return document


def validate_wire(payload, maximum):
    require(0 < len(payload) <= maximum, "JSON wire byte limit exceeded")
    decoded = json.loads(payload.decode("utf-8"), object_pairs_hook=unique_object, parse_constant=reject_constant)
    require(isinstance(decoded, dict) and json_tokens(decoded) <= JSON_TOKENS_MAX,
            "invalid JSON root or token count")


def wire_bytes(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")



def request_key(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value))


def placeholder(value, name):
    return value == f"MOCK[{name}]"


def timestamp(value):
    require(isinstance(value, str) and re.fullmatch(r"2099-\d\d-\d\dT\d\d:\d\d:\d\dZ", value),
            "expected synthetic UTC timestamp")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def media_key(value):
    return isinstance(value, str) and bool(re.fullmatch(MEDIA_SEGMENT, value))


def media_path(path):
    return text(path, URL_PATH_MAX) and bool(re.fullmatch(PREFIX + ROUTES["media"][1], path))


BASE64URL_TAIL_CHARS = set("AEIMQUYcgkosw048")


def decode_base64url_32(value, label):
    """Strict 32-byte, 43-char, unpadded Base64URL with canonical tail bits."""
    require(isinstance(value, str) and len(value) == 43 and "=" not in value,
            f"{label}: must be 43 unpadded Base64URL characters")
    require(re.fullmatch(r"[A-Za-z0-9_-]{43}", value), f"{label}: invalid Base64URL alphabet")
    require(value[-1] in BASE64URL_TAIL_CHARS, f"{label}: non-canonical tail bits")
    raw = base64.urlsafe_b64decode(value + "=")
    require(len(raw) == 32, f"{label}: must decode to exactly 32 bytes")
    canonical = base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
    require(canonical == value, f"{label}: non-canonical Base64URL")
    return raw


def require_invalid_base64url(value, label):
    try:
        decode_base64url_32(value, label)
    except ValueError:
        return
    raise ValueError(f"{label}: invalid vector was accepted")


def validate_encoding_vectors(document):
    vectors = document.get("encodingVectors")
    require(isinstance(vectors, list) and len(vectors) == 2, "encodingVectors must contain two independent vectors")
    ids = set()
    for vector in vectors:
        exact(vector, "id", "secretHex", "deviceProof", "deviceCommitment", "commitmentSha256Hex")
        require(text(vector["id"], 64) and vector["id"] not in ids, "duplicate or invalid encoding vector ID")
        ids.add(vector["id"])
        raw = bytes.fromhex(vector["secretHex"])
        require(len(raw) == 32, f"{vector['id']}: secretHex must be 32 bytes")
        proof = decode_base64url_32(vector["deviceProof"], f"{vector['id']}: deviceProof")
        commitment = decode_base64url_32(vector["deviceCommitment"], f"{vector['id']}: deviceCommitment")
        require(proof == raw, f"{vector['id']}: proof does not encode the raw secret")
        require(hashlib.sha256(raw).digest() == commitment,
                f"{vector['id']}: commitment does not match SHA-256(secret)")
        require(hashlib.sha256(raw).hexdigest() == vector["commitmentSha256Hex"],
                f"{vector['id']}: commitmentSha256Hex mismatch")
        require(vector["deviceProof"] != vector["deviceCommitment"],
                f"{vector['id']}: proof and commitment unexpectedly equal")
        # Case sensitivity: a case-flipped character must decode to different bytes and fail the digest.
        proof_text = vector["deviceProof"]
        index = next((i for i, ch in enumerate(proof_text) if ch.isalpha()), None)
        require(index is not None, f"{vector['id']}: vector lacks an alphabetic case probe")
        flipped = proof_text[:index] + (proof_text[index].lower() if proof_text[index].isupper() else proof_text[index].upper()) + proof_text[index + 1:]
        require(flipped != proof_text, f"{vector['id']}: case probe did not change")
        flipped_raw = base64.urlsafe_b64decode(flipped + "=")
        require(len(flipped_raw) == 32, f"{vector['id']}: case variant did not decode to 32 bytes")
        require(flipped_raw != raw, f"{vector['id']}: Base64URL is not case-sensitive")
        require(hashlib.sha256(flipped_raw).digest() != commitment,
                f"{vector['id']}: case variant incorrectly matched commitment")
        # Tail/padding/short variants must fail canonical decoding.
        bad_tail = proof_text[:-1] + ("9" if proof_text[-1] != "9" else "8")
        require_invalid_base64url(bad_tail, f"{vector['id']}: bad-tail")
        require_invalid_base64url(proof_text[:-1], f"{vector['id']}: 42-char")
        require_invalid_base64url(proof_text + "=", f"{vector['id']}: padded")
    require(vectors[0]["deviceCommitment"] != vectors[1]["deviceCommitment"],
            "encoding vectors must have distinct commitments")
    return len(vectors)


def validate_request(operation, request, actor):
    fields = ["method", "path", "auth"]
    if operation == "asr":
        fields.extend(("multipart", "headers"))
    elif operation in ("issue", "claim", "events", "questions", "tts"):
        fields.append("json")
        if operation == "tts":
            fields.append("headers")
    elif operation == "revoke":
        fields.append("params")
    elif operation == "lookup":
        fields.append("query")
    elif operation == "receipt":
        fields.append("headers")
    exact(request, *fields)

    method, path, _, _ = ROUTES[operation]
    path_matches = re.fullmatch(PREFIX + path, request["path"])
    require(request["method"] == method and path_matches, "wrong method or path")
    auth = request["auth"]
    allow_missing_token = actor == "DEVICE_BEARER" and auth == "DEVICE_WITHOUT_TOKEN"
    mixed_claim = operation == "claim" and auth == "PAIRING_PROOF_WITH_COOKIE"
    cookie_assignment = operation == "assignment" and auth == "WEB_COOKIE_ONLY"
    require(auth == actor or allow_missing_token or mixed_claim or cookie_assignment, "wrong auth label")

    body = request.get("json")
    if body is not None:
        validate_wire(wire_bytes(body), WRITE_JSON_MAX)
    if operation == "lookup":
        exact(request["query"], "readingSessionId")
        require(integer(request["query"]["readingSessionId"]), "invalid pairing lookup query")
    if operation == "issue":
        exact(body, "readingSessionId", "deviceId", "deviceCommitment", "clientRequestId")
        require(integer(body["readingSessionId"]) and placeholder(body["deviceId"], "DEVICE_ID")
                and placeholder(body["deviceCommitment"], "DEVICE_COMMITMENT") and request_key(body["clientRequestId"]),
                "invalid issue fixture")
    elif operation == "claim":
        exact(body, "deviceId", "pairingCode", "deviceProof")
        require(placeholder(body["deviceId"], "DEVICE_ID") and placeholder(body["deviceProof"], "DEVICE_PROOF")
                and body["pairingCode"] in {"MOCK[PAIRING_CODE]", "MOCK[WRONG_CODE]"}, "invalid claim fixture")
    elif operation in ("events", "questions"):
        extra = "eventType" if operation == "events" else "inputText"
        exact(body, "pageNumber", "expectedRevision", "clientEventId", extra)
        require(integer(body["pageNumber"]) and integer(body["expectedRevision"], 0)
                and request_key(body["clientEventId"]), "invalid reading event fields")
        require(body[extra] in (("PAGE_CHANGED",) if operation == "events" else ("这一页发生了什么？", "故事里有谁？")),
                "operation outside device scope")
    elif operation == "revoke":
        params = request["params"]
        exact(params, "pairing_id")
        require(isinstance(params["pairing_id"], str)
                and bool(re.fullmatch(r"MOCK\[[A-Z0-9_]+\]", params["pairing_id"])),
                "invalid revoke fixture")

    if operation in ("asr", "tts", "receipt"):
        headers = request["headers"]
        exact(headers, "Idempotency-Key")
        require(request_key(headers["Idempotency-Key"]), "invalid voice idempotency key")
    if operation == "asr":
        form = request["multipart"]
        exact(form, "file", "readingSessionId", "pageNumber", "revision")
        require(placeholder(form["file"], "ADULT_WAV"), "expected MOCK adult audio reference")
        for field in ("readingSessionId", "pageNumber", "revision"):
            minimum = 0 if field == "revision" else 1
            require(isinstance(form[field], str) and re.fullmatch(r"[0-9]{1,16}", form[field])
                    and integer(int(form[field]), minimum), f"invalid multipart {field}")
    if operation == "tts":
        if set(body) == {"interactionEventId"}:
            require(integer(body["interactionEventId"]), "invalid event source")
        else:
            exact(body, "readingSessionId", "pageNumber", "revision")
            require(integer(body["readingSessionId"]) and integer(body["pageNumber"])
                    and integer(body["revision"], 0), "invalid page source")


def validate_assignment(data, matrix):
    exact(data, "deviceId", "readingSessionId", "storybookId", "storyVersionId", "versionNumber", "mode", "status",
          "expiresAt", "currentPage", "revision", "page", "lastDeviceEvent", "capabilities", "capabilityRevision")
    require(placeholder(data["deviceId"], "DEVICE_ID") and data["mode"] == "PARENT_CHILD"
            and data["status"] == "IN_PROGRESS", "assignment outside first-phase scope")
    for field in ("readingSessionId", "storybookId", "storyVersionId", "versionNumber", "currentPage", "revision"):
        require(integer(data[field], 0 if field == "revision" else 1), f"invalid assignment {field}")
    timestamp(data["expiresAt"])
    require(integer(data["capabilityRevision"], 0), "invalid capability revision")
    exact(data["capabilities"], *PAID_OPERATIONS)
    require(set(data["capabilities"].values()) <= {"AVAILABLE", "UNAVAILABLE"}, "invalid capability states")
    if not matrix.startswith("A"):
        require(all(state == "UNAVAILABLE" for state in data["capabilities"].values())
                and data["capabilityRevision"] == 0,
                "A assignment must keep every capability UNAVAILABLE with capabilityRevision 0")
    page = data["page"]
    exact(page, "text", "imageRef", "defaultNextPageNumber")
    require(text(page["text"], PAGE_TEXT_MAX, allow_empty=True), "invalid page text")
    require(page["imageRef"] is None or media_key(page["imageRef"]), "invalid page image reference")
    next_page = page["defaultNextPageNumber"]
    require(next_page is None or (integer(next_page) and next_page != data["currentPage"]), "invalid next page")
    receipt = data["lastDeviceEvent"]
    if receipt is not None:
        exact(receipt, "clientEventId", "interactionEventId", "revision")
        require(request_key(receipt["clientEventId"]) and integer(receipt["interactionEventId"])
                and integer(receipt["revision"], 0) and receipt["revision"] <= data["revision"], "invalid event receipt")


def validate_output(operation, data):
    if operation in ("events", "questions"):
        extra = ("status", "outputText") if operation == "questions" else ()
        exact(data, "interactionEventId", "revision", *extra)
        require(integer(data["interactionEventId"]) and integer(data["revision"], 0), "invalid event response")
        if extra:
            require(data["status"] in {"GENERATED", "FALLBACK", "BLOCKED"}
                    and text(data["outputText"], PAGE_TEXT_MAX, allow_empty=True), "invalid question response")
    elif operation == "asr":
        exact(data, "text", "status", "reliable")
        require(text(data["text"], PAGE_TEXT_MAX, allow_empty=True) and data["status"] == "RECOGNIZED"
                and type(data["reliable"]) is bool, "invalid transcription response")
    elif operation == "tts":
        exact(data, "audioUrl", "expiresAt")
        require(media_path(data["audioUrl"]), "expected same-service device media URL")
        timestamp(data["expiresAt"])


def validate_pairing(data):
    exact(data, "pairing")
    pairing = data["pairing"]
    if pairing is not None:
        exact(pairing, "pairingId", "status", "expiresAt")
        require(placeholder(pairing["pairingId"], "PAIRING_ID")
                and pairing["status"] in {"PENDING", "ACTIVE", "EXPIRED", "REVOKED"}, "invalid pairing metadata")
        timestamp(pairing["expiresAt"])


def validate_receipt(action, data):
    require(data["state"] in {"SUCCEEDED", "FAILED"}, "invalid terminal receipt state")
    if data["state"] == "FAILED":
        exact(data, "state", "error")
        exact(data["error"], "code", "message")
        require(text(data["error"]["code"], 64) and text(data["error"]["message"], 192),
                "invalid receipt error")
        return
    exact(data, "state", "result")
    if data["result"] is None:
        require(action in {"asr", "tts"}, "successful ASK has a persisted event")
    else:
        validate_output(PAID_OPERATIONS[action], data["result"])


def validate_success(operation, response, path, matrix):
    if operation == "revoke":
        exact(response, "status", "headers")
        exact(response["headers"], "Cache-Control")
        require(response["headers"]["Cache-Control"] == "private, no-store", "204 response could be cached")
        return
    if operation == "media":
        exact(response, "status", "headers")
        exact(response["headers"], "Content-Type", "Cache-Control", "X-Content-Type-Options")
        require(response["headers"]["Content-Type"] in {"image/jpeg", "audio/wav"}, "invalid device media MIME")
        require(response["headers"]["X-Content-Type-Options"] == "nosniff", "media must be nosniff")
    else:
        exact(response, "status", "headers", "json")
        exact(response["headers"], "Cache-Control")
        exact(response["json"], "data", "requestId")
    require(response["headers"]["Cache-Control"] == "private, no-store", "private response could be cached")
    if operation == "media":
        return

    data = response["json"]["data"]
    if operation == "issue":
        exact(data, "pairingId", "pairingCode", "expiresAt")
        require(placeholder(data["pairingId"], "PAIRING_ID") and placeholder(data["pairingCode"], "PAIRING_CODE"),
                "expected non-operational pairing placeholders")
        timestamp(data["expiresAt"])
    elif operation == "claim":
        exact(data, "deviceId", "accessToken", "expiresAt")
        require(placeholder(data["deviceId"], "DEVICE_ID") and placeholder(data["accessToken"], "ACCESS_TOKEN"),
                "expected non-operational token placeholder")
        timestamp(data["expiresAt"])
    elif operation == "assignment":
        validate_assignment(data, matrix)
    elif operation == "lookup":
        validate_pairing(data)
    elif operation == "receipt":
        validate_receipt(path.rsplit("/", 1)[-1], data)
    else:
        validate_output(operation, data)


def validate_case(case, matrix_ids):
    fields = ("id", "matrix", "operation", "request", "response")
    invalid = case.get("invalidRequest")
    exact(case, *fields, *(("invalidRequest",) if invalid is True else ()))
    require(case["matrix"] in matrix_ids, "unknown acceptance matrix ID")
    operation = case["operation"]
    _, _, actor, success = ROUTES[operation]
    request, response = case["request"], case["response"]
    status = response["status"]

    if invalid:
        prohibited = {"tts": {"text", "readReply"}, "questions": {"childProfileId", "consent_generation"}}.get(operation, set())
        require(prohibited.intersection(request["json"]) and status == 422, "invalid negative control")
        sanitized = {**request, "json": {key: value for key, value in request["json"].items() if key not in prohibited}}
        validate_request(operation, sanitized, actor)
        try:
            validate_request(operation, request, actor)
        except ValueError:
            pass
        else:
            raise ValueError("device accepted forbidden request authority or text")
    else:
        validate_request(operation, request, actor)
    if request["auth"] in {"WEB_COOKIE_ONLY", "DEVICE_WITHOUT_TOKEN", "PAIRING_PROOF_WITH_COOKIE"}:
        require(status == 401, "device request without current bearer must be rejected")
    if operation == "events" and status == 200:
        require(case["id"] == "advance-replay", "only a same-key successful replay may return 200")
        validate_success(operation, response, request["path"], case["matrix"])
    elif status == success:
        validate_success(operation, response, request["path"], case["matrix"])
    elif status == 200:
        raise ValueError("only same-key successful replay may return 200")
    else:
        code = response["json"]["error"]["code"]
        must_retry_after = code in {"RATE_LIMITED", "REQUEST_IN_PROGRESS"}
        transient_read = status == 503 and request["method"] == "GET"
        retryable = must_retry_after or transient_read
        has_retry_after = must_retry_after or (
            transient_read and "Retry-After" in response.get("headers", {})
        )
        exact(response, "status", "json", "headers")
        exact(response["headers"], "Cache-Control", *(("Retry-After",) if has_retry_after else ()))
        exact(response["json"], "error", "requestId")
        error = response["json"]["error"]
        exact(error, "code", "message", "retryable")
        require(ERROR_STATUS.get(code) == status and text(code, 64) and text(error["message"], 192)
                and error["retryable"] is retryable, "error envelope mismatch")
        require(response["headers"]["Cache-Control"] == "private, no-store", "error response could be cached")
        if has_retry_after:
            require(isinstance(response["headers"].get("Retry-After"), str)
                    and re.fullmatch(r"[1-9][0-9]*", response["headers"]["Retry-After"]),
                    "invalid Retry-After")
    if "json" in response:
        validate_wire(wire_bytes(response["json"]), RESPONSE_JSON_MAX)
        request_id = response["json"]["requestId"]
        require(text(request_id, 80) and request_id == f"mock-request-{case['id']}", "invalid requestId")


def validate_timeline(cases):
    def data(case_id):
        return cases[case_id]["response"]["json"]["data"]

    def request(case_id):
        return cases[case_id]["request"]

    def status(case_id):
        return cases[case_id]["response"]["status"]

    require(status("issue") == 201 and status("claim") == 201 and status("assignment") == 200
            and status("advance") == 201 and status("advance-replay") == 200,
            "first success/replay statuses must be 201/201/200/201/200")
    issue, claim = data("issue"), data("claim")
    before, after = data("assignment"), data("assignment-recovery")
    require(issue["pairingCode"] == request("claim")["json"]["pairingCode"]
            and issue["pairingId"] == request("revoke")["params"]["pairing_id"], "pairing examples disagree")
    require(claim["deviceId"] == request("issue")["json"]["deviceId"] == before["deviceId"] == after["deviceId"]
            and before["readingSessionId"] == after["readingSessionId"] == request("issue")["json"]["readingSessionId"]
            and before["storyVersionId"] == after["storyVersionId"], "approved assignment changed identity")
    require(timestamp(issue["expiresAt"]) < timestamp(claim["expiresAt"])
            and timestamp(data("tts")["expiresAt"]) <= timestamp(claim["expiresAt"])
            and before["expiresAt"] == after["expiresAt"] == claim["expiresAt"], "expiry mismatch")
    require(request("image")["path"] == f"{PREFIX}/me/media/{before['page']['imageRef']}"
            and request("audio-expired")["path"] == data("tts")["audioUrl"], "media reference mismatch")
    require(cases["image"]["response"]["headers"]["Content-Type"] == "image/jpeg",
            "A current-page image must be JPEG")

    advance, result = request("advance")["json"], data("advance")
    require(request("advance-replay")["json"] == request("uncertain")["json"] == advance
            and data("advance-replay") == result, "same-key recovery does not match the original request")
    require(before["page"]["defaultNextPageNumber"] == advance["pageNumber"] == after["currentPage"]
            and before["revision"] == advance["expectedRevision"]
            and after["revision"] == result["revision"] == before["revision"] + 1
            and after["lastDeviceEvent"] == {**result, "clientEventId": advance["clientEventId"]},
            "page progression or recovery receipt mismatch")
    require(request("ask")["json"]["pageNumber"] == after["currentPage"]
            and request("ask")["json"]["expectedRevision"] == after["revision"]
            and request("asr")["multipart"]["revision"] == str(data("ask")["revision"])
            and request("tts")["json"]["interactionEventId"] == data("ask")["interactionEventId"],
            "voice examples are not scoped to the current page and event")

def validate_review_timeline(cases):
    def request(case_id):
        return cases[case_id]["request"]

    def response(case_id):
        return cases[case_id]["response"]

    def data(case_id):
        return response(case_id)["json"]["data"]

    issue, claim = data("issue"), data("claim")
    for suffix in ("pending", "active", "expired", "revoked"):
        case_id = f"pairing-{suffix}"
        pairing = data(case_id)["pairing"]
        require(pairing["pairingId"] == issue["pairingId"] and pairing["status"] == suffix.upper(),
                "lookup changed the pairing generation")
        original = issue if suffix in {"pending", "expired"} else claim
        require(pairing["expiresAt"] == original["expiresAt"]
                and request(case_id)["query"]["readingSessionId"] == request("issue")["json"]["readingSessionId"],
                "pairing status expiry or ownership context changed")
    require(data("pairing-none")["pairing"] is None
            and request("issue-replay") == request("issue")
            and response("issue-replay")["status"] == 409
            and request("revoke-replay") == request("revoke")
            and response("revoke-replay")["status"] == 204, "pairing recovery fixture mismatch")
    for case_id, status, code in (
        ("issue-stale-auth", 403, "REAUTH_REQUIRED"),
        ("issue-conflict", 409, "IDEMPOTENCY_CONFLICT"),
        ("revoke-bad-csrf", 403, "CSRF_INVALID"),
        ("revoke-cross-family", 404, "RESOURCE_NOT_FOUND"),
        ("claim-cookie", 401, "AUTH_REQUIRED"),
        ("claim-replay", 404, "RESOURCE_NOT_FOUND"),
    ):
        require(response(case_id)["status"] == status
                and response(case_id)["json"]["error"]["code"] == code,
                f"{case_id} must keep the fourth-round auth/idempotency status")

    device = data("assignment-recovery")
    guardian = data("poll-guardian-advance")
    require(guardian["revision"] > device["revision"]
            and guardian["currentPage"] == device["page"]["defaultNextPageNumber"]
            and guardian["lastDeviceEvent"] == device["lastDeviceEvent"], "guardian poll lost progress or receipt")
    backward = request("backward-rejected")["json"]
    require(backward["expectedRevision"] == device["revision"] and backward["pageNumber"] < device["currentPage"]
            and response("backward-rejected")["status"] == 409
            and data("poll-after-rejected-backward") == device, "invalid backward event changed progress")

    for receipt_id, original_id, action in (
        ("paid-ask-unknown", "ask", "ask"), ("paid-ask-running", "ask", "ask"),
        ("paid-ask-success", "ask", "ask"), ("paid-asr-success", "asr", "asr"),
        ("paid-asr-before-dispatch-failed", "asr", "asr"), ("paid-tts-cache-expired", "tts", "tts"),
    ):
        original = request(original_id)
        key = original["json"]["clientEventId"] if action == "ask" else original["headers"]["Idempotency-Key"]
        receipt = request(receipt_id)
        require(receipt["path"] == f"{PREFIX}/me/paid-operations/{action}"
                and receipt["headers"]["Idempotency-Key"] == key, "receipt does not recover the original key")
    for name, status, code in (
        ("paid-ask-running", 409, "REQUEST_IN_PROGRESS"),
        ("paid-ask-unknown", 504, "REQUEST_OUTCOME_UNKNOWN"),
        ("paid-ask-same-key-changed", 409, "IDEMPOTENCY_CONFLICT"),
        ("paid-source-unresolved", 409, "PAID_SOURCE_UNRESOLVED"),
        ("paid-new-key-rate-limited", 429, "RATE_LIMITED"),
        ("paid-budget-exhausted", 429, "PAID_BUDGET_EXHAUSTED"),
    ):
        value = response(name)
        require(value["status"] == status and value["json"]["error"]["code"] == code, "wrong paid recovery state")
    require(data("paid-ask-success")["result"] == data("ask")
            and data("paid-asr-success")["result"] == data("asr")
            and data("paid-tts-cache-expired")["result"] is None
            and data("paid-asr-before-dispatch-failed")["state"] == "FAILED", "paid receipt lost saved state")


def supports_wire(payload, maximum):
    try:
        validate_wire(payload, maximum)
    except ValueError:
        return False
    return True


def validate_dto_boundaries(document):
    limits = document["draftLimits"]
    expected = {
        "pageTextBytes": PAGE_TEXT_MAX, "mediaKeyBytes": MEDIA_KEY_MAX, "writeJsonBytes": WRITE_JSON_MAX,
        "responseJsonBytes": RESPONSE_JSON_MAX, "jsonDepth": JSON_DEPTH_MAX, "jsonTokens": JSON_TOKENS_MAX,
        "containerItems": CONTAINER_ITEMS_MAX, "pollMs": 3000, "requestDeadlineMs": 3000,
        "revokeTargetMs": 7000, "privateVisibilityMs": 8000,
        "pairingCodeSeconds": PAIRING_CODE_SECONDS, "accessTokenSeconds": ACCESS_TOKEN_SECONDS,
        "recentAuthSeconds": RECENT_AUTH_SECONDS, "deviceImageMaxBytes": JPEG_MAX_BYTES,
        "deviceImageMaxWidth": JPEG_MAX_WIDTH, "deviceImageMaxHeight": JPEG_MAX_HEIGHT,
        "pairingSecretBytes": 32, "pairingCommitmentChars": 43, "pairingProofChars": 43,
        "pairingCodeDigits": 8, "deviceImageFormat": "RGB_BASELINE_JPEG",
    }
    require(limits == expected, "draft limits differ from the checker")
    require(limits["deviceImageMaxBytes"] <= 262144 and limits["deviceImageMaxWidth"] <= 400
            and limits["deviceImageMaxHeight"] <= 300, "device JPEG candidate exceeds the approved envelope")
    checks = {
        "pageTextBytes": lambda value: text(value, PAGE_TEXT_MAX, allow_empty=True),
        "mediaKeyBytes": media_key,
        "writeJsonBytes": lambda value: supports_wire(b"{}" + value.encode("utf-8"), WRITE_JSON_MAX),
        "responseJsonBytes": lambda value: supports_wire(b"{}" + value.encode("utf-8"), RESPONSE_JSON_MAX),
    }
    boundaries = document["dtoBoundaryExamples"]
    for case in boundaries:
        exact(case, "field", "unit", "repeat", "suffix", "accepted")
        require(integer(case["repeat"], 0) and case["repeat"] <= RESPONSE_JSON_MAX, "invalid fixture repetition")
        value = case["unit"] * case["repeat"] + case["suffix"]
        require(bool(checks[case["field"]](value)) is case["accepted"], f"wrong boundary result for {case['field']}")

    at_depth_limit = b'{"x":' + b"[" * 11 + b"0" + b"]" * 11 + b"}"
    at_item_limit = wire_bytes({"x": [0] * CONTAINER_ITEMS_MAX})
    at_token_limit = wire_bytes({"x": [[0] * 128] * 15 + [[0] * 91]})
    require(all(supports_wire(payload, RESPONSE_JSON_MAX) for payload in
                (at_depth_limit, at_item_limit, at_token_limit)), "valid structure boundary rejected")
    invalid = (b'{"key":"\xff"}', br'{"key":"\u0000"}', br'{"key":"\ud800"}',
               b'{"key":1,"key":2}', b'{"key":NaN}',
               b'{"x":' + b"[" * 12 + b"0" + b"]" * 12 + b"}",
               wire_bytes({"x": [0] * (CONTAINER_ITEMS_MAX + 1)}),
               wire_bytes({"x": [[0] * 128] * 15 + [[0] * 92]}))
    require(not any(supports_wire(payload, RESPONSE_JSON_MAX) for payload in invalid),
            "invalid wire control was accepted")


def validate_visibility(examples, matrix_ids, duration):
    against_deadline = {"WAITING", "OTHER_SUCCESS", "STALE_RESPONSE"}
    early_stop = {"SERVICE_FAILURE", "BACKGROUND", "REVOKED"}
    for case in examples:
        exact(case, "id", "matrix", "lastAcceptedStartMs", "tokenUntilMs", "observedAtMs", "event", "visible")
        require(case["matrix"] in matrix_ids and case["event"] in against_deadline | early_stop,
                "unknown visibility fixture")
        start, expiry, observed = case["lastAcceptedStartMs"], case["tokenUntilMs"], case["observedAtMs"]
        require(all(integer(value, 0) for value in (start, expiry, observed)) and start <= observed,
                "invalid fixture times")
        visible = case["event"] in against_deadline and observed < min(start + duration, expiry)
        require(case["visible"] is visible, f"incorrect draft visibility example: {case['id']}")



def validate_capability_examples(document, cases):
    def assignment(case_id):
        case = cases[case_id]
        require(case["operation"] == "assignment" and case["response"]["status"] == 200,
                "capability example must reference a successful assignment")
        return case["response"]["json"]["data"]

    for sample in document["capabilitySnapshotExamples"]:
        exact(sample, "current", "incoming", "fresh", "samePairing", "accepted", "clearPaidCache")
        current = assignment(sample["current"])
        incoming = assignment(sample["incoming"])
        same_resource = all(current[field] == incoming[field] for field in (
            "deviceId", "readingSessionId", "storyVersionId",
        ))
        same_page_on_equal_revision = (incoming["revision"] != current["revision"]
                                       or incoming["currentPage"] == current["currentPage"])
        current_cap = current["capabilityRevision"]
        incoming_cap = incoming["capabilityRevision"]
        valid_version = (incoming_cap > current_cap or
                         (incoming_cap == current_cap and incoming["capabilities"] == current["capabilities"]))
        accepted = (sample["fresh"] is True and sample["samePairing"] is True
                    and same_resource and same_page_on_equal_revision
                    and incoming["revision"] >= current["revision"] and valid_version)
        require(sample["accepted"] is accepted and sample["clearPaidCache"] is (accepted and incoming_cap > current_cap),
                "unexpected capability acceptance or cleanup")
    ready = assignment("agent-capabilities-ready")
    off = assignment("agent-capabilities-read-only")
    regranted = assignment("agent-capabilities-regranted")
    require(ready["capabilities"] == regranted["capabilities"]
            and off["capabilities"] == dict.fromkeys(PAID_OPERATIONS, "UNAVAILABLE")
            and ready["revision"] == off["revision"] == regranted["revision"], "capability-only change mutated reading")
    generic = "暂不可用，请家长在网页查看"
    for case_id in ("ask-no-consent", "ask-review-required", "ask-deployment-ineligible",
                    "ask-other-profile-consent", "ask-legacy-pinned", "asr-agent-only-consent", "tts-agent-only-consent"):
        response = cases[case_id]["response"]
        require(response["status"] == 403 and response["json"]["error"] == {
            "code": "CAPABILITY_UNAVAILABLE", "message": generic, "retryable": False,
        }, "device denial exposed detail or changed error semantics")
    valid_ask = cases["ask"]["response"]["json"]["data"]
    local_ask = cases["ask-local-fallback"]["response"]["json"]["data"]
    tts = cases["tts"]["request"]["json"]
    require(valid_ask["status"] == "GENERATED" and local_ask["status"] == "FALLBACK"
            and tts["interactionEventId"] == valid_ask["interactionEventId"],
            "approved ASK and local fallback require distinct playback policy")

def validate_web_consent_rejections(examples, matrix_ids):
    methods = [case["method"] for case in examples]
    require(sorted(methods) == ["DELETE", "GET", "PUT"], "missing consent management denial")
    for case in examples:
        fields = ("matrix", "method", "path", "auth", "status", "code")
        write_body = case["method"] == "PUT"
        exact(case, *fields, *(("json",) if write_body else ()))
        require(case["matrix"] in matrix_ids and case["path"] == "/api/v1/child-profiles/9100099/yaya-consent"
                and case["auth"] == "DEVICE_BEARER" and case["status"] == 401
                and case["code"] == "AUTH_REQUIRED", "device credential leaked into Web consent management")
        if write_body:
            require(case["json"] == {"confirmed": True, "noticeVersion": "yaya-parent-v2"},
                    "negative control must use the valid Web confirmation shape")


def validate_history_examples(examples):
    gates = ("sameSession", "sameVersion", "sameVisit", "sameConsent", "afterGrant")
    for sample in examples:
        exact(sample, "origin", *gates, "allowed")
        require(sample["origin"] in {"WEB_CONFIRMED_CHILD", "DEVICE_SHORT_QUESTION", "ASSISTANT", "UNKNOWN"}
                and all(type(sample[gate]) is bool for gate in gates), "invalid history fixture")
        admitted = sample["origin"] == "WEB_CONFIRMED_CHILD" and all(sample[gate] for gate in gates)
        require(sample["allowed"] is admitted, "history attribution or consent mismatch")


def validate_execution_examples(examples, matrix_ids):
    order = ("CONTEXT", "RESERVED", "AGENT_RESERVED", "DISPATCHED", "SENT", "SETTLED", "COMMITTED", "DELIVERED")
    pre_reservation_blocks = {
        "MISSING_CONSENT", "NOT_ELIGIBLE", "MISSING_GENERATION", "MISSING_GRANT", "FUTURE_GRANT",
        "OLD_NOTICE", "INVALID_EXPIRY", "EXPIRED", "DEPENDENCY_FAILURE", "WRONG_PROFILE", "SHARED_BUDGET",
        "NO_VOICE_CONSENT",
    }
    ids = set()
    for sample in examples:
        exact(sample, "id", "matrix", "operation", "fault", "steps", "agentReservations", "supplierSends",
              "businessEventWrites", "delivery", "recovery")
        require(sample["id"] not in ids and sample["matrix"] in matrix_ids and sample["operation"] in PAID_OPERATIONS,
                "duplicate or invalid execution sequence")
        ids.add(sample["id"])
        steps = set(sample["steps"])
        require(sample["steps"] == [phase for phase in order if phase in steps] and "CONTEXT" in steps,
                "unknown, out of order, or repeated execution step")
        require(type(sample["agentReservations"]) is int
                and sample["agentReservations"] == int("AGENT_RESERVED" in steps), "incorrect reservation count")
        for phase, count, allowed_fault in (("SENT", "supplierSends", "CRASH"),
                                            ("COMMITTED", "businessEventWrites", "EVENT_COMMIT_UNKNOWN")):
            value = sample[count]
            known = type(value) is int and value == int(phase in steps)
            uncertain = (value is None and sample["fault"] == allowed_fault and sample["recovery"] == "UNKNOWN"
                         and "DISPATCHED" in steps and phase not in steps)
            require(known or uncertain, "incorrect or falsely certain fixture count")
        ask = sample["operation"] == "ask"
        require(("AGENT_RESERVED" not in steps or ("RESERVED" in steps and ask))
                and ("DISPATCHED" not in steps or ("RESERVED" in steps and (not ask or "AGENT_RESERVED" in steps)))
                and ("SENT" not in steps or "DISPATCHED" in steps)
                and ("COMMITTED" not in steps or (ask and "SENT" in steps)), "sent or committed without a prerequisite")
        require(sample["delivery"] is ("DELIVERED" in steps), "fixture delivery mismatch")
        state = sample["recovery"]
        fault = sample["fault"]
        require(state in {"SUCCEEDED", "DENIED", "UNDELIVERABLE", "FAILED", "UNKNOWN"},
                "unknown recovery state")
        if fault in pre_reservation_blocks:
            require(not steps.intersection({"AGENT_RESERVED", "DISPATCHED", "SENT", "COMMITTED", "DELIVERED"})
                    and state == "DENIED", "blocked request crossed a paid boundary")
        if state == "UNKNOWN":
            require("DISPATCHED" in steps and not sample["delivery"], "uncertainty improperly delivered or retried")
        if state == "SUCCEEDED":
            require("SENT" in steps and (not ask or "COMMITTED" in steps) and sample["delivery"],
                    "success missing original dispatch or commit")
        else:
            require(not sample["delivery"], "failure returned a protected result")
    require({"revoke-before-reservation", "revoke-before-dispatch", "regrant-before-event-commit",
             "device-repair-before-delivery", "old-key-after-utc-change", "event-commit-unknown",
             "settlement-failure", "crash-after-authorized-dispatch"} <= ids, "missing required recovery examples")



def pointer_mutate(value, path, control):
    parts = path.split("/")[1:]
    require(parts and all(parts), "negative control needs a non-empty JSON pointer")
    target = value
    for part in parts[:-1]:
        require(isinstance(target, dict) and part in target, f"negative control path missing: {path}")
        target = target[part]
    last = parts[-1]
    require(isinstance(target, dict), f"negative control target is not an object: {path}")
    if control.get("delete") is True:
        require(last in target, f"negative control leaf missing: {path}")
        del target[last]
    elif control.get("add") is True:
        require(last not in target, f"negative control leaf already exists: {path}")
        require("value" in control, "negative control needs value or add")
        target[last] = control["value"]
    else:
        require(last in target, f"negative control leaf missing: {path}")
        require("value" in control, "negative control needs value or delete")
        target[last] = control["value"]


def mutated_document(document, control):
    require(set(control) in ({"id", "target", "path", "value", "reason"},
                             {"id", "target", "path", "delete", "reason"},
                             {"id", "target", "path", "value", "add", "reason"}),
            f"invalid negative control fields: {control.get('id')}")
    require(text(control["id"], 64) and text(control["reason"], 192), "invalid negative control metadata")
    copy = deepcopy(document)
    matches = [case for case in copy["examples"] if case["id"] == control["target"]]
    require(len(matches) == 1, f"negative control target missing: {control['target']}")
    pointer_mutate(matches[0], control["path"], control)
    return copy


def validate_negative_controls(document, acceptance_text):
    controls = document.get("negativeControls")
    require(isinstance(controls, list) and len(controls) >= 10, "missing fourth-round negative controls")
    ids = set()
    for control in controls:
        require(control["id"] not in ids, "duplicate negative control ID")
        ids.add(control["id"])
        mutated = mutated_document(document, control)
        try:
            validate_document(mutated, acceptance_text, check_negatives=False)
        except ValueError:
            continue
        raise ValueError(f"negative control was accepted: {control['id']}")
    return len(controls)


def materialize_negative_controls(document, directory):
    directory.mkdir(parents=True, exist_ok=True)
    written = []
    for control in document.get("negativeControls", []):
        path = directory / f"{control['id']}.json"
        path.write_text(json.dumps(mutated_document(document, control), ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8", newline="\n")
        written.append(path)
    return written


def validate_document(document, acceptance_text, check_negatives=True):
    require(document["namespace"] == "draft.device-authorization" and document["sampleData"] == "MOCK"
            and document["status"] == "DRAFT / 待团队评审 / 未实现"
            and document["designChange"] == "DCL-025 / D-HW-03", "missing draft metadata")
    require(document["baselineMain"] in acceptance_text and document["date"] in acceptance_text,
            "baseline or date mismatch")
    validate_dto_boundaries(document)
    require(document["reviewBaseline"] == "7def841c27dfd937943d581b2e2dffa540b8f31b"
            and document["h08DtoBaseline"] == "26a450b18f295cc8a51b2a5e5f2fb1c494d3351d",
            "missing fourth-review baselines")
    encoding_vectors = validate_encoding_vectors(document)
    identifiers = re.findall(r"^\| ([A-Z]\d{2}) ", acceptance_text, flags=re.MULTILINE)
    matrix_ids = set(identifiers)
    require(len(matrix_ids) == len(identifiers), "duplicate acceptance identifier")
    require(len({(route[0], route[1]) for route in ROUTES.values()}) == 11, "changed or duplicate device route")
    cases = {}
    for case in document["examples"]:
        case_id = case["id"]
        require(case_id not in cases, f"duplicate case ID {case_id}")
        try:
            validate_case(case, matrix_ids)
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"{case_id}: {exc}") from exc
        cases[case_id] = case
    require({case["operation"] for case in cases.values() if case["response"]["status"] < 400} == set(ROUTES),
            "missing a success example for a draft route")
    validate_timeline(cases)
    validate_review_timeline(cases)
    validate_capability_examples(document, cases)
    histories = document["agentHistoryExamples"]
    traces = document["executionTraceExamples"]
    web_denials = document["webConsentRejectionExamples"]
    validate_web_consent_rejections(web_denials, matrix_ids)
    validate_history_examples(histories)
    validate_execution_examples(traces, matrix_ids)
    visibility = document["visibilityExamples"]
    validate_visibility(visibility, matrix_ids, document["draftLimits"]["privateVisibilityMs"])
    boundaries = document["dtoBoundaryExamples"]
    negatives = validate_negative_controls(document, acceptance_text) if check_negatives else 0
    return {
        "cases": len(cases), "routes": len(ROUTES), "acceptance": len(matrix_ids),
        "visibility": len(visibility), "boundaries": len(boundaries),
        "capabilities": len(document["capabilitySnapshotExamples"]), "histories": len(histories),
        "traces": len(traces), "web_denials": len(web_denials), "negatives": negatives,
        "encoding_vectors": encoding_vectors,
    }


def main():
    parser = argparse.ArgumentParser(description="Validate the H09 draft examples against the acceptance matrix.")
    parser.add_argument("--examples", type=Path, default=ROOT / "examples.json")
    parser.add_argument("--acceptance", type=Path, default=ROOT / "acceptance.md")
    parser.add_argument("--materialize-negative", type=Path,
                        help="write mutated negative copies outside the repository for independent re-checking")
    args = parser.parse_args()
    document = load_json_document(args.examples)
    acceptance_text = args.acceptance.read_text(encoding="utf-8")
    stats = validate_document(document, acceptance_text)
    if args.materialize_negative:
        written = materialize_negative_controls(document, args.materialize_negative)
        print(f"materialized {len(written)} negative controls in {args.materialize_negative}")
    print(f"DRAFT only: checked {stats['cases']} HTTP examples, {stats['routes']} routes, "
          f"{stats['acceptance']} acceptance IDs, {stats['visibility']} visibility, "
          f"{stats['boundaries']} DTO boundaries, {stats['capabilities']} capability, "
          f"{stats['histories']} history, {stats['traces']} execution traces, "
          f"{stats['web_denials']} Web consent denials, {stats['encoding_vectors']} encoding vectors "
          f"and {stats['negatives']} negative controls.")


if __name__ == "__main__":
    main()
