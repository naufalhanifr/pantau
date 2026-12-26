from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..auth import allow, current_user, rights
from ..config import MONTHS
from ..db import actor, audit, connect, log_change
from ..services import aktivitas, bu
from ..services.backup import backup_db
from ..services.normalize import normalize_kode, normalize_name
from . import QText, check_month, year

api = APIRouter(prefix="/api/bu")

Amount = Field(ge=0, le=10 ** 15)


def any_list(user: dict = Depends(current_user)) -> dict:
    """Monitoring BU dan riwayat aktivitas BU: hak Lihat BU L2 atau BU L3."""
    if not {"bu_l2:lihat", "bu_l3:lihat"} & rights(user):
        raise HTTPException(status_code=403, detail="Anda tidak punya akses ke menu ini.")
    return user


def period(conn, tahun: int, dari: str, sampai: str) -> tuple[list[str], dict]:
    """Bulan yang ada di data L2 tahun itu dan rentang terpilih; default bulan pertama s.d. terakhir di data."""
    months = bu.l2_months(conn, tahun)
    dari = dari or (months[0] if months else MONTHS[0])
    sampai = sampai or (months[-1] if months else MONTHS[-1])
    for bulan in (dari, sampai):
        if bulan not in MONTHS:
            raise HTTPException(status_code=422, detail=f"Bulan tidak dikenal: {bulan}")
    if MONTHS.index(dari) > MONTHS.index(sampai):
        raise HTTPException(status_code=422, detail="Dari bulan harus sebelum atau sama dengan s.d. bulan.")
    return months, bu.period(tahun, dari, sampai)


def check_jenis(jenis: str) -> None:
    if jenis and jenis not in aktivitas.JENIS:
        raise HTTPException(status_code=422, detail=f"Jenis aktivitas tidak dikenal: {jenis}")


DETAIL_RIGHTS = {"l2": {"bu_l2:lihat", "aktivitas:lihat"}, "l3": {"bu_l3:lihat", "aktivitas:lihat"}, "ppu_bu": {"aktivitas:lihat"}}


@api.get("/detail")
def detail(kode_bu: str = Query(min_length=1, max_length=40), kategori: Literal["l2", "l3", "ppu_bu"] = "l2", tahun: int = Depends(year),
           bulan_tagih: QText = "", dari: str = "", sampai: str = "", user: dict = Depends(current_user)):
    """Modal Detail BU: rincian BU, Rincian Tunggakan, dan Riwayat Pemeriksaan (semua aktivitas BU itu). Bulan: `bulan_tagih` (dipisah koma) bila ada,
    selain itu rentang dari-sampai, selain itu semua bulan di tahun itu. Tanpa penyaring Lapse: BU yang sudah di-Lapse tetap bisa dibuka."""
    if not DETAIL_RIGHTS[kategori] & rights(user):
        raise HTTPException(status_code=403, detail="Anda tidak punya akses ke menu ini.")
    kode = normalize_kode(kode_bu)
    if bulan_tagih.strip():
        picked = [name.strip() for name in bulan_tagih.split(",") if name.strip()]
        for name in picked:
            check_month(name)
        months = [m for m in MONTHS if m in picked]
    else:
        for name in (dari, sampai):
            if name:
                check_month(name)
        first, last = MONTHS.index(dari) if dari else 0, MONTHS.index(sampai) if sampai else len(MONTHS) - 1
        if first > last:
            raise HTTPException(status_code=422, detail="Dari bulan harus sebelum atau sama dengan s.d. bulan.")
        months = list(MONTHS[first:last + 1])
    with connect() as conn:
        rows = bu.tunggakan(conn, kategori, tahun, kode, months)
        history = aktivitas.history(conn, kode)
        nama = aktivitas.bu_name(conn, kode) or (history[0]["nama_bu"] if history else None)
        if not nama:
            raise HTTPException(status_code=404, detail="BU tidak ditemukan.")
        badge = conn.execute(f"SELECT {bu.kategori_sql('%(kode)s::text')}", {"tahun": tahun, "kode": kode}).fetchone()["kategori"]
    return {"bu": {"kode_bu": kode, "nama_bu": nama, "kategori": kategori, "kategori_bu": badge,
                   "bulan_tagih": [r["bulan"] for r in rows] if kategori != "l3" else []}, "tunggakan": rows, "aktivitas": history}


@api.get("/l2")
def list_l2(tahun: int = Depends(year), dari: str = "", sampai: str = "", q: QText = "", jenis: str = "", status: str = "",
            _: dict = Depends(allow("bu_l2"))):
    check_jenis(jenis)
    if status and status not in bu.STATUS_L2:
        raise HTTPException(status_code=422, detail=f"Status tidak dikenal: {status}")
    with connect() as conn:
        months, params = period(conn, tahun, dari, sampai)
        return {"months": months, "dari": MONTHS[params["dari_i"] - 1], "sampai": MONTHS[params["sampai_i"] - 1],
                "rows": bu.l2_rows(conn, params, q.strip(), jenis, status)}


@api.get("/l3")
def list_l3(tahun: int = Depends(year), dari: str = "", sampai: str = "", q: QText = "", jenis: str = "", _: dict = Depends(allow("bu_l3"))):
    check_jenis(jenis)
    with connect() as conn:
        months, params = period(conn, tahun, dari, sampai)
        return {"months": months, "dari": MONTHS[params["dari_i"] - 1], "sampai": MONTHS[params["sampai_i"] - 1],
                "rows": bu.l3_rows(conn, params, q.strip(), jenis)}


class L2Body(BaseModel):
    nama_bu: str = Field(min_length=1)
    jml_bulan_menunggak: int = Field(ge=0, le=999)
    total_piutang: int = Amount
    jumlah_bayar: int = Amount
    tanggal_bayar: date | None = None


class L3Body(BaseModel):
    nama_bu: str = Field(min_length=1)
    jml_bulan_menunggak: int = Field(ge=0, le=999)
    nilai_piutang: int = Amount
    piutang_terbayar: int = Amount
    status_kepatuhan: str | None = None
    tanggal_terakhir_bayar: date | None = None
    kondisi_bu: str | None = None


def _edit(table: str, row_id: int, values: dict, user: dict) -> dict:
    if not values["nama_bu"]:
        raise HTTPException(status_code=422, detail="Nama BU wajib diisi.")
    with connect() as conn:
        assignments = ", ".join(f"{key} = %({key})s" for key in values)   # kunci dari model, bukan input bebas
        row = conn.execute(f"UPDATE {table} SET {assignments} WHERE id = %(id)s RETURNING *", {**values, "id": row_id}).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Data BU tidak ditemukan.")
        audit(conn, user, "ubah", table, row_id, row["kode_bu"], {key: str(value) for key, value in row.items()})
    return {"row": row}


def _delete(table: str, row_id: int, user: dict) -> dict:
    """BU keluar dari daftar; aktivitasnya tetap (tabel terpisah)."""
    with connect() as conn:
        row = conn.execute(f"DELETE FROM {table} WHERE id = %s RETURNING *", (row_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Data BU tidak ditemukan.")
        audit(conn, user, "hapus", table, row_id, row["kode_bu"], {key: str(value) for key, value in row.items()})
    return {"ok": True}


@api.put("/l2/{row_id}")
def update_l2(row_id: int, body: L2Body, user: dict = Depends(allow("bu_l2", "ubah"))):
    if body.jumlah_bayar > body.total_piutang:
        raise HTTPException(status_code=422, detail="Jumlah Bayar tidak boleh melebihi Total Piutang.")
    if body.tanggal_bayar and not 2000 <= body.tanggal_bayar.year <= 2100:
        raise HTTPException(status_code=422, detail="Tanggal Bayar harus di antara tahun 2000 dan 2100.")
    sisa = body.total_piutang - body.jumlah_bayar
    return _edit("bu_l2", row_id, {**body.model_dump(), "nama_bu": normalize_name(body.nama_bu), "sisa_piutang": sisa, "status": bu.status_l2(sisa)}, user)


# Sebelum /l2/{row_id}: route pertama yang cocok yang dipakai.
@api.delete("/l2/bulan")
def delete_l2_month(bulan: str, tahun: int = Query(ge=2000, le=2100), user: dict = Depends(allow("bu_l2", "hapus"))):
    """Hapus Data Bulan L2: semua BU L2 satu bulan; aktivitas tetap. Backup dulu seperti upload ganti."""
    check_month(bulan)
    with connect() as conn:
        if not conn.execute("SELECT 1 FROM bu_l2 WHERE tahun = %s AND bulan = %s LIMIT 1", (tahun, bulan)).fetchone():
            raise HTTPException(status_code=404, detail=f"Tidak ada data BU L2 bulan {bulan} {tahun}.")
    backup_db("sebelum-ganti")
    with connect() as conn:
        rows = conn.execute("DELETE FROM bu_l2 WHERE tahun = %s AND bulan = %s RETURNING kode_bu, nama_bu", (tahun, bulan)).fetchall()
        keluar = [{"kode_bu": r["kode_bu"], "nama_bu": r["nama_bu"], "bulan": bulan, "tahun": tahun} for r in sorted(rows, key=lambda r: r["kode_bu"])]
        actor(conn, user)
        log_change(conn, "hapus", "Hapus Data Bulan", "bu_l2", tahun, bulan, 0, len(rows), {"masuk": [], "keluar": keluar})
        audit(conn, user, "hapus", "bu_l2", None, None, {"tahun": tahun, "bulan": bulan, "baris": len(rows)})
    return {"deleted": len(rows)}


@api.delete("/l2/{row_id}")
def delete_l2(row_id: int, user: dict = Depends(allow("bu_l2", "hapus"))):
    return _delete("bu_l2", row_id, user)


@api.put("/l3/{row_id}")
def update_l3(row_id: int, body: L3Body, user: dict = Depends(allow("bu_l3", "ubah"))):
    if body.status_kepatuhan is not None and body.status_kepatuhan not in bu.STATUS_L3:
        raise HTTPException(status_code=422, detail="Status Kepatuhan harus Dalam Pemantauan atau Lunas.")
    if body.kondisi_bu is not None and body.kondisi_bu not in bu.KONDISI_L3:
        raise HTTPException(status_code=422, detail="Kondisi Badan Usaha harus Ditemukan atau Tidak Ditemukan.")
    if body.tanggal_terakhir_bayar and not 2000 <= body.tanggal_terakhir_bayar.year <= 2100:
        raise HTTPException(status_code=422, detail="Tanggal Terakhir Bayar harus di antara tahun 2000 dan 2100.")
    if body.piutang_terbayar > body.nilai_piutang:
        raise HTTPException(status_code=422, detail="Piutang Terbayar tidak boleh melebihi Nilai Piutang.")
    values = {**body.model_dump(), "nama_bu": normalize_name(body.nama_bu),
              "sisa_piutang": body.nilai_piutang - body.piutang_terbayar}
    return _edit("bu_l3", row_id, values, user)


# Sebelum /l3/{row_id}: route pertama yang cocok yang dipakai.
@api.delete("/l3/tahun")
def delete_l3_year(tahun: int = Query(ge=2000, le=2100), user: dict = Depends(allow("bu_l3", "hapus"))):
    """Hapus Daftar L3: semua BU L3 tahun itu; aktivitas tetap. Backup dulu seperti upload ganti."""
    with connect() as conn:
        if not conn.execute("SELECT 1 FROM bu_l3 WHERE tahun = %s LIMIT 1", (tahun,)).fetchone():
            raise HTTPException(status_code=404, detail=f"Tidak ada data BU L3 tahun {tahun}.")
    backup_db("sebelum-ganti")
    with connect() as conn:
        rows = conn.execute("DELETE FROM bu_l3 WHERE tahun = %s RETURNING kode_bu, nama_bu", (tahun,)).fetchall()
        last = conn.execute("SELECT bulan FROM import_log WHERE jenis = 'bu_l3' AND tahun = %s ORDER BY id DESC LIMIT 1", (tahun,)).fetchone()
        keluar = [{"kode_bu": r["kode_bu"], "nama_bu": r["nama_bu"]} for r in sorted(rows, key=lambda r: r["kode_bu"])]
        actor(conn, user)
        log_change(conn, "hapus", "Hapus Daftar L3", "bu_l3", tahun, last["bulan"] if last else "", 0, len(rows), {"masuk": [], "keluar": keluar})
        audit(conn, user, "hapus", "bu_l3", None, None, {"tahun": tahun, "baris": len(rows)})
    return {"deleted": len(rows)}


@api.delete("/l3/{row_id}")
def delete_l3(row_id: int, user: dict = Depends(allow("bu_l3", "hapus"))):
    return _delete("bu_l3", row_id, user)


@api.get("/aktivitas")
def bu_activities(kode_bu: str, tahun: int = Depends(year), dari: str = "", sampai: str = "", jenis: str = "", _: dict = Depends(any_list)):
    check_jenis(jenis)
    with connect() as conn:
        _, params = period(conn, tahun, dari, sampai)
        return {"rows": aktivitas.of_bu(conn, kode_bu.strip(), params["mulai"], params["akhir"], jenis, tahun)}


@api.get("/monitoring")
def monitoring(tahun: int = Depends(year), dari: str = "", sampai: str = "", user: dict = Depends(any_list)):
    with connect() as conn:
        months, params = period(conn, tahun, dari, sampai)
        result = bu.monitoring(conn, params, "bu_l2:lihat" in rights(user), "bu_l3:lihat" in rights(user))
    return {"months": months, "dari": MONTHS[params["dari_i"] - 1], "sampai": MONTHS[params["sampai_i"] - 1], **result}
