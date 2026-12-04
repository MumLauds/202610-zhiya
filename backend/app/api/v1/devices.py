"""A2 HTTP adapter, deliberately not registered in app.main until integration gate.

Seven A routes for isolated integration only. No AI routes.
"""
import json
import re
import sqlite3
import time
from contextlib import closing

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from app.api.v1.auth import _identify
from app.db.connection import connect
from app.services.device_auth import DeviceAuthError, DeviceConfig, authenticate_device
from app.services.device_events import save_device_page_event
from app.services.device_operations import reserve_request
from app.services.device_media import assignment_with_media, read_device_image, fresh_visit
from app.services.device_pairing import issue_pairing, claim_pairing, pairing_status, cancel_pairing

router = APIRouter(prefix='/api/v1/devices')
NO_STORE = {'Cache-Control':'private, no-store'}
MESSAGES = {
    'AUTH_REQUIRED':'需要有效认证','FORBIDDEN':'当前身份不能执行此操作','CSRF_INVALID':'请求校验失败',
    'REAUTH_REQUIRED':'请重新进行家长认证','RESOURCE_NOT_FOUND':'资源不可用',
    'PAIRING_CONFLICT':'无法建立配对','PAIRING_ALREADY_ISSUED':'配对已签发，请查询或撤销',
    'IDEMPOTENCY_CONFLICT':'请求标识已用于其他操作','SESSION_CONFLICT':'会话状态已变化',
    'VALIDATION_ERROR':'请求参数不符合要求','DEVICE_CONTENT_UNSUPPORTED':'当前内容不适合设备显示',
    'REQUEST_TOO_LARGE':'请求体超过限制','RATE_LIMITED':'请求过于频繁，请稍后再试',
    'DEPENDENCY_UNAVAILABLE':'服务暂不可用','REQUEST_OUTCOME_UNKNOWN':'请求结果未知，请先读取会话',
    'CAPABILITY_UNAVAILABLE':'暂不可用，请家长在网页查看',
    'PAID_BUDGET_EXHAUSTED':'本次使用额度已用完','PAID_SOURCE_UNRESOLVED':'原请求结果尚未确认',
    'PAID_RESULT_UNAVAILABLE':'原请求结果暂不可取','REQUEST_IN_PROGRESS':'原请求正在处理',
}


def failure(request, exc):
    headers=dict(NO_STORE)
    limited=exc.status==429 and exc.code=='RATE_LIMITED'
    pending=exc.status==409 and exc.code=='REQUEST_IN_PROGRESS'
    if limited:
        headers['Retry-After']='60'
    elif pending:
        headers['Retry-After']='3'
    return JSONResponse({'error':{'code':exc.code,'message':MESSAGES.get(exc.code,'请求未能完成'),
                                  'retryable':limited or (pending and request.method=='GET') or (exc.status==503 and request.method=='GET')},
                         'requestId':request.state.request_id},status_code=exc.status,headers=headers)


def success(request,data,status):
    if status==204:
        return Response(status_code=204,headers=NO_STORE)
    return JSONResponse({'data':data,'requestId':request.state.request_id},status_code=status,headers=NO_STORE)


def unique_object(pairs):
    result={}
    for key,value in pairs:
        if key in result: raise ValueError('duplicate key')
        result[key]=value
    return result


def reject_constant(_):
    raise ValueError('invalid JSON constant')


async def read_body(request, expect_json):
    lengths=request.headers.getlist('content-length')
    if len(lengths)>1 or (lengths and re.fullmatch(r'[0-9]{1,10}',lengths[0]) is None):
        raise DeviceAuthError(422,'VALIDATION_ERROR')
    if lengths and int(lengths[0])>2048:
        raise DeviceAuthError(413,'REQUEST_TOO_LARGE')
    raw=bytearray()
    async for chunk in request.stream():
        if len(raw)+len(chunk)>2048:
            raise DeviceAuthError(413,'REQUEST_TOO_LARGE')
        raw.extend(chunk)
    if not expect_json:
        if raw: raise DeviceAuthError(422,'VALIDATION_ERROR')
        return None
    media_types = request.headers.getlist('content-type')
    if (len(media_types) != 1 or ',' in media_types[0]
            or media_types[0].split(';', 1)[0].strip().lower() != 'application/json'):
        raise DeviceAuthError(422,'VALIDATION_ERROR')
    try:
        doc=json.loads(raw.decode('utf-8'),object_pairs_hook=unique_object,parse_constant=reject_constant)
        # Fields are strictly flat scalars in the services. Reject invalid Unicode here.
        nodes=0
        def check(value,depth=0):
            nonlocal nodes
            nodes += 1
            if depth>12 or nodes>2048: raise ValueError('depth or nodes')
            if isinstance(value,str):
                if '\0' in value: raise ValueError('NUL')
                value.encode('utf-8')
            elif isinstance(value,dict):
                if len(value)>128: raise ValueError('container')
                for k,v in value.items(): check(k,depth+1);check(v,depth+1)
            elif isinstance(value,list):
                if len(value)>128: raise ValueError('container')
                for v in value: check(v,depth+1)
        check(doc)
        return doc
    except (ValueError,UnicodeError,RecursionError):
        raise DeviceAuthError(422,'VALIDATION_ERROR') from None


def execute(request,operation,body):
    config=DeviceConfig.from_env()
    if not config.usable:
        return failure(request,DeviceAuthError(503,'DEPENDENCY_UNAVAILABLE'))
    try:
        with closing(connect()) as db,db:
            db.execute('BEGIN IMMEDIATE')
            now=int(time.time()*1000)
            try:
                if operation=='claim':
                    if request.headers.getlist('cookie') or request.headers.getlist('authorization'):
                        raise DeviceAuthError(401,'AUTH_REQUIRED')
                    source=request.client.host if request.client else 'unknown'
                    data=claim_pairing(db,config,body=body,source=source,now=now)
                    return success(request,data,201)
                if request.headers.getlist('authorization') or len(request.headers.getlist('cookie'))>1:
                    raise DeviceAuthError(401,'AUTH_REQUIRED')
                # Reuse the real Cookie/CSRF identity predicate, not authorized_db:
                # its read-side settlement can queue reports, which A2 must never do.
                principal,denial=_identify(db,request,csrf=operation in ('issue','cancel'),now=now)
                if denial is not None:
                    denial.headers.update(NO_STORE)
                    return denial
                if principal is None or principal.role!='GUARDIAN' or principal.auth_session_id is None:
                    raise DeviceAuthError(403,'FORBIDDEN')
                if operation=='issue':
                    data=issue_pairing(db,config,guardian=principal.guardian_id,auth_session=principal.auth_session_id,body=body,now=now)
                    return success(request,data,201)
                if operation=='status':
                    data=pairing_status(db,config,guardian=principal.guardian_id,session_id=body,now=now)
                    return success(request,data,200)
                cancel_pairing(db, config, guardian=principal.guardian_id, auth_session=principal.auth_session_id,
                               pairing_id=body, now=now)
                return success(request,None,204)
            except DeviceAuthError as exc:
                # Expected denial commits rate counters/failed proof and terminal state.
                # SQLite errors escape and rollback the entire write.
                return failure(request,exc)
    except sqlite3.Error:
        return failure(request,DeviceAuthError(503,'DEPENDENCY_UNAVAILABLE'))


async def dispatch(request,operation,argument=None):
    try:
        if operation=='status':
            values=request.query_params.multi_items()
            if len(values)!=1 or values[0][0]!='readingSessionId' or re.fullmatch(r'[1-9][0-9]{0,15}',values[0][1]) is None:
                raise DeviceAuthError(422,'VALIDATION_ERROR')
            await read_body(request,False)
            body=int(values[0][1])
        else:
            if request.query_params.multi_items():
                raise DeviceAuthError(422,'VALIDATION_ERROR')
            body=await read_body(request,operation in ('claim','issue'))
            if operation=='cancel': body=argument
        return await run_in_threadpool(execute,request,operation,body)
    except DeviceAuthError as exc:
        return failure(request,exc)


@router.post('/pairing-sessions',status_code=201)
async def issue(request:Request):
    return await dispatch(request,'issue')


@router.get('/pairing-sessions')
async def status(request:Request):
    return await dispatch(request,'status')


@router.post('/pairings/claim',status_code=201)
async def claim(request:Request):
    return await dispatch(request,'claim')


@router.delete('/pairing-sessions/{pairing_id}',status_code=204)
async def cancel(request:Request,pairing_id:str):
    return await dispatch(request,'cancel',pairing_id)


def device_headers(request):
    return request.headers.getlist("authorization"),request.headers.getlist("cookie")


class CheckedImageResponse(Response):
    """Recheck in a fresh snapshot just before ASGI response-start; no lock during network I/O."""
    def __init__(self,request,content,visit,config,authorization,cookies):
        super().__init__(content,media_type="image/jpeg",headers={**NO_STORE,"X-Content-Type-Options":"nosniff"})
        self.request,self.visit,self.config=request,visit,config
        self.authorization,self.cookies=authorization,cookies

    async def __call__(self,scope,receive,send):
        try:
            current=await run_in_threadpool(fresh_visit,self.config,self.authorization,self.cookies,"media:image")
            if current!=self.visit:
                raise DeviceAuthError(404,"RESOURCE_NOT_FOUND")
        except DeviceAuthError as exc:
            return await failure(self.request,exc)(scope,receive,send)
        except sqlite3.Error:
            return await failure(self.request,DeviceAuthError(503,"DEPENDENCY_UNAVAILABLE"))(scope,receive,send)
        await super().__call__(scope,receive,send)


def reading_execute(request,operation,body):
    config=DeviceConfig.from_env()
    authorization,cookies=device_headers(request)
    try:
        reserve_request(config,authorization,cookies,operation)
        if operation=="assignment":
            return success(request,assignment_with_media(config,authorization=authorization,cookies=cookies),200)
        if operation=="media":
            image,visit=read_device_image(config,authorization=authorization,cookies=cookies,key=body)
            return CheckedImageResponse(request,image,visit,config,authorization,cookies)
        with closing(connect()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            try:
                status,data=save_device_page_event(db,config,authorization=authorization,cookies=cookies,
                    body=body,now_ms=int(time.time()*1000),request_id=request.state.request_id)
            except DeviceAuthError as exc:
                # Stable expected failure receipts commit; unexpected failures roll back.
                return failure(request,exc)
        # Successful event/replay may be retained even if revoked before delivery.
        with closing(connect()) as db,db:
            db.execute("BEGIN")
            authenticate_device(db,config,authorization=authorization,cookies=cookies,
                required_scope="reading:page-change",now_ms=int(time.time()*1000))
        return success(request,data,status)
    except DeviceAuthError as exc:
        return failure(request,exc)
    except sqlite3.Error:
        return failure(request,DeviceAuthError(504,"REQUEST_OUTCOME_UNKNOWN") if operation=="event" else DeviceAuthError(503,"DEPENDENCY_UNAVAILABLE"))


async def reading_dispatch(request,operation,key=None):
    try:
        if request.query_params.multi_items():
            raise DeviceAuthError(422,"VALIDATION_ERROR")
        body=await read_body(request,operation=="event")
        return await run_in_threadpool(reading_execute,request,operation,key if operation=="media" else body)
    except DeviceAuthError as exc:
        return failure(request,exc)


@router.get("/me/assignment")
async def assignment(request:Request):
    return await reading_dispatch(request,"assignment")


@router.post("/me/events",status_code=201)
async def events(request:Request):
    return await reading_dispatch(request,"event")


@router.get("/me/media/{resource_key}")
async def media(request:Request,resource_key:str):
    # Exact disjoint audio namespace (38 chars vs A's 43-char image key).
    # Do not intercept legitimate A image keys with an audio-like prefix.
    if (getattr(request.app.state,"sealed_device_b_routes",False)
            and re.fullmatch(r"audio-[A-Za-z0-9_-]{32}",resource_key)):
        from app.api.v1.device_paid import deny_audio
        return await deny_audio(request)
    return await reading_dispatch(request,"media",resource_key)
