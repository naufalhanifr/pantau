import gzip
import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, Response

from ..auth import allow
from ..config import WEB_DIR
from ..db import connect, data_version
from ..services.records import monitoring_rows
from ..templating import render_page
from . import year

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
def monitoring_page():
    return render_page(WEB_DIR / "monitoring" / "index.html")


@router.get("/api/health")
def health():
    with connect() as conn:
        conn.execute("SELECT 1 FROM perusahaan LIMIT 1").fetchone()
    return {"status": "ok"}


# /api/data tanpa lingkup BU: ±26 ribu baris (3 MB JSON). Query hanya ~50 ms, tapi menyusun JSON dan gzip-nya ~0,3 detik CPU per
# permintaan. Hasilnya disimpan per (tahun, versi data); versi = id terakhir + jumlah baris import_log (dua upload serentak bisa
# commit tidak urut id, jadi MAX saja bisa tidak berubah). import_log ditulis setiap upload/workspace
# Tagihan dan Pembayaran, jadi cache lama tidak terpakai lagi tanpa perlu dibatalkan manual (juga antar-worker).
_cache: dict[tuple[int, int, int], tuple[bytes, bytes]] = {}


def _encode(payload: dict) -> bytes:
    # Sama dengan JSONResponse FastAPI.
    return json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


@router.get("/api/data")
def data(request: Request, tahun: int = Depends(year), user: dict = Depends(allow("ppu_bu"))):
    """Tagihan dan pembayaran per BU per bulan; akun BU hanya BU-nya."""
    with connect() as conn:
        if user["jenis"] == "bu":   # satu BU: kecil dan cepat, tidak di-cache
            rows = monitoring_rows(conn, tahun, user["kode_bu"])
            return {"data": rows, "total_records": len(rows), "year": tahun}
        key = (tahun, *data_version(conn))
        cached = _cache.get(key)   # dibaca sekali: thread lain bisa mengosongkan cache di antaranya
        if cached is None:
            rows = monitoring_rows(conn, tahun)
            body = _encode({"data": rows, "total_records": len(rows), "year": tahun})
            if len(_cache) >= 8:   # versi lama tidak dipakai lagi
                _cache.clear()
            cached = _cache[key] = (body, gzip.compress(body, 6))
    body, zipped = cached
    if "gzip" in request.headers.get("accept-encoding", ""):
        return Response(zipped, media_type="application/json", headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"})
    return Response(body, media_type="application/json")
