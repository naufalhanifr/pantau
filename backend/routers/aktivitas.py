from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..auth import allow, current_user
from ..config import MONTHS
from ..db import audit, connect
from ..services import aktivitas, rencana
from ..services.normalize import normalize_kode
from ..services.surat import NOMOR_SQL
from . import QText, check_month, year

api = APIRouter(prefix="/api/aktivitas")
Jenis = Literal["lapangan", "kantor", "skk", "lapse"]


class AktivitasBody(BaseModel):
    kode_bu: str | int
    tanggal: date
    jam_mulai: str | None = None
    jam_selesai: str | None = None
    hasil: str | None = None
    catatan: str = Field("", max_length=5000)


class TambahBody(AktivitasBody):
    jenis: Jenis


def _values(conn, jenis: str, body: AktivitasBody) -> dict:
    """Isian form yang sudah dicek; BU harus ada di L2, L3, atau Tagihan PPU BU."""
    kode = normalize_kode(body.kode_bu)
    nama = aktivitas.bu_name(conn, kode)
    errors = ([] if nama else [f"BU {kode[:20]} tidak ada di daftar L2, L3, atau Tagihan PPU BU."]) + aktivitas.problems(
        jenis, body.hasil or None, body.jam_mulai or None, body.jam_selesai or None)
    if not 2000 <= body.tanggal.year <= 2100:
        errors.append("Tanggal harus di antara tahun 2000 dan 2100.")
    if errors:
        raise HTTPException(status_code=422, detail=errors)
    return {"kode_bu": kode, "nama_bu": nama, "tanggal": body.tanggal, "jam_mulai": body.jam_mulai or None,
            "jam_selesai": body.jam_selesai or None, "hasil": body.hasil or None, "catatan": body.catatan.strip()}


def _log_data(values: dict) -> dict:
    return {key: str(value) if value is not None else None for key, value in values.items()}


@api.get("")
def month_list(jenis: Jenis, bulan: str = "", tahun: int = Depends(year), q: QText = "", sort: str = "tanggal", dir: Literal["asc", "desc"] = "desc",
               page: int = Query(1, ge=1), size: int = Query(10, ge=1, le=100), kategori: Literal["", "L2", "L3", "Lainnya"] = "",
               hasil: Literal["", "ya", "tidak", "hadir", "tidak_hadir", "belum"] = "", _: dict = Depends(allow("aktivitas"))):
    """bulan kosong = semua bulan di tahun itu."""
    if bulan:
        check_month(bulan)
    if sort not in aktivitas.SORT:
        raise HTTPException(status_code=422, detail=f"Kolom urutan tidak dikenal: {sort}")
    with connect() as conn:
        return aktivitas.month_page(conn, jenis, tahun, MONTHS.index(bulan) + 1 if bulan else 0, q.strip(), sort, dir == "desc", page, size, kategori, hasil)


@api.get("/monitoring")
def monitoring(tahun: int = Depends(year), dari: str = "", sampai: str = "", _: dict = Depends(allow("aktivitas"))):
    """Monitoring Aktivitas. Rentang bulan bawaan: bulan pertama sampai terakhir yang punya aktivitas atau rencana di tahun itu (tanpa data: Januari-Desember)."""
    for name in (dari, sampai):
        if name:
            check_month(name)
    with connect() as conn:
        months = aktivitas.data_months(conn, tahun)
        dari = dari or (months[0] if months else MONTHS[0])
        sampai = sampai or (months[-1] if months else MONTHS[-1])
        if MONTHS.index(dari) > MONTHS.index(sampai):
            raise HTTPException(status_code=422, detail="Dari bulan harus sebelum atau sama dengan s.d. bulan.")
        return {"months": months, "dari": dari, "sampai": sampai, **aktivitas.monitoring(conn, tahun, MONTHS.index(dari) + 1, MONTHS.index(sampai) + 1)}


@api.get("/rincian")
def detail(jenis: Jenis, kode_bu: str, tahun: int = Depends(year), _: dict = Depends(allow("aktivitas"))):
    with connect() as conn:
        return {"rows": aktivitas.detail(conn, jenis, normalize_kode(kode_bu), tahun)}


Kategori = Literal["l2", "l3", "ppu_bu"]


@api.get("/bulan")
def form_months(kategori: Kategori, tahun: int = Depends(year), _: dict = Depends(allow("aktivitas"))):
    """Bulan Tagih untuk form Tambah/Ubah: bulan yang punya data kategori itu (L3 tidak punya bulan)."""
    with connect() as conn:
        return {"rows": aktivitas.form_months(conn, tahun, kategori)}


@api.get("/bu")
def bu_options(tahun: int = Depends(year), q: QText = "", kategori: Kategori | None = None, bulan: str = "", _: dict = Depends(allow("aktivitas"))):
    """Pilihan BU. Dengan kategori: hanya BU kategori itu (L2 dan PPU BU juga per bulan, wajib); tanpa kategori: semua sumber."""
    with connect() as conn:
        if kategori is None:
            return {"rows": aktivitas.bu_options(conn, tahun, q.strip())}
        if kategori != "l3":
            if not bulan:
                raise HTTPException(status_code=422, detail="Bulan wajib untuk kategori L2 dan PPU BU.")
            check_month(bulan)
        return {"rows": aktivitas.form_bu(conn, tahun, kategori, bulan if kategori != "l3" else "", q.strip())}


@api.get("/bu/asal")
def bu_origin(kode_bu: QText, tahun: int = Depends(year), _: dict = Depends(allow("aktivitas"))):
    """Isian awal Kategori dan Bulan Tagih saat Ubah: kategori pertama (L2, L3, PPU BU) yang punya BU itu di tahun itu."""
    with connect() as conn:
        return aktivitas.bu_origin(conn, tahun, normalize_kode(kode_bu))


@api.get("/log")
def audit_log(kode_bu: QText = "", user: dict = Depends(current_user)):
    if user["jenis"] != "superadmin":
        raise HTTPException(status_code=403, detail="Catatan perubahan hanya untuk superadmin.")
    with connect() as conn:
        return {"rows": conn.execute(
            "SELECT waktu, username, aksi, objek, objek_id, kode_bu, data FROM audit_log WHERE %(kode)s = '' OR kode_bu = %(kode)s "
            "ORDER BY id DESC LIMIT 500", {"kode": normalize_kode(kode_bu)}).fetchall()}


@api.post("")
def create(body: TambahBody, user: dict = Depends(allow("aktivitas", "tambah"))):
    with connect() as conn:
        values = _values(conn, body.jenis, body)
        row_id = conn.execute(
            "INSERT INTO aktivitas (jenis, kode_bu, nama_bu, tanggal, jam_mulai, jam_selesai, hasil, catatan) VALUES "
            "(%(jenis)s, %(kode_bu)s, %(nama_bu)s, %(tanggal)s, %(jam_mulai)s, %(jam_selesai)s, %(hasil)s, %(catatan)s) RETURNING id",
            {**values, "jenis": body.jenis},
        ).fetchone()["id"]
        audit(conn, user, "tambah", "aktivitas", row_id, values["kode_bu"], _log_data({**values, "jenis": body.jenis}))
        return {"row": aktivitas.one(conn, row_id)}


class BulkBody(BaseModel):
    """Hanya isian yang dikirim yang diubah (hasil/jam_* boleh null = dikosongkan)."""
    ids: list[int] = Field(min_length=1, max_length=500)
    hasil: str | None = None
    tanggal: date | None = None
    jam_mulai: str | None = None
    jam_selesai: str | None = None


# Sebelum /{row_id}: route pertama yang cocok yang dipakai.
@api.put("/bulk")
def update_bulk(body: BulkBody, user: dict = Depends(allow("aktivitas", "ubah"))):
    """Ubah banyak aktivitas sejenis sekaligus: validasi per aktivitas sama dengan Ubah satu aktivitas; satu salah = tidak ada yang tersimpan."""
    sent = {field: getattr(body, field) or None for field in ("hasil", "tanggal", "jam_mulai", "jam_selesai") if field in body.model_fields_set}
    if "tanggal" in sent and sent["tanggal"] is None or not sent:
        raise HTTPException(status_code=422, detail=["Tanggal tidak boleh dikosongkan."] if sent else ["Tidak ada isian yang diubah."])
    ids = list(dict.fromkeys(body.ids))
    with connect() as conn:
        found = {r["id"]: r for r in conn.execute("SELECT id, jenis, kode_bu, tanggal, jam_mulai, jam_selesai, hasil FROM aktivitas WHERE id = ANY(%s) ORDER BY id FOR UPDATE", (ids,))}
        errors = [f"Aktivitas {i} tidak ditemukan." for i in ids if i not in found]
        if len({r["jenis"] for r in found.values()}) > 1:
            errors.append("Semua aktivitas harus sejenis (Lapangan, Kantor, SKK, atau Lapse).")
        elif not errors:
            if "tanggal" in sent and not 2000 <= sent["tanggal"].year <= 2100:
                errors.append("Tanggal harus di antara tahun 2000 dan 2100.")
            errors += aktivitas.surat_errors(conn, found, {i: {**found[i], **sent} for i in ids})
            for i in ids:
                merged = {**found[i], **sent}
                errors += [f"Aktivitas {i}: {e}" for e in aktivitas.problems(merged["jenis"], merged["hasil"], merged["jam_mulai"], merged["jam_selesai"])]
        if errors:
            raise HTTPException(status_code=422, detail=errors)
        conn.execute(f"UPDATE aktivitas SET {', '.join(f'{field} = %({field})s' for field in sent)} WHERE id = ANY(%(ids)s)", {**sent, "ids": ids})   # kolom dari daftar tetap di atas
        rencana.log(conn, user, "ubah", [(i, found[i]["kode_bu"], {"jenis": found[i]["jenis"], **sent}) for i in ids], "aktivitas")
    return {"diubah": len(ids), "ids": ids}


@api.put("/{row_id}")
def update(row_id: int, body: AktivitasBody, user: dict = Depends(allow("aktivitas", "ubah"))):
    with connect() as conn:
        current = conn.execute("SELECT jenis, kode_bu, tanggal, jam_mulai, jam_selesai FROM aktivitas WHERE id = %s", (row_id,)).fetchone()
        if not current:
            raise HTTPException(status_code=404, detail="Aktivitas tidak ditemukan.")
        values = _values(conn, current["jenis"], body)
        if blocked := aktivitas.surat_errors(conn, {row_id: current}, {row_id: values}):
            raise HTTPException(status_code=422, detail=blocked)
        conn.execute(
            "UPDATE aktivitas SET kode_bu = %(kode_bu)s, nama_bu = %(nama_bu)s, tanggal = %(tanggal)s, jam_mulai = %(jam_mulai)s, "
            "jam_selesai = %(jam_selesai)s, hasil = %(hasil)s, catatan = %(catatan)s WHERE id = %(id)s",
            {**values, "id": row_id},
        )
        audit(conn, user, "ubah", "aktivitas", row_id, values["kode_bu"], _log_data({**values, "jenis": current["jenis"]}))
        return {"row": aktivitas.one(conn, row_id)}


@api.delete("/{row_id}")
def delete(row_id: int, user: dict = Depends(allow("aktivitas", "hapus"))):
    with connect() as conn:
        active = conn.execute(f"SELECT {NOMOR_SQL} AS nomor FROM surat s WHERE s.aktivitas_id = %s AND s.dibatalkan_at IS NULL", (row_id,)).fetchone()
        if active:
            raise HTTPException(status_code=422, detail=f"Batalkan dulu surat {active['nomor']} milik aktivitas ini.")
        row = conn.execute("DELETE FROM aktivitas WHERE id = %s RETURNING *", (row_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Aktivitas tidak ditemukan.")
        audit(conn, user, "hapus", "aktivitas", row_id, row["kode_bu"], _log_data(row))
    return {"ok": True}
