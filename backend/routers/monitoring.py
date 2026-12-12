from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse

from ..auth import allow
from ..config import WEB_DIR
from ..db import connect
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


@router.get("/api/data")
def data(tahun: int = Depends(year), user: dict = Depends(allow("ppu_bu"))):
    """Tagihan dan pembayaran per BU per bulan; akun BU hanya BU-nya."""
    with connect() as conn:
        rows = monitoring_rows(conn, tahun, user["kode_bu"] if user["jenis"] == "bu" else None)
    return {"data": rows, "total_records": len(rows), "year": tahun}
