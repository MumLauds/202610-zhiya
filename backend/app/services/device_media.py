"""A5 bounded current-visit JPEG. No source-path fallback or persisted device cache."""
import hashlib
import hmac
import json
import re
import threading
import time
from contextlib import closing
from dataclasses import dataclass
from io import BytesIO

from PIL import Image, ImageOps

from app.db.connection import connect
from app.services import story_media
from app.services.device_auth import DeviceAuthError, authenticate_device
from app.services.device_reading import build_assignment
from app.services.device_pairing import canonical32

# Conservative draft limits; H12 must validate memory/timing and final color.
MAX_SOURCE_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 8_000_000
MAX_MANIFEST = 2 * 1024 * 1024
MAX_JPEG = 256 * 1024
CONVERSIONS = threading.BoundedSemaphore(2)


def unavailable():
    raise DeviceAuthError(503, "DEPENDENCY_UNAVAILABLE")


def bounded_read(path, limit):
    with path.open("rb") as stream:
        return stream.read(limit+1)


def pinned_blob_name(db, version, page):
    """Consume only already frozen metadata. No lazy import/rebinding of mutable sources.
    Reuse the Web snapshot identity/path format; legacy unbound manifests require
    existing Web migration/repair before device delivery, not implicit adoption.
    """
    try:
        raw=version["approved_page_media_json"]
        if raw is not None:
            if len(raw.encode("utf-8")) > MAX_MANIFEST:
                unavailable()
            pages=json.loads(raw)
        else:
            root=story_media._pin_store_root()
            identity=story_media._identity_for_row(version,version["storybook_source_type"])
            pages=None
            version_id = str(version["id"])
            for name in (f"{version_id}.released", version_id):
                if name == version_id:
                    # A staged draft supersedes the original layout for Web release pinning.
                    draft, draft_binding = story_media._manifest_paths(root, f"{version_id}.draft")
                    if draft.exists() or draft_binding.exists():
                        break
                meta,binding=story_media._manifest_paths(root,name)
                try:
                    data=bounded_read(meta,MAX_MANIFEST)
                except FileNotFoundError:
                    if binding.exists(): unavailable()
                    continue
                if len(data)>MAX_MANIFEST:
                    unavailable()
                if bounded_read(binding,64)!=hashlib.sha256(data).hexdigest().encode("ascii"):
                    unavailable()
                manifest=json.loads(data)
                if (not isinstance(manifest, dict) or manifest.get("identity") != identity
                        or "cover" not in manifest or not isinstance(manifest.get("pages"), dict)):
                    unavailable()
                pages=manifest.get("pages")
                break
            if pages is None:
                raw_ref=db.execute("SELECT image_ref FROM story_pages WHERE version_id=? AND page_no=?",
                                   (version["id"],page)).fetchone()
                if raw_ref and story_media._image_path_parts(raw_ref[0]):
                    unavailable()
                return None
        if not isinstance(pages,dict):
            unavailable()
        entry=pages.get(str(page))
        if entry is None:
            return None
        if not isinstance(entry,dict):
            unavailable()
        blob=entry.get("blob")
        if not isinstance(blob,str) or not story_media.BLOB_NAME_RE.fullmatch(blob):
            unavailable()
        return blob
    except (OSError,ValueError,TypeError,RecursionError,UnicodeError):
        unavailable()


@dataclass(frozen=True)
class Visit:
    generation: str
    pairing_id: str
    session: int
    version: int
    page: int
    arrival: int
    blob: str | None


def current_visit(db,config,*,authorization,cookies,now_ms,scope):
    principal=authenticate_device(db,config,authorization=authorization,cookies=cookies,
                                  required_scope=scope,now_ms=now_ms)
    row=db.execute("SELECT current_page_no FROM reading_sessions WHERE id=?",(principal.session_id,)).fetchone()
    version=db.execute("""SELECT v.*,b.source_type AS storybook_source_type FROM story_versions v
        JOIN storybooks b ON b.id=v.storybook_id WHERE v.id=?""",(principal.version_id,)).fetchone()
    arrival=db.execute("""SELECT COALESCE(MAX(id),0) FROM interaction_events WHERE session_id=? AND version_id=?
        AND result_status='SUCCESS' AND event_type IN ('STARTED','PAGE_CHANGED','BRANCH_CHOSEN')""",
        (principal.session_id,principal.version_id)).fetchone()[0]
    if row is None or version is None or not arrival:
        raise DeviceAuthError(404,"RESOURCE_NOT_FOUND")
    blob=pinned_blob_name(db,version,row[0])
    return Visit(principal.generation,principal.pairing_id,principal.session_id,principal.version_id,row[0],arrival,blob)


def media_key(config,visit):
    if visit.blob is None:
        return None
    message=json.dumps([visit.generation,visit.pairing_id,visit.session,visit.version,visit.page,visit.arrival,visit.blob],
                       separators=(",",":")).encode("ascii")
    return canonical32(hmac.new(config.keys[2],b"zhiya-device-image-v1\0"+message,hashlib.sha256).digest())


def jpeg_from_bytes(data):
    if not data or len(data)>MAX_SOURCE_BYTES:
        return None
    try:
        with Image.open(BytesIO(data),formats=story_media.IMAGE_FORMATS) as probe:
            if probe.width*probe.height>MAX_PIXELS or getattr(probe,"n_frames",1)!=1:
                return None
            fmt=probe.format
            if fmt=="PNG" and not data.endswith(b"\0\0\0\0IEND\xae\x42\x60\x82"): return None
            if fmt=="JPEG" and not data.endswith(b"\xff\xd9"): return None
            if fmt=="WEBP" and int.from_bytes(data[4:8],"little")+8!=len(data): return None
            probe.verify()
        with Image.open(BytesIO(data),formats=(fmt,)) as source:
            source.load()
            image=ImageOps.exif_transpose(source)
            # Fixed white background draft, no transparent-to-black conversion.
            if image.has_transparency_data:
                foreground=image.convert("RGBA")
                rgb=Image.new("RGB",foreground.size,(255,255,255))
                rgb.paste(foreground,mask=foreground.getchannel("A"))
            else:
                rgb=image.convert("RGB")
            rgb.thumbnail((400,300),Image.Resampling.LANCZOS)
            for quality in (85,70,55,40):
                output=BytesIO()
                rgb.save(output,format="JPEG",quality=quality,progressive=False,optimize=False)
                result=output.getvalue()
                if len(result)<=MAX_JPEG:
                    return result
        return None
    except (OSError,ValueError,SyntaxError,EOFError,Image.DecompressionBombError):
        return None


def render_visit(visit):
    if visit.blob is None:
        return None
    try:
        with story_media._open_pinned_blob(visit.blob) as stream:
            if stream is None: unavailable()
            data=stream.read(MAX_SOURCE_BYTES+1)
        if len(data)>MAX_SOURCE_BYTES:
            return None
        if not hmac.compare_digest(hashlib.sha256(data).hexdigest(),visit.blob.partition(".")[0]):
            unavailable()
        return jpeg_from_bytes(data)
    except story_media.MediaDependencyError:
        unavailable()


def now():
    return int(time.time()*1000)


def fresh_visit(config,authorization,cookies,scope):
    with closing(connect()) as db,db:
        db.execute("BEGIN")
        return current_visit(db,config,authorization=authorization,cookies=cookies,now_ms=now(),scope=scope)


def assignment_with_media(config,*,authorization,cookies):
    if not CONVERSIONS.acquire(blocking=False):
        unavailable()
    try:
        visit=fresh_visit(config,authorization,cookies,"assignment:read")
        jpeg=render_visit(visit)
        # Never return a stale page or handle after conversion.
        with closing(connect()) as db,db:
            db.execute("BEGIN")
            fresh=current_visit(db,config,authorization=authorization,cookies=cookies,now_ms=now(),scope="assignment:read")
            if visit!=fresh:
                unavailable()
            data=build_assignment(db,config,authorization=authorization,cookies=cookies,now_ms=now())
            data["page"]["imageRef"]=media_key(config,fresh) if jpeg is not None else None
            return data
    finally:
        CONVERSIONS.release()


def read_device_image(config,*,authorization,cookies,key):
    if not CONVERSIONS.acquire(blocking=False):
        unavailable()
    try:
        visit=fresh_visit(config,authorization,cookies,"media:image")
        expected=media_key(config,visit)
        if not isinstance(key,str) or re.fullmatch(r"[A-Za-z0-9_-]{1,256}",key) is None or expected is None or not hmac.compare_digest(key,expected):
            raise DeviceAuthError(404,"RESOURCE_NOT_FOUND")
        jpeg=render_visit(visit)
        fresh=fresh_visit(config,authorization,cookies,"media:image")
        if visit!=fresh or jpeg is None:
            raise DeviceAuthError(404,"RESOURCE_NOT_FOUND")
        return jpeg,visit
    finally:
        CONVERSIONS.release()
