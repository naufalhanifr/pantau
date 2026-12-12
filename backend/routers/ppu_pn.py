from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..auth import allow
from ..db import connect, this_year
from ..services import ppu_pn
from . import QText, Text, year

api = APIRouter(prefix="/api/ppu-pn")


def scope(user: dict) -> dict:
    """Akun SKPD: SKPD-nya; akun Satker: Satker-nya; pegawai: semua."""
    if user["jenis"] in ("skpd", "satker"):
        return ppu_pn.scope_params(user["skpd"], user["satker"] if user["jenis"] == "satker" else None)
    return ppu_pn.scope_params()


# Nama peserta lewat body POST, bukan query string: URL tercatat di log nginx.
class PesertaBody(BaseModel):
    tahun: int = Field(default_factory=this_year)
    bulan: str = ""
    skpd: Text = ""
    satker: Text = ""
    status: Text = ""
    q: Text = ""
    sort: str = ""
    dir: Literal["asc", "desc"] = "asc"
    page: int = Field(1, ge=1)
    size: int = Field(10, ge=1, le=100)


class RiwayatBody(BaseModel):
    tahun: int = Field(default_factory=this_year)
    id: int


@api.get("/satker")
def satker(bulan: str = "", tahun: int = Depends(year), user: dict = Depends(allow("ppu_pn"))):
    """Bulan yang tersedia dan ringkasan Satker pada bulan terpilih (default: bulan terakhir)."""
    with connect() as conn:
        months = ppu_pn.available_months(conn, tahun, scope(user))
        if bulan not in months:
            bulan = months[-1] if months else ""
        return {"months": months, "bulan": bulan, **ppu_pn.summary(conn, tahun, bulan, scope(user))}


@api.get("/detail")
def detail(bulan: str = Query(min_length=1), skpd: str = Query(min_length=1, max_length=100), satker: QText = "", tahun: int = Depends(year),
           user: dict = Depends(allow("ppu_pn"))):
    with connect() as conn:
        result = ppu_pn.detail(conn, tahun, bulan, skpd.strip(), satker.strip(), scope(user))
    if result is None:
        raise HTTPException(status_code=404, detail="Data SKPD atau Satker tidak ditemukan.")
    return result


@api.get("/sebaran")
def spread(bulan: str = Query(min_length=1), skpd: QText = "", satker: QText = "", tahun: int = Depends(year), user: dict = Depends(allow("ppu_pn"))):
    with connect() as conn:
        return ppu_pn.spread(conn, tahun, bulan, skpd.strip(), satker.strip(), scope(user))


@api.post("/peserta")
def peserta(body: PesertaBody, user: dict = Depends(allow("ppu_pn"))):
    if body.sort and body.sort not in ppu_pn.SORT_COLUMNS:
        raise HTTPException(status_code=422, detail=f"Kolom urutan tidak dikenal: {body.sort}")
    with connect() as conn:
        return ppu_pn.peserta_page(conn, body.tahun, body.bulan, body.skpd.strip(), body.satker.strip(), body.q.strip(), body.page,
                                   body.size, body.sort, body.dir == "desc", body.status.strip(), scope(user))


@api.post("/riwayat")
def riwayat(body: RiwayatBody, user: dict = Depends(allow("ppu_pn"))):
    with connect() as conn:
        result = ppu_pn.history(conn, body.tahun, body.id, scope(user))
    if result is None:
        raise HTTPException(status_code=404, detail="Data peserta tidak ditemukan.")
    return result
