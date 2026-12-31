"""AI4 Care Sign-off web app (FastAPI).

Gemini reads each synthetic document; plain code compares them; a caregiver
reviews every flag and signs off; the app issues a signed receipt.
Uploaded files are processed in memory and are not written to disk.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from ai4_care import extract, explain, live
from ai4_care.checks import KIND_LABEL, build_schedule, run_checks
from ai4_care.keys import load_or_create
from ai4_care.receipts import DECISIONS, CareReceiptSigner, build_binding, verify_receipt

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = Path(os.environ.get("CARE_SAMPLES_DIR", ROOT / "samples"))
STATIC = Path(__file__).resolve().parent / "static"
CACHE_DIR = os.environ.get("CARE_CACHE_DIR")

SESSION_COOKIE = "ai4_care_session"
MAX_SESSIONS = 300
SESSION_IDLE_S = 3600
MAX_PACKETS_PER_SESSION = 6
MAX_FILES = 8
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_TOTAL_BYTES = 24 * 1024 * 1024
ALLOWED = {"application/pdf": ".pdf", "image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}

DISCLAIMER = ("Demo with synthetic data only. Not medical advice. AI4 Care Sign-off organizes what your "
              "documents say. Ask a pharmacist or clinician before changing any medicine.")

app = FastAPI(title="AI4 Care Sign-off", docs_url=None, redoc_url=None, openapi_url=None)
signer = CareReceiptSigner(load_or_create(os.environ.get("CARE_SIGNING_KEY") or None))

_lock = threading.Lock()
_sessions: dict[str, dict[str, Any]] = {}
_ip_hits: dict[str, deque[float]] = defaultdict(deque)
_global_hits: deque[float] = deque()
_read_cache: dict[str, dict[str, Any]] = {}
_pool = ThreadPoolExecutor(max_workers=4)
# PDFium is not thread-safe: concurrent renders corrupted the heap and killed the process.
_render_lock = threading.Lock()


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _rate_limit(request: Request, cost: int = 1) -> None:
    """Per-IP and global daily caps on Gemini-backed packet reads."""
    ip_cap = _env_int("CARE_IP_DAILY_CAP", 40)
    global_cap = _env_int("CARE_GLOBAL_DAILY_CAP", 600)
    now = time.time()
    ip = _client_ip(request)
    with _lock:
        while _global_hits and now - _global_hits[0] > 86400:
            _global_hits.popleft()
        if global_cap > 0 and len(_global_hits) + cost > global_cap:
            raise HTTPException(429, "The demo has reached its daily limit for Gemini reads. Please try again tomorrow.")
        hits = _ip_hits[ip]
        while hits and now - hits[0] > 86400:
            hits.popleft()
        if ip_cap > 0 and len(hits) + cost > ip_cap:
            raise HTTPException(429, "Daily limit for your network reached. Please try again tomorrow.")
        for _ in range(cost):
            hits.append(now)
            _global_hits.append(now)
        if len(_ip_hits) > 5000:
            for k in [k for k, v in _ip_hits.items() if not v or now - v[-1] > 86400]:
                _ip_hits.pop(k, None)


def _session(request: Request, response_holder: dict[str, Any]) -> dict[str, Any]:
    sid = request.cookies.get(SESSION_COOKIE)
    now = time.time()
    with _lock:
        for k in [k for k, v in _sessions.items() if now - v["touched"] > SESSION_IDLE_S]:
            _sessions.pop(k, None)
        if sid and sid in _sessions:
            s = _sessions[sid]
            s["touched"] = now
            return s
        if len(_sessions) >= MAX_SESSIONS:
            oldest = min(_sessions, key=lambda k: _sessions[k]["touched"])
            _sessions.pop(oldest, None)
        sid = secrets.token_urlsafe(24)
        s = {"touched": now, "packets": {}}
        _sessions[sid] = s
    response_holder["set_cookie"] = sid
    return s


def _finish(payload: Any, holder: dict[str, Any], status: int = 200) -> JSONResponse:
    resp = JSONResponse(payload, status_code=status)
    if "set_cookie" in holder:
        resp.set_cookie(SESSION_COOKIE, holder["set_cookie"], httponly=True, secure=True, samesite="lax", max_age=SESSION_IDLE_S)
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _manifest() -> dict[str, Any]:
    return json.loads((SAMPLES / "manifest.json").read_text())


def _kind_from_name(name: str) -> str:
    n = name.lower()
    if n.startswith("discharge"):
        return "discharge_summary"
    if n.startswith("home"):
        return "home_care_plan"
    if n.startswith("label"):
        return "medicine_label"
    return "other"


def _sniff(data: bytes, declared: str | None) -> str | None:
    if data.startswith(b"%PDF"):
        return "application/pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _page_count(data: bytes, mime: str) -> int:
    if mime != "application/pdf":
        return 1
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(data)
    try:
        return len(doc)
    finally:
        doc.close()


def _cache_get(key: str) -> dict[str, Any] | None:
    if key in _read_cache:
        return _read_cache[key]
    if CACHE_DIR:
        p = Path(CACHE_DIR) / f"{key}.json"
        if p.exists():
            try:
                return json.loads(p.read_text())
            except (OSError, ValueError):
                return None
    return None


def _cache_put(key: str, value: dict[str, Any]) -> None:
    _read_cache[key] = value
    if CACHE_DIR:
        try:
            Path(CACHE_DIR).mkdir(parents=True, exist_ok=True)
            (Path(CACHE_DIR) / f"{key}.json").write_text(json.dumps(value))
        except OSError:
            pass


def _read_one(doc: dict[str, Any], allow_cache: bool) -> dict[str, Any]:
    key = hashlib.sha256(doc["data"] + extract.DEFAULT_MODEL.encode()).hexdigest()
    if allow_cache:
        cached = _cache_get(key)
        if cached:
            return {**cached, "reused": True}
    last_err: Exception | None = None
    for attempt in range(2):
        try:
            result = extract.read_document(doc["data"], doc["mime"])
            break
        except Exception as exc:  # transient API errors: retry once
            last_err = exc
            time.sleep(1.5 * (attempt + 1))
    else:
        raise HTTPException(502, f"Gemini could not read {doc['filename']}: {type(last_err).__name__}")
    stored = {"reading": result["reading"], "model": result["model"], "elapsed_ms": result["elapsed_ms"],
              "read_at": time.time()}
    if allow_cache:
        _cache_put(key, stored)
    return {**stored, "reused": False}


def _analyze(files: list[dict[str, Any]], *, label: str, packet_id: str | None, allow_cache: bool) -> dict[str, Any]:
    futures = [_pool.submit(_read_one, f, allow_cache) for f in files]
    with _render_lock:
        counts = [_page_count(f["data"], f["mime"]) for f in files]
    docs = []
    for i, (f, fut) in enumerate(zip(files, futures)):
        r = fut.result()
        reading = r["reading"]
        kind = f.get("kind") or reading.get("document_kind") or "other"
        if kind not in KIND_LABEL:
            kind = "other"
        docs.append({
            "doc_id": f"D{i + 1}",
            "filename": f["filename"],
            "kind": kind,
            "kind_label": KIND_LABEL[kind],
            "mime": f["mime"],
            "sha256": hashlib.sha256(f["data"]).hexdigest(),
            "bytes": len(f["data"]),
            "pages": counts[i],
            "data": f["data"],
            "reading": reading,
            "read_model": r["model"],
            "read_ms": r["elapsed_ms"],
            "read_reused": r["reused"],
            "read_at": r["read_at"],
        })
    flags = run_checks(docs)
    schedule = build_schedule(docs, flags)
    try:
        explanation = explain.explain_flags(flags)
    except Exception as exc:
        explanation = {"overview": "Gemini explanations are unavailable right now. The flags and their source quotes are shown below.",
                       "explanations": [], "general_questions": [], "error": type(exc).__name__, "advice_filter": []}
    return {
        "packet_id": secrets.token_urlsafe(12),
        "label": label,
        "sample_id": packet_id,
        "created": time.time(),
        "documents": docs,
        "flags": flags,
        "schedule": schedule,
        "explanation": explanation,
        "decisions": {},
        "receipt": None,
        "model": extract.DEFAULT_MODEL,
    }


def _public_packet(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "packet_id": p["packet_id"],
        "label": p["label"],
        "sample_id": p["sample_id"],
        "model": p["model"],
        "documents": [{k: d[k] for k in ("doc_id", "filename", "kind", "kind_label", "mime", "sha256", "bytes", "pages",
                                          "reading", "read_model", "read_ms", "read_reused")} for d in p["documents"]],
        "flags": p["flags"],
        "schedule": p["schedule"],
        "explanation": p["explanation"],
        "decisions": p["decisions"],
        "receipt": p["receipt"],
        "disclaimer": DISCLAIMER,
    }


def _get_packet(session: dict[str, Any], packet_id: str) -> dict[str, Any]:
    p = session["packets"].get(packet_id)
    if not p:
        raise HTTPException(404, "packet not found or expired; start again")
    return p


def _store(session: dict[str, Any], packet: dict[str, Any]) -> None:
    packets = session["packets"]
    packets[packet["packet_id"]] = packet
    while len(packets) > MAX_PACKETS_PER_SESSION:
        oldest = min(packets, key=lambda k: packets[k]["created"])
        packets.pop(oldest, None)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Content-Security-Policy",
                                "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                                "font-src 'self' https://fonts.gstatic.com; script-src 'self'; connect-src 'self' wss://generativelanguage.googleapis.com; "
                                "media-src 'self' blob:; frame-ancestors 'none'")
    return response


@app.get("/healthz")
def healthz() -> dict[str, Any]:
    return {"ok": True, "service": "ai4-care-signoff", "model": extract.DEFAULT_MODEL,
            "gemini_configured": bool(os.environ.get("GOOGLE_API_KEY")), "signer_key_id": signer.key_id}


@app.get("/api/info")
def info() -> dict[str, Any]:
    return {"model": extract.DEFAULT_MODEL, "signer_public_key": signer.public_key_hex, "signer_key_id": signer.key_id,
            "disclaimer": DISCLAIMER, "decisions": list(DECISIONS)}


@app.get("/api/samples")
def samples() -> dict[str, Any]:
    return _manifest()


@app.get("/samples/{packet}/{name}")
def sample_file(packet: str, name: str) -> FileResponse:
    manifest = _manifest()
    if packet not in manifest or name not in {f["name"] for f in manifest[packet]["files"]}:
        raise HTTPException(404, "not found")
    return FileResponse(SAMPLES / packet / name)


@app.post("/api/packets/sample")
async def start_sample(request: Request) -> JSONResponse:
    body = await request.json()
    sample_id = str(body.get("sample_id", ""))
    manifest = _manifest()
    if sample_id not in manifest:
        raise HTTPException(404, "unknown sample packet")
    holder: dict[str, Any] = {}
    session = _session(request, holder)
    _rate_limit(request)
    files = []
    for f in manifest[sample_id]["files"]:
        path = SAMPLES / sample_id / f["name"]
        mime = "application/pdf" if path.suffix == ".pdf" else "image/jpeg"
        files.append({"filename": f["name"], "mime": mime, "kind": f["kind"], "data": path.read_bytes()})
    packet = _analyze(files, label=manifest[sample_id]["title"], packet_id=sample_id, allow_cache=True)
    _store(session, packet)
    return _finish(_public_packet(packet), holder)


@app.post("/api/packets/upload")
async def start_upload(request: Request, files: list[UploadFile] = File(...)) -> JSONResponse:
    if not files or len(files) > MAX_FILES:
        raise HTTPException(400, f"upload between 1 and {MAX_FILES} files")
    holder: dict[str, Any] = {}
    session = _session(request, holder)
    items = []
    total = 0
    for uf in files:
        data = await uf.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(413, f"{uf.filename}: file larger than 8 MB")
        total += len(data)
        mime = _sniff(data, uf.content_type)
        if mime is None:
            raise HTTPException(415, f"{uf.filename}: only PDF, JPEG, PNG or WebP files are accepted")
        name = Path(uf.filename or "document").name[:80]
        items.append({"filename": name, "mime": mime, "kind": None, "data": data})
    if total > MAX_TOTAL_BYTES:
        raise HTTPException(413, "packet larger than 24 MB")
    _rate_limit(request)
    packet = _analyze(items, label="Uploaded packet (synthetic documents only)", packet_id=None, allow_cache=False)
    _store(session, packet)
    return _finish(_public_packet(packet), holder)


@app.get("/api/packets/{packet_id}")
def get_packet(packet_id: str, request: Request) -> JSONResponse:
    holder: dict[str, Any] = {}
    session = _session(request, holder)
    return _finish(_public_packet(_get_packet(session, packet_id)), holder)


@app.get("/api/packets/{packet_id}/docs/{doc_id}/page/{page}.png")
def doc_page(packet_id: str, doc_id: str, page: int, request: Request) -> Response:
    holder: dict[str, Any] = {}
    session = _session(request, holder)
    p = _get_packet(session, packet_id)
    doc = next((d for d in p["documents"] if d["doc_id"] == doc_id), None)
    if not doc:
        raise HTTPException(404, "document not found")
    from PIL import Image
    with _render_lock:
        png = _render_page(doc, page)
    resp = Response(png, media_type="image/png")
    resp.headers["Cache-Control"] = "private, max-age=600"
    return resp


def _render_page(doc: dict[str, Any], page: int) -> bytes:
    from PIL import Image
    if doc["mime"] == "application/pdf":
        import pypdfium2 as pdfium
        pdf = pdfium.PdfDocument(doc["data"])
        try:
            if page < 1 or page > len(pdf):
                raise HTTPException(404, "page not found")
            img = pdf[page - 1].render(scale=1.6).to_pil().convert("RGB")
        finally:
            pdf.close()
    else:
        img = Image.open(io.BytesIO(doc["data"])).convert("RGB")
        img.thumbnail((1400, 1400))
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


@app.post("/api/packets/{packet_id}/review")
async def review(packet_id: str, request: Request) -> JSONResponse:
    body = await request.json()
    holder: dict[str, Any] = {}
    session = _session(request, holder)
    p = _get_packet(session, packet_id)
    if p["receipt"]:
        raise HTTPException(409, "this packet is already signed off")
    flag_id = str(body.get("flag_id", ""))
    decision = body.get("decision")
    if flag_id not in {f["flag_id"] for f in p["flags"]}:
        raise HTTPException(404, "unknown flag")
    if decision is None:
        p["decisions"].pop(flag_id, None)
    elif decision in DECISIONS:
        p["decisions"][flag_id] = decision
    else:
        raise HTTPException(400, "unknown decision")
    return _finish({"decisions": p["decisions"]}, holder)


@app.post("/api/packets/{packet_id}/signoff")
async def signoff(packet_id: str, request: Request) -> JSONResponse:
    body = await request.json()
    holder: dict[str, Any] = {}
    session = _session(request, holder)
    p = _get_packet(session, packet_id)
    if p["receipt"]:
        return _finish({"receipt": p["receipt"]}, holder)
    missing = [f["flag_id"] for f in p["flags"] if f["flag_id"] not in p["decisions"]]
    if missing:
        raise HTTPException(409, "review every flag before signing off: " + ", ".join(missing))
    label = str(body.get("caregiver_label") or "Caregiver (demo)").strip()[:60] or "Caregiver (demo)"
    binding = build_binding(documents=p["documents"], flags=p["flags"], schedule=p["schedule"],
                            decisions=p["decisions"], caregiver_label=label, model=p["model"])
    summary = {
        "flags_total": len(p["flags"]),
        "confirmed_as_written": sum(1 for v in p["decisions"].values() if v == "confirmed_as_written"),
        "asked_pharmacist": sum(1 for v in p["decisions"].values() if v == "asked_pharmacist"),
        "excluded": sum(1 for v in p["decisions"].values() if v == "excluded"),
    }
    p["receipt"] = signer.issue(binding=binding, packet_label=p["label"], signed_off_at=time.time(), review_summary=summary)
    p["signed_documents"] = [{"filename": d["filename"], "sha256": d["sha256"]} for d in p["documents"]]
    return _finish({"receipt": p["receipt"]}, holder)


def _presented_from_packet(p: dict[str, Any], swap: str | None) -> list[dict[str, Any]]:
    presented = []
    target = None
    if swap:
        labels = [d for d in p["documents"] if d["kind"] == "medicine_label"]
        flagged = {s["doc_id"] for f in p["flags"] for s in f["sources"]}
        target = next((d["doc_id"] for d in labels if d["doc_id"] in flagged), labels[0]["doc_id"] if labels else p["documents"][0]["doc_id"])
    for d in p["documents"]:
        data = _altered_copy(d) if d["doc_id"] == target else d["data"]
        presented.append({"filename": d["filename"], "sha256": hashlib.sha256(data).hexdigest()})
    return presented


def _altered_copy(doc: dict[str, Any]) -> bytes:
    """A visibly edited copy of a label, used only for the swap demo."""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.open(io.BytesIO(doc["data"])).convert("RGB")
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 34)
    draw.rectangle([60, img.height - 150, 520, img.height - 100], fill=(255, 255, 255))
    draw.text((70, img.height - 145), "EDITED COPY (SWAP DEMO)", font=font, fill=(120, 30, 30))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


@app.post("/api/packets/{packet_id}/verify")
async def verify_packet(packet_id: str, request: Request) -> JSONResponse:
    body = await request.json()
    holder: dict[str, Any] = {}
    session = _session(request, holder)
    p = _get_packet(session, packet_id)
    if not p["receipt"]:
        raise HTTPException(409, "sign off first")
    swap = body.get("swap")
    presented = _presented_from_packet(p, swap)
    result = verify_receipt(p["receipt"], presented_documents=presented, trusted_key_hex=signer.public_key_hex)
    result["presented_documents"] = presented
    result["swapped"] = bool(swap)
    return _finish(result, holder)


@app.post("/api/verify")
async def verify_any(request: Request) -> JSONResponse:
    body = await request.json()
    receipt = body.get("receipt")
    presented = body.get("documents")
    if not isinstance(receipt, dict):
        raise HTTPException(400, "receipt must be a JSON object")
    if presented is not None and not isinstance(presented, list):
        raise HTTPException(400, "documents must be a list of {filename, sha256}")
    return JSONResponse(verify_receipt(receipt, presented_documents=presented, trusted_key_hex=signer.public_key_hex),
                        headers={"Cache-Control": "no-store"})


DECISION_LABELS = {"confirmed_as_written": "confirmed as written in the document",
                   "asked_pharmacist": "asked the pharmacist", "excluded": "left out of the schedule"}
_voice_hits: dict[str, deque[float]] = defaultdict(deque)


def _voice_rate_limit(request: Request) -> None:
    """Separate hourly cap on ephemeral Live tokens, so voice cannot exhaust the document-read budget."""
    cap = _env_int("CARE_VOICE_IP_HOURLY_CAP", 20)
    now = time.time()
    ip = _client_ip(request)
    with _lock:
        hits = _voice_hits[ip]
        while hits and now - hits[0] > 3600:
            hits.popleft()
        if cap > 0 and len(hits) >= cap:
            raise HTTPException(429, "Voice limit for your network reached. Please try again later.")
        hits.append(now)


@app.post("/api/packets/{packet_id}/live-token")
async def live_token(packet_id: str, request: Request) -> JSONResponse:
    """Mint a one-use ephemeral Gemini Live token and return the packet context for voice read-back."""
    holder: dict[str, Any] = {}
    session = _session(request, holder)
    p = _get_packet(session, packet_id)
    if not os.environ.get("GOOGLE_API_KEY"):
        raise HTTPException(503, "Voice is not configured on this server.")
    _voice_rate_limit(request)
    try:
        tok = await asyncio.to_thread(live.mint_token)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"Could not start a voice session ({type(exc).__name__}).") from exc
    tok["context"] = live.build_context(p, DECISION_LABELS)
    tok["voice_enabled"] = True
    return _finish(tok, holder)


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> FileResponse:
    return FileResponse(STATIC / "favicon.svg", media_type="image/svg+xml")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/verify")
def verify_page() -> FileResponse:
    return FileResponse(STATIC / "verify.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
