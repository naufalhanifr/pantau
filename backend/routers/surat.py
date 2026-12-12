from datetime import date, datetime
from typing import Literal
from urllib.parse import quote

import psycopg
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..auth import allow, allow_admin
from ..db import WIB, connect
from ..services import surat
from ..services.surat import NOMOR_SQL, SuratError
from . import read_upload

api = APIRouter(prefix="/api/surat")
admin = APIRouter(prefix="/api/admin/surat")
Jenis = Literal["riktor", "riklap"]

# Data surat untuk diisi ke template: aktivitas terbaru (unduh ulang memakai data aktivitas terkini), salinan bila aktivitas hilang.
ROWS_SQL = (
    f"SELECT s.id, s.jenis, s.nomor_urut, {NOMOR_SQL} AS nomor, s.tanggal_surat, s.batas_kirim, s.dibuat_oleh, s.dibuat_at, "
    "s.dibatalkan_oleh, s.dibatalkan_at, CASE WHEN s.dibatalkan_at IS NULL THEN 'aktif' ELSE 'dibatalkan' END AS status, "
    "COALESCE(a.kode_bu, s.kode_bu) AS kode_bu, COALESCE(a.nama_bu, s.nama_bu) AS nama_bu, "
    "COALESCE(a.tanggal, s.tanggal_pemeriksaan) AS tanggal, a.jam_mulai, a.jam_selesai "
    "FROM surat s LEFT JOIN aktivitas a ON a.id = s.aktivitas_id"
)


class Item(BaseModel):
    aktivitas_id: int
    nomor_urut: int


class BuatBody(BaseModel):
    jenis: Jenis
    tanggal_surat: date
    batas_kirim: date
    cek: bool = False
    items: list[Item] = Field(min_length=1, max_length=200)


class UnduhBody(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=200)


def _file(content: bytes, name: str, media: str) -> Response:
    ascii_name = name.encode("ascii", "replace").decode().replace("?", "_")
    return Response(content, media_type=media,
                    headers={"Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"})


def _template(conn, jenis: str) -> bytes:
    row = conn.execute("SELECT isi FROM surat_template WHERE jenis = %s", (jenis,)).fetchone()
    if not row:
        raise HTTPException(status_code=422, detail=f"Template {surat.NAMA[jenis]} belum ada.")
    return row["isi"]


def _pdfs(conn, rows: list[dict]) -> list[tuple[str, bytes]]:
    """PDF tiap surat dari template jenisnya; LibreOffice tidak ada = 503."""
    templates = {jenis: _template(conn, jenis) for jenis in {row["jenis"] for row in rows}}
    try:   # template tersimpan diperiksa lagi di fill (tautan luar, field, DTD) sebelum sampai ke LibreOffice
        documents = [surat.fill(templates[row["jenis"]], surat.values(row)) for row in rows]
    except SuratError as error:
        raise HTTPException(status_code=422, detail=f"Template {surat.NAMA[rows[0]['jenis']]} ditolak: {error}")
    try:
        pdfs = surat.to_pdf(documents)
    except SuratError as error:
        raise HTTPException(status_code=503 if not surat.soffice() else 422, detail=str(error))
    return [(surat.file_name(row), pdf) for row, pdf in zip(rows, pdfs)]


def _download(files: list[tuple[str, bytes]], zip_name: str) -> Response:
    if len(files) == 1:
        return _file(files[0][1], files[0][0], "application/pdf")
    return _file(surat.bundle(files), zip_name, "application/zip")


@api.get("/template")
def template_info(jenis: Jenis, _: dict = Depends(allow("surat", "lihat", "tambah", "ubah", "hapus"))):
    with connect() as conn:
        row = conn.execute("SELECT nama_file, diupload_oleh, diupload_at, isi FROM surat_template WHERE jenis = %s", (jenis,)).fetchone()
    if not row:
        return {"ada": False, "nama_file": None, "diupload_oleh": None, "diupload_at": None, "isian": list(surat.ISIAN)}
    return {"ada": True, "nama_file": row["nama_file"], "diupload_oleh": row["diupload_oleh"], "diupload_at": row["diupload_at"],
            "isian": list(surat.ISIAN), "dipakai": surat.scan(row["isi"])["isian"]}


@api.get("/kandidat")
def candidates(jenis: Jenis, dari: date, sampai: date, _: dict = Depends(allow("surat", "tambah"))):
    with connect() as conn:
        return {"rows": conn.execute(
            "SELECT a.id AS aktivitas_id, a.kode_bu, a.nama_bu, a.tanggal, a.jam_mulai, a.jam_selesai, "
            f"(SELECT jsonb_build_object('id', s.id, 'nomor', {NOMOR_SQL}, 'tanggal_surat', s.tanggal_surat) FROM surat s "
            " WHERE s.aktivitas_id = a.id AND s.dibatalkan_at IS NULL) AS surat "
            "FROM aktivitas a WHERE a.jenis = %(aktivitas)s AND a.tanggal BETWEEN %(dari)s AND %(sampai)s ORDER BY a.tanggal, LOWER(a.nama_bu), a.id",
            {"aktivitas": surat.AKTIVITAS[jenis], "dari": dari, "sampai": sampai}).fetchall()}


@api.post("")
def create(body: BuatBody, user: dict = Depends(allow("surat", "tambah"))):
    ids = [item.aktivitas_id for item in body.items]
    urut = [item.nomor_urut for item in body.items]
    if not 2000 <= body.tanggal_surat.year <= 2100 or body.batas_kirim.year > 2100:
        raise HTTPException(status_code=422, detail=["Tanggal surat dan Batas kirim harus di antara tahun 2000 dan 2100."])
    if body.batas_kirim < body.tanggal_surat:
        raise HTTPException(status_code=422, detail=["Batas kirim tidak boleh sebelum Tanggal surat."])
    periode = surat.periode(body.tanggal_surat)
    with connect() as conn:
        _template(conn, body.jenis)
        found = {row["id"]: row for row in conn.execute(
            f"SELECT a.id, a.jenis, a.kode_bu, a.nama_bu, a.tanggal, a.jam_mulai, a.jam_selesai, "
            f"(SELECT {NOMOR_SQL} FROM surat s WHERE s.aktivitas_id = a.id AND s.dibatalkan_at IS NULL) AS nomor_aktif "
            "FROM aktivitas a WHERE a.id = ANY(%s)", (ids,)).fetchall()}
        used = {row["nomor_urut"] for row in conn.execute(
            "SELECT nomor_urut FROM surat WHERE periode = %s AND dibatalkan_at IS NULL AND nomor_urut = ANY(%s)", (periode, [n for n in urut if 1 <= n <= 9999])).fetchall()}
        errors = []
        for item in body.items:
            row = found.get(item.aktivitas_id)
            if not row or row["jenis"] != surat.AKTIVITAS[body.jenis]:
                errors.append(f"Aktivitas {item.aktivitas_id} tidak ada atau bukan {surat.HAL[body.jenis]}.")
            elif row["nomor_aktif"]:
                errors.append(f"{row['nama_bu']} sudah punya surat aktif {row['nomor_aktif']}.")
            if not 1 <= item.nomor_urut <= 9999:
                errors.append(f"Nomor urut harus bilangan bulat 1–9999 ({str(item.nomor_urut)[:20]}).")
            elif urut.count(item.nomor_urut) > 1 or item.nomor_urut in used:
                errors.append(f"Nomor {surat.nomor(item.nomor_urut, body.tanggal_surat)} sudah dipakai.")
        if ids != list(dict.fromkeys(ids)):
            errors.append("Aktivitas yang sama dipilih lebih dari sekali.")
        if errors:
            raise HTTPException(status_code=422, detail=list(dict.fromkeys(errors)))
        rows = [{**found[item.aktivitas_id], "jenis": body.jenis, "nomor_urut": item.nomor_urut, "tanggal_surat": body.tanggal_surat,
                 "batas_kirim": body.batas_kirim} for item in body.items]
        if body.cek:
            return {"items": [{"aktivitas_id": row["id"], "nomor": surat.nomor(row["nomor_urut"], body.tanggal_surat), "kode_bu": row["kode_bu"],
                               "nama_bu": row["nama_bu"], "nama_file": surat.file_name(row)} for row in rows]}
        try:
            for row in rows:
                conn.execute(
                    "INSERT INTO surat (jenis, aktivitas_id, kode_bu, nama_bu, tanggal_pemeriksaan, nomor_urut, periode, tanggal_surat, batas_kirim, dibuat_oleh) "
                    "VALUES (%(jenis)s, %(id)s, %(kode_bu)s, %(nama_bu)s, %(tanggal)s, %(nomor_urut)s, %(periode)s, %(tanggal_surat)s, %(batas_kirim)s, %(oleh)s)",
                    {**row, "periode": periode, "oleh": user["username"]})
        except psycopg.errors.UniqueViolation:   # permintaan serentak memakai nomor/aktivitas yang sama
            raise HTTPException(status_code=422, detail=["Nomor atau aktivitas baru saja dipakai surat lain. Muat ulang lalu coba lagi."])
        # PDF gagal = keluar dengan error = transaksi dibatalkan, tidak ada surat tersimpan.
        files = _pdfs(conn, rows)
    return _download(files, f"Surat {surat.NAMA[body.jenis]} {surat.tanggal(body.tanggal_surat)}.zip")


@api.get("/riwayat")
def history(jenis: Jenis | None = None, dari: date | None = None, sampai: date | None = None, _: dict = Depends(allow("surat"))):
    with connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM ({ROWS_SQL}) r WHERE (%(jenis)s::text IS NULL OR jenis = %(jenis)s) "
            "AND (%(dari)s::date IS NULL OR (dibuat_at AT TIME ZONE 'Asia/Jakarta')::date >= %(dari)s) "
            "AND (%(sampai)s::date IS NULL OR (dibuat_at AT TIME ZONE 'Asia/Jakarta')::date <= %(sampai)s) ORDER BY dibuat_at DESC, id DESC",
            {"jenis": jenis, "dari": dari, "sampai": sampai}).fetchall()
    for row in rows:
        row["tanggal_pemeriksaan"] = row.pop("tanggal")
        del row["jam_mulai"], row["jam_selesai"]
    return {"rows": rows}


def _active(conn, ids: list[int]) -> list[dict]:
    rows = {row["id"]: row for row in conn.execute(f"SELECT * FROM ({ROWS_SQL}) r WHERE id = ANY(%s)", (ids,)).fetchall()}
    if len(rows) != len(set(ids)):
        raise HTTPException(status_code=404, detail="Surat tidak ditemukan.")
    if any(row["status"] != "aktif" for row in rows.values()):
        raise HTTPException(status_code=422, detail="Surat yang dibatalkan tidak bisa diunduh.")
    return [rows[i] for i in dict.fromkeys(ids)]


@api.get("/{surat_id}/unduh")
def download(surat_id: int, _: dict = Depends(allow("surat"))):
    with connect() as conn:
        files = _pdfs(conn, _active(conn, [surat_id]))
    return _download(files, "")


@api.post("/unduh")
def download_many(body: UnduhBody, _: dict = Depends(allow("surat"))):
    with connect() as conn:
        rows = _active(conn, body.ids)
        files = _pdfs(conn, rows)
    return _file(surat.bundle(files), f"Surat terpilih {surat.tanggal(datetime.now(WIB).date())}.zip", "application/zip")


@api.post("/{surat_id}/batalkan")
def cancel(surat_id: int, user: dict = Depends(allow("surat", "hapus"))):
    with connect() as conn:
        row = conn.execute("UPDATE surat SET dibatalkan_oleh = %s, dibatalkan_at = CURRENT_TIMESTAMP WHERE id = %s AND dibatalkan_at IS NULL "
                           "RETURNING id", (user["username"], surat_id)).fetchone()
        if not row:
            exists = conn.execute("SELECT 1 FROM surat WHERE id = %s", (surat_id,)).fetchone()
            raise HTTPException(status_code=422 if exists else 404, detail="Surat sudah dibatalkan." if exists else "Surat tidak ditemukan.")
    return {"ok": True}


@admin.get("/template/file")
def template_file(jenis: Jenis, _: dict = Depends(allow_admin("surat"))):
    with connect() as conn:
        row = conn.execute("SELECT nama_file, isi FROM surat_template WHERE jenis = %s", (jenis,)).fetchone()
    if not row:
        return _file(surat.sample(jenis), f"CONTOH Template {surat.NAMA[jenis]}.docx", surat.DOCX)
    return _file(row["isi"], row["nama_file"], surat.DOCX)


@admin.put("/template")
def template_upload(jenis: Jenis, file: UploadFile = File(...), user: dict = Depends(allow("surat", "ubah"))):
    name = file.filename or ""
    if not name.lower().endswith(".docx"):
        raise HTTPException(status_code=422, detail="Format file harus .docx.")
    content = read_upload(file, 10 * 2 ** 20)
    try:
        found = surat.scan(content)
    except (SuratError, UnicodeDecodeError) as error:
        raise HTTPException(status_code=422, detail=str(error) if isinstance(error, SuratError) else "File harus .docx Word yang tidak rusak.")
    with connect() as conn:
        conn.execute(
            "INSERT INTO surat_template (jenis, nama_file, isi, diupload_oleh) VALUES (%s, %s, %s, %s) ON CONFLICT (jenis) DO UPDATE SET "
            "nama_file = EXCLUDED.nama_file, isi = EXCLUDED.isi, diupload_oleh = EXCLUDED.diupload_oleh, diupload_at = CURRENT_TIMESTAMP",
            (jenis, name, content, user["username"]))
    return {"ada": True, "nama_file": name, "isian": found["isian"], "tidak_dikenal": found["tidak_dikenal"]}
