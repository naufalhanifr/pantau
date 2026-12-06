import hashlib
import json
import time
from contextlib import closing

from fastapi import APIRouter, Header
from fastapi.responses import HTMLResponse, Response

from ..config import PANTAU_YEAR, WEB_DIR
from ..db import connect
from ..services.records import monitoring_rows
from ..templating import render_page

router = APIRouter()

@router.get("/", response_class=HTMLResponse)
def monitoring_page():
    return render_page(WEB_DIR / "monitoring" / "index.html")


@router.get("/api/health")
def health():
    with closing(connect()) as conn:
        conn.execute("SELECT 1 FROM perusahaan LIMIT 1").fetchone()
    return {"status": "ok"}


_data_cache: tuple[float, str, bytes] = (0.0, "", b"")


@router.get("/api/data")
def data(if_none_match: str = Header(default="")):
    global _data_cache

    now = time.monotonic()

    if now - _data_cache[0] >= 30:
        with closing(connect()) as conn:
            rows = monitoring_rows(conn)

        body = json.dumps(
            {
                "data": rows,
                "total_records": len(rows),
                "year": PANTAU_YEAR,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()

        etag = hashlib.sha256(body).hexdigest()
        _data_cache = (now, etag, body)

    _, etag, body = _data_cache

    headers = {
        "ETag": f'"{etag}"',
        "Cache-Control": "no-cache",
    }

    if if_none_match == headers["ETag"]:
        return Response(status_code=304, headers=headers)

    return Response(
        body,
        media_type="application/json",
        headers=headers,
    )
