from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..auth import allow
from ..db import connect, this_year
from ..services import karyawan
from . import Text, check_month, year

api = APIRouter(prefix="/api/karyawan")


def bu_scope(user: dict) -> str | None:
    """Akun BU hanya melihat karyawan BU-nya; pegawai semua BU."""
    return user["kode_bu"] if user["jenis"] == "bu" else None


# Nama dan No. JKN lewat body POST, bukan query string: URL tercatat di log nginx.
class HistoryBody(BaseModel):
    tahun: int = Field(default_factory=this_year)
    noka: str
    bulan: str


class SearchBody(BaseModel):
    tahun: int = Field(default_factory=this_year)
    bulan: str
    q: Text = ""
    status: Text = ""
    bu: Text = ""
    bayar: Literal["", "lunas", "nyicil", "belum"] = ""
    sort: str = ""
    dir: Literal["asc", "desc"] = "asc"
    page: int = Field(1, ge=1)
    size: int = Field(10, ge=1, le=100)


@api.get("/meta")
def meta(bulan: str = "", tahun: int = Depends(year), user: dict = Depends(allow("ppu_bu"))):
    """Bulan tagih yang tersedia dan daftar badan usaha pada bulan terpilih (default: bulan terakhir)."""
    scope = bu_scope(user)
    with connect() as conn:
        months = karyawan.available_months(conn, tahun, scope)
        if bulan not in {m["bulan"] for m in months}:
            bulan = months[-1]["bulan"] if months else ""
        return {"months": months, "bulan": bulan, "businesses": karyawan.business_names(conn, tahun, bulan, scope),
                "summary": karyawan.pay_summary(conn, tahun, bulan, scope)}


@api.post("/riwayat")
def history(body: HistoryBody, user: dict = Depends(allow("ppu_bu"))):
    check_month(body.bulan)
    with connect() as conn:
        return {"rows": karyawan.payment_history(conn, body.tahun, body.noka.strip(), body.bulan, bu_scope(user))}


@api.post("/search")
def employees(body: SearchBody, user: dict = Depends(allow("ppu_bu"))):
    check_month(body.bulan)
    if body.sort and body.sort not in karyawan.SORT_COLUMNS:
        raise HTTPException(status_code=422, detail=f"Kolom urutan tidak dikenal: {body.sort}")
    with connect() as conn:
        return karyawan.employee_page(
            conn, body.tahun, body.bulan, body.q.strip(), body.status.strip(), body.bu.strip(), body.page, body.size, body.bayar,
            body.sort, body.dir == "desc", bu_scope(user),
        )
