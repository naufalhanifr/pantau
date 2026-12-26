from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..auth import allow, rights
from ..config import MONTHS
from ..db import audit, connect
from ..services import aktivitas, rencana
from ..services.normalize import normalize_kode
from . import QText, check_month, year

api = APIRouter(prefix="/api/rencana")
Jenis = Literal["lapangan", "kantor", "skk", "lapse"]
Kategori = Literal["l2", "l3", "ppu_bu"]
Mode = Literal["draft", "simpan"]


class Item(BaseModel):
    kode_bu: str | int
    bulan_tagih: list[str] = Field([], max_length=12)


class TambahBody(BaseModel):
    tahun: int = Field(ge=2000, le=2100)
    bulan: str
    kategori: Kategori
    items: list[Item] = Field(min_length=1, max_length=5000)


class Fields(BaseModel):
    jenis: Jenis | None = None
    tanggal: date | None = None
    jam_mulai: str | None = None
    jam_selesai: str | None = None


class PeriksaBody(Fields):
    ids: list[int] = Field(min_length=1, max_length=2000)
    jenis: Jenis
    mode: Mode


class UbahBody(Fields):
    bulan: str
    kategori: Kategori
    bulan_tagih: list[str] = Field([], max_length=12)
    kode_bu: str | int
    mode: Mode | None = None   # kosong: Simpan membuat aktivitas bila Tanggal terisi, selain itu draft
    aktivitas_id: int | None = None   # rencana sudah punya aktivitas: isian Jenis/Tanggal/Jam mengubah aktivitas ini (bawaan: yang terakhir)


def need(user: dict, aksi: str) -> None:
    if f"aktivitas:{aksi}" not in rights(user):
        raise HTTPException(status_code=403, detail="Anda tidak punya akses ke menu ini.")


def months_of(bulan_tagih: list[str]) -> list[str]:
    """Bulan tagih valid, tanpa duplikat, urut kalender."""
    for bulan in bulan_tagih:
        check_month(bulan)
    return sorted(set(bulan_tagih), key=MONTHS.index)


def problems(body: Fields, final: bool) -> list[str]:
    """Isian Jenis/Tanggal/Jam: draft boleh sebagian; Simpan (membuat aktivitas) sama dengan form aktivitas."""
    if body.jenis is None:
        return ["Pilih Jenis lebih dulu."] if final or body.tanggal or body.jam_mulai or body.jam_selesai else []
    jam_mulai, jam_selesai = body.jam_mulai or None, body.jam_selesai or None
    errors = []
    if body.tanggal and not 2000 <= body.tanggal.year <= 2100:
        errors.append("Tanggal harus di antara tahun 2000 dan 2100.")
    if final:
        errors += ([] if body.tanggal else ["Tanggal wajib."]) + aktivitas.problems(body.jenis, None, jam_mulai, jam_selesai)
    elif body.jenis != "kantor" and (jam_mulai or jam_selesai):
        errors.append("Jam hanya untuk Pemeriksaan Kantor.")
    elif any(jam and not aktivitas.JAM.fullmatch(jam) for jam in (jam_mulai, jam_selesai)):
        errors.append("Jam per 30 menit (mis. 09:00, 09:30).")
    elif jam_mulai and jam_selesai and jam_selesai <= jam_mulai:
        errors.append("Jam selesai harus setelah Jam mulai.")
    return errors


def edit_problems(target: dict | None, body: UbahBody) -> list[str]:
    """Mengubah aktivitas yang sudah dibuat dari rencana: Jenis terkunci (terkait Surat), Tanggal wajib, jam seperti aktivitas biasa."""
    if not target:
        return ["Aktivitas tidak ditemukan pada rencana ini."]
    errors = ["Jenis tidak bisa diubah; hapus aktivitas lalu Periksa ulang."] if body.jenis and body.jenis != target["jenis"] else []
    if not body.tanggal:
        errors.append("Tanggal wajib.")
    elif not 2000 <= body.tanggal.year <= 2100:
        errors.append("Tanggal harus di antara tahun 2000 dan 2100.")
    return errors + aktivitas.problems(target["jenis"], None, body.jam_mulai or None, body.jam_selesai or None)


def draft_values(body: Fields) -> dict:
    return {"jenis": body.jenis, "tanggal": body.tanggal, "jam_mulai": body.jam_mulai or None, "jam_selesai": body.jam_selesai or None}


def in_source(conn, tahun: int, bulan: str, kategori: str, wanted: dict[str, list[str]]) -> tuple[dict[str, str], list[str]]:
    """Cek BU (dan bulan tagihnya) ada di sumber kategori itu. Hasil: kode -> nama, dan pesan salah per BU."""
    found, errors, names = rencana.source_names(conn, tahun, bulan, kategori, list(wanted)), [], {}
    label = rencana.LABEL[kategori]
    for kode, months in wanted.items():
        missing = [m for m in months if kategori != "l3" and kode in found and m not in found[kode][1]]
        if kode not in found:
            errors.append(f"BU {kode[:20]} tidak ada di {label} {tahun}.")
        elif kategori != "l3" and not months:
            errors.append(f"BU {kode[:20]}: Bulan Tagih wajib untuk {label}.")
        elif missing:
            errors.append(f"BU {kode[:20]} tidak punya data {label} bulan {', '.join(missing)}.")
        else:
            names[kode] = found[kode][0]
    return names, errors


def _no_duplicate(conn, ids: list[int], body: Fields) -> None:
    found = rencana.duplicates(conn, ids, body.jenis, body.tanggal, body.jam_mulai or None, body.jam_selesai or None)
    if found:
        raise HTTPException(status_code=409, detail=[
            f"BU {r['kode_bu']} ({r['nama_bu']}) sudah punya aktivitas {body.jenis} pada tanggal dan jam yang sama dari rencana ini." for r in found])


@api.get("")
def listing(bulan: str, tahun: int = Depends(year), q: QText = "", kategori: Literal["", "l2", "l3", "ppu_bu"] = "",
            status: Literal["", "belum", "draft", "dijadwalkan"] = "", _: dict = Depends(allow("aktivitas"))):
    check_month(bulan)
    with connect() as conn:
        return {"rows": rencana.listing(conn, tahun, bulan, q.strip(), kategori, status)}


@api.get("/kandidat")
def candidates(bulan: str, kategori: Kategori, tahun: int = Depends(year), dari: str = MONTHS[0], sampai: str = MONTHS[-1],
               _: dict = Depends(allow("aktivitas"))):
    """BU untuk modal Tambah: semua BU unik kategori itu di rentang Bulan Tagih (L3 mengabaikan rentang), sudah=true bila sudah di rencana Bulan Rencana."""
    for name in (bulan, dari, sampai):
        check_month(name)
    if MONTHS.index(dari) > MONTHS.index(sampai):
        raise HTTPException(status_code=422, detail="Dari bulan harus sebelum atau sama dengan s.d. bulan.")
    with connect() as conn:
        return {"rows": rencana.candidates(conn, tahun, bulan, kategori, dari, sampai)}


@api.get("/{row_id}")
def view(row_id: int, _: dict = Depends(allow("aktivitas"))):
    with connect() as conn:
        found = rencana.rows(conn, "x.id = %(id)s", {"id": row_id})
        if not found:
            raise HTTPException(status_code=404, detail="Rencana tidak ditemukan.")
        return rencana.detail(conn, found[0])


@api.post("")
def create(body: TambahBody, user: dict = Depends(allow("aktivitas", "tambah"))):
    check_month(body.bulan)
    wanted: dict[str, list[str]] = {}
    for item in body.items:
        kode = normalize_kode(item.kode_bu)
        wanted[kode] = months_of(wanted.get(kode, []) + item.bulan_tagih)
    with connect() as conn:
        names, errors = in_source(conn, body.tahun, body.bulan, body.kategori, wanted)
        if errors:
            raise HTTPException(status_code=422, detail=errors)
        added = rencana.add(conn, user, body.tahun, body.bulan, body.kategori,
                            [(kode, names[kode], [] if body.kategori == "l3" else months) for kode, months in wanted.items()])
    return {"ditambah": len(added), "dilewati": len(wanted) - len(added)}


@api.post("/periksa")
def examine(body: PeriksaBody, user: dict = Depends(allow("aktivitas", "tambah", "ubah"))):
    """Draft: simpan Jenis/Tanggal/Jam di rencana (hak Ubah). Simpan: buat satu aktivitas per rencana (hak Tambah). Semua atau tidak sama sekali."""
    need(user, "tambah" if body.mode == "simpan" else "ubah")
    ids = list(dict.fromkeys(body.ids))
    errors = problems(body, body.mode == "simpan")
    with connect() as conn:
        locked = rencana.lock(conn, ids)
        errors += [f"Rencana {i} tidak ditemukan." for i in ids if i not in locked]
        if body.mode == "simpan":
            errors += [f"BU {r['kode_bu']} ({r['nama_bu']}) sudah tidak ada di daftar L2, L3, atau Tagihan PPU BU." for r in rencana.unnamed(conn, list(locked))]
        if errors:
            raise HTTPException(status_code=422, detail=errors)
        if body.mode == "simpan":
            _no_duplicate(conn, ids, body)
        made = 0
        if body.mode == "simpan":
            made = len(rencana.schedule(conn, user, ids, body.jenis, body.tanggal, body.jam_mulai or None, body.jam_selesai or None))
        else:
            conn.execute("UPDATE rencana SET jenis = %(jenis)s, tanggal = %(tanggal)s, jam_mulai = %(jam_mulai)s, jam_selesai = %(jam_selesai)s WHERE id = ANY(%(ids)s)",
                         {**draft_values(body), "ids": ids})
            rencana.log(conn, user, "ubah", [(i, locked[i]["kode_bu"], draft_values(body)) for i in ids])
        return {"aktivitas_dibuat": made, "rows": rencana.rows(conn, "x.id = ANY(%(ids)s)", {"ids": ids})}


@api.put("/{row_id}")
def update(row_id: int, body: UbahBody, user: dict = Depends(allow("aktivitas", "ubah"))):
    check_month(body.bulan)
    kode = normalize_kode(body.kode_bu)
    months = [] if body.kategori == "l3" else months_of(body.bulan_tagih)
    with connect() as conn:
        current = rencana.lock(conn, [row_id]).get(row_id)
        if not current:
            raise HTTPException(status_code=404, detail="Rencana tidak ditemukan.")
        # Rencana yang sudah punya aktivitas: isian Jenis/Tanggal/Jam mengubah aktivitas itu (aktivitas_id, bawaan yang terakhir), tidak membuat yang baru;
        # tindak lanjut dibuat lewat Periksa. aktivitas_id yang bukan milik rencana ini ditolak.
        target = rencana.activity(conn, row_id, body.aktivitas_id)
        edit = bool(body.aktivitas_id) or (target is not None and any((body.jenis, body.tanggal, body.jam_mulai, body.jam_selesai)))
        mode = "ubah" if edit else body.mode or ("simpan" if body.tanggal else "draft")
        if mode == "simpan":
            need(user, "tambah")
        errors = edit_problems(target, body) if edit else problems(body, mode == "simpan")
        if kode != current["kode_bu"] and conn.execute("SELECT 1 FROM aktivitas WHERE rencana_id = %s LIMIT 1", (row_id,)).fetchone():
            raise HTTPException(status_code=422, detail=["BU tidak bisa diganti karena rencana ini sudah punya aktivitas."])
        if (kode, body.kategori, months) == (current["kode_bu"], current["kategori"], current["bulan_tagih"]):
            names = {kode: current["nama_bu"]}   # BU tidak diganti: tetap bisa diubah walau datanya sudah tidak ada di daftar
        else:
            names, bad = in_source(conn, current["tahun"], body.bulan, body.kategori, {kode: months})
            errors += bad
        if conn.execute("SELECT 1 FROM rencana WHERE tahun = %s AND bulan = %s AND kode_bu = %s AND id <> %s", (current["tahun"], body.bulan, kode, row_id)).fetchone():
            errors.append(f"BU {kode[:20]} sudah ada di rencana bulan {body.bulan}.")
        if mode == "simpan" and not errors and rencana.unnamed(conn, [row_id]) and kode == current["kode_bu"]:
            errors.append(f"BU {kode[:20]} sudah tidak ada di daftar L2, L3, atau Tagihan PPU BU.")
        if errors:
            raise HTTPException(status_code=422, detail=errors)
        if mode == "simpan":
            _no_duplicate(conn, [row_id], body)
        if edit:   # aktivitas bersurat aktif: tanggal/jam tidak boleh bergeser (sama dengan Ubah di menu Aktivitas)
            now = conn.execute("SELECT id, kode_bu, tanggal, jam_mulai, jam_selesai FROM aktivitas WHERE id = %s", (target["id"],)).fetchone()
            blocked = aktivitas.surat_errors(conn, {now["id"]: now}, {now["id"]: {**now, "tanggal": body.tanggal, "jam_mulai": body.jam_mulai or None, "jam_selesai": body.jam_selesai or None}})
            if blocked:
                raise HTTPException(status_code=422, detail=blocked)
        draft = draft_values(Fields()) if edit else draft_values(body)   # isian draft hanya untuk rencana tanpa aktivitas
        conn.execute("UPDATE rencana SET bulan = %(bulan)s, kategori = %(kategori)s, bulan_tagih = %(months)s::text[], kode_bu = %(kode)s, nama_bu = %(nama)s, "
                     "jenis = %(jenis)s, tanggal = %(tanggal)s, jam_mulai = %(jam_mulai)s, jam_selesai = %(jam_selesai)s WHERE id = %(id)s",
                     {**draft, "bulan": body.bulan, "kategori": body.kategori, "months": months, "kode": kode, "nama": names[kode], "id": row_id})
        audit(conn, user, "ubah", "rencana", row_id, kode, {"bulan": body.bulan, "kategori": body.kategori, "bulan_tagih": months, **{
            k: str(v) if v is not None else None for k, v in draft.items()}})
        made = len(rencana.schedule(conn, user, [row_id], body.jenis, body.tanggal, body.jam_mulai or None, body.jam_selesai or None)) if mode == "simpan" else 0
        if edit:
            rencana.update_activity(conn, user, target, body.tanggal, body.jam_mulai or None, body.jam_selesai or None)
        return {"aktivitas_dibuat": made, "aktivitas_diubah": 1 if edit else 0, "row": rencana.rows(conn, "x.id = %(id)s", {"id": row_id})[0]}


@api.delete("/{row_id}")
def delete(row_id: int, user: dict = Depends(allow("aktivitas", "hapus"))):
    with connect() as conn:
        row = conn.execute("DELETE FROM rencana WHERE id = %s RETURNING kode_bu, bulan, kategori", (row_id,)).fetchone()   # aktivitas tetap: rencana_id jadi NULL
        if not row:
            raise HTTPException(status_code=404, detail="Rencana tidak ditemukan.")
        audit(conn, user, "hapus", "rencana", row_id, row["kode_bu"], {"bulan": row["bulan"], "kategori": row["kategori"]})
    return {"ok": True}
