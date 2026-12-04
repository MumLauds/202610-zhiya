"""Host-side H13 wire driver, strictly for in-process TestClient.

No CLI production URL, credential file, internet transport or retry worker.
This models selected device recovery rules, not firmware timing/heap/I2S.
"""
from dataclasses import dataclass,field
from datetime import datetime
import re
import secrets

import httpx
from fastapi.testclient import TestClient

from app.services.device_paid_draft import QUESTIONS,transcription_request
from app.services.device_pairing import valid_id,MAX_ID

PREFIX="/api/v1/devices/me"
ASSIGNMENT_TIMEOUT_MS=3000
HARD_DEADLINE_MS=8000


class VirtualDeviceError(Exception):
    pass


@dataclass(frozen=True)
class Pending:
    operation:str
    key:str=field(repr=False)
    session:int
    page:int
    revision:int
    capability_revision:int


class VirtualDevice:
    def __init__(self,http,authorization,clock):
        if not isinstance(http,TestClient):
            raise ValueError("only isolated ASGI TestClient allowed")
        if not isinstance(authorization,str) or not re.fullmatch(r"Bearer [A-Za-z0-9_-]{43}",authorization):
            raise ValueError("synthetic test bearer required")
        self._http=http
        self._authorization=authorization
        self._clock=clock
        self.snapshot=None
        self.pending=None
        self.audio=None
        self._audio_expires_at=None
        self.transcript=None
        self._last_snapshot=None
        self.blocked=False
        self._highest_snapshot=None

    def clear_visible(self):
        self.snapshot=None
        self.audio=None
        self._audio_expires_at=None
        self.transcript=None
        self._last_snapshot=None

    def expire(self):
        if self._last_snapshot is not None and self._clock()-self._last_snapshot>=HARD_DEADLINE_MS:
            self.clear_visible()
        if self._audio_expires_at is not None and self._clock()>=self._audio_expires_at:
            self.audio=None
            self._audio_expires_at=None

    def _send(self,method,path,**kwargs):
        if not self._authorization:
            raise VirtualDeviceError("device authentication lost")
        headers={"Authorization":self._authorization}|kwargs.pop("headers",{})
        response=self._http.request(method,PREFIX+path,headers=headers,follow_redirects=False,**kwargs)
        if response.status_code==401:
            self.clear_visible()
            self._authorization=None
            self._highest_snapshot=None
            self.pending=None
            self.blocked=True
        if response.is_redirect or response.headers.get("cache-control")!="private, no-store":
            self.clear_visible()
            raise VirtualDeviceError("invalid private response")
        return response

    def _data(self,response,status):
        if response.status_code!=status:
            raise VirtualDeviceError("unexpected device status: "+str(response.status_code))
        doc=response.json()
        if (not isinstance(doc,dict) or set(doc)!={"data","requestId"}
                or not isinstance(doc["requestId"],str) or not doc["requestId"]
                or doc["requestId"]!=response.headers.get("x-request-id")):
            raise VirtualDeviceError("invalid device response envelope")
        return doc["data"]

    def refresh(self):
        self.expire()
        started=self._clock()
        previous_start=self._last_snapshot
        try:
            value=self._data(self._send("GET","/assignment"),200)
        except (httpx.TransportError,ValueError):
            # No response or malformed JSON is not a fresh authorization.
            self.clear_visible()
            raise VirtualDeviceError("assignment unavailable or invalid") from None
        except VirtualDeviceError:
            self.clear_visible()
            raise
        elapsed=self._clock()-started
        if (elapsed>=HARD_DEADLINE_MS or
                (previous_start is not None and self._clock()-previous_start>=HARD_DEADLINE_MS)):
            self.clear_visible()
            raise VirtualDeviceError("assignment arrived after hard deadline")
        if elapsed<0 or elapsed>=ASSIGNMENT_TIMEOUT_MS:
            self.clear_visible()
            raise VirtualDeviceError("assignment request deadline exceeded")
        if (not isinstance(value,dict) or not valid_id(value.get("readingSessionId"))
            or not valid_id(value.get("currentPage")) or type(value.get("revision")) is not int
            or not 0<=value["revision"]<=MAX_ID or type(value.get("capabilityRevision")) is not int
            or not 0<=value["capabilityRevision"]<=MAX_ID
            or not isinstance(value.get("capabilities"),dict)
            or set(value["capabilities"])!={"ask","asr","tts"}
            or any(v not in ("AVAILABLE","UNAVAILABLE") for v in value["capabilities"].values())):
            self.clear_visible()
            raise VirtualDeviceError("invalid assignment")
        old=self._highest_snapshot
        if old is not None and (
            value["readingSessionId"]!=old["readingSessionId"] or value["revision"]<old["revision"]
            or (value["revision"]==old["revision"] and value["currentPage"]!=old["currentPage"])
            or value["capabilityRevision"]<old["capabilityRevision"]
            or (value["capabilityRevision"]==old["capabilityRevision"] and value["capabilities"]!=old["capabilities"])):
            self.clear_visible()
            self.blocked=True
            raise VirtualDeviceError("assignment authority changed unexpectedly")
        if old is None or any(value[k]!=old[k] for k in ("currentPage","revision","capabilityRevision")):
            self.audio=None
            self.transcript=None
        if self.pending and not self._matches(value,self.pending,receipt=True):
            self.blocked=True
        self.snapshot=value
        # Retain only non-content version metadata after a hard cutoff.
        self._highest_snapshot={k:value[k] for k in ("readingSessionId","currentPage","revision","capabilityRevision")}
        self._highest_snapshot["capabilities"]=dict(value["capabilities"])
        # The visibility lease starts when this GET was issued, not on receipt.
        self._last_snapshot=started
        return value

    @staticmethod
    def _matches(snapshot,pending,receipt=False):
        return bool(snapshot and snapshot["readingSessionId"]==pending.session
                    and snapshot["currentPage"]==pending.page
                    and snapshot["capabilityRevision"]==pending.capability_revision
                    and snapshot["capabilities"][pending.operation]=="AVAILABLE"
                    and (snapshot["revision"]==pending.revision or
                         (receipt and pending.operation=="ask" and snapshot["revision"]==pending.revision+1)))

    def _begin(self,operation):
        self.expire()
        if self.pending or self.blocked or not self.snapshot:
            raise VirtualDeviceError("refresh or original-key recovery required")
        if self.snapshot["capabilities"][operation]!="AVAILABLE":
            raise VirtualDeviceError("capability unavailable")
        s=self.snapshot
        self.pending=Pending(operation,secrets.token_hex(16),s["readingSessionId"],s["currentPage"],
                             s["revision"],s["capabilityRevision"])
        return self.pending

    def _submit(self,pending,path,**kwargs):
        try:
            response=self._send("POST",path,**kwargs)
        except httpx.TransportError:
            # Keep original key. No new key, retry, or inferred success.
            self.clear_visible()
            raise VirtualDeviceError("unknown request outcome") from None
        status=200 if pending.operation=="asr" else 201
        if response.status_code!=status:
            # Unknown/failed responses retain original key conservatively.
            raise VirtualDeviceError("paid request not confirmed")
        result=self._data(response,status)
        return self._deliver(pending,result)

    def _deliver(self,pending,result):
        self.expire()
        if self.blocked or self.pending!=pending or not self._matches(self.snapshot,pending,receipt=True):
            raise VirtualDeviceError("stale paid result")
        if pending.operation=="ask":
            if not isinstance(result,dict) or result.get("revision")!=pending.revision+1 or not valid_id(result.get("interactionEventId")):
                raise VirtualDeviceError("invalid ASK result")
            # Actual server revision is authoritative. Refresh before more work.
            self.clear_visible()
        elif pending.operation=="asr":
            if (not isinstance(result,dict) or result.get("status")!="RECOGNIZED"
                or type(result.get("reliable")) is not bool or not isinstance(result.get("text"),str)):
                raise VirtualDeviceError("invalid transcript")
            self.transcript=result
        elif pending.operation=="tts":
            url=result.get("audioUrl") if isinstance(result,dict) else None
            if not isinstance(url,str) or not re.fullmatch(PREFIX+r"/media/audio-[A-Za-z0-9_-]{32}",url):
                raise VirtualDeviceError("invalid audio URL")
            try:
                expiry=datetime.fromisoformat(result["expiresAt"])
                if expiry.tzinfo is None:
                    raise ValueError("naive expiry")
                expires_at=int(expiry.timestamp()*1000)
            except (KeyError,TypeError,ValueError,OverflowError):
                raise VirtualDeviceError("invalid audio expiry") from None
            if not self._clock()<expires_at<=self._clock()+300_000:
                raise VirtualDeviceError("invalid audio expiry")
            self.audio=url
            self._audio_expires_at=expires_at
        self.pending=None
        return result

    def ask(self,question):
        if question not in QUESTIONS:
            raise VirtualDeviceError("explicit allowed question required")
        p=self._begin("ask")
        return self._submit(p,"/questions",json={"pageNumber":p.page,"expectedRevision":p.revision,
                                              "clientEventId":p.key,"inputText":question})

    def transcribe(self,wav):
        self.expire()
        if not self.snapshot:
            raise VirtualDeviceError("refresh required")
        s=self.snapshot
        transcription_request(wav,s["readingSessionId"],s["currentPage"],s["revision"])
        p=self._begin("asr")
        boundary="zhiya_test_"+secrets.token_hex(8)
        parts=[b'Content-Disposition: form-data; name="file"; filename="record.wav"\r\nContent-Type: audio/wav\r\n\r\n'+wav]
        for field,value in (("readingSessionId",p.session),("pageNumber",p.page),("revision",p.revision)):
            parts.append(('Content-Disposition: form-data; name="'+field+'"\r\n\r\n'+str(value)).encode("ascii"))
        marker=b"--"+boundary.encode("ascii")
        raw=marker+b"\r\n"+(b"\r\n"+marker+b"\r\n").join(parts)+b"\r\n"+marker+b"--\r\n"
        return self._submit(p,"/voice/transcriptions",content=raw,
                            headers={"Content-Type":"multipart/form-data; boundary="+boundary,"Idempotency-Key":p.key})

    def synthesize(self):
        p=self._begin("tts")
        return self._submit(p,"/voice/syntheses",json={"readingSessionId":p.session,"pageNumber":p.page,
                          "revision":p.revision},headers={"Idempotency-Key":p.key})

    def recover(self):
        pending=self.pending
        if pending is None or self.blocked:
            raise VirtualDeviceError("no recoverable original key")
        self.refresh()
        if self.blocked or not self._matches(self.snapshot,pending,receipt=True):
            raise VirtualDeviceError("original visit or capability changed")
        response=self._send("GET","/paid-operations/"+pending.operation,
                            headers={"Idempotency-Key":pending.key})
        value=self._data(response,200)
        if value.get("state")=="FAILED":
            self.pending=None
            return None
        if value.get("state")!="SUCCEEDED":
            raise VirtualDeviceError("unconfirmed receipt")
        if value.get("result") is None:
            # Lost RAM media is not permission for automatic re-send.
            self.pending=None
            return None
        return self._deliver(pending,value["result"])

    def read_audio(self):
        self.expire()
        if self.audio is None or self.snapshot is None:
            raise VirtualDeviceError("no live audio reference")
        response=self._send("GET",self.audio.removeprefix(PREFIX))
        if response.status_code!=200 or response.headers.get("content-type")!="audio/wav":
            self.audio=None
            raise VirtualDeviceError("audio unavailable")
        if response.headers.get("x-content-type-options")!="nosniff":
            self.audio=None
            raise VirtualDeviceError("unsafe media response")
        self.expire()
        if self.snapshot is None or self.audio is None:
            raise VirtualDeviceError("audio arrived after hard deadline")
        s=self.snapshot
        transcription_request(response.content,s["readingSessionId"],s["currentPage"],s["revision"])
        return response.content
