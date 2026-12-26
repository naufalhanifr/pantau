import logging
from io import BytesIO
from typing import Any, Callable, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from ..auth import current_user, need, rights
from ..config import MONTHS, WEB_DIR
from ..db import actor, audit, connect
from ..services import bu, karyawan, ppu_pn, records
from ..services.backup import backup_db
from ..services.excel import build_template, parse_workbook
from ..services.normalize import ExcelError
from ..templating import render_page
from . import check_month, read_upload, year

router = APIRouter()
api = APIRouter(prefix="/api/admin")
log = logging.getLogger("pantau.admin")

Jenis = Literal["tagihan", "pembayaran", "karyawan"]
# Workspace spreadsheet: tiga jenis PPU BU, plus BU L2 (per bulan) dan BU L3 (per tahun, tanpa bulan).
JenisRecords = Literal["tagihan", "pembayaran", "karyawan", "bu_l2", "bu_l3"]
# PPU PN hanya punya upload dan riwayat: berkasnya ±3 ribu baris dan langsung dari sumber, tanpa workspace.
JenisRiwayat = Literal["tagihan", "pembayaran", "karyawan", "ppu_pn", "bu_l2", "bu_l3"]
# Menu hak akses tiap jenis data.
MENU = {"tagihan": "ppu_bu", "pembayaran": "ppu_bu", "karyawan": "ppu_bu", "ppu_pn": "ppu_pn", "bu_l2": "bu_l2", "bu_l3": "bu_l3"}
# Tahun data yang diupload/disimpan selalu dari form, tidak pernah dari tanggal server.
UploadYear = Query(ge=2000, le=2100)


def manager(user: dict, jenis: str) -> None:
    """Membuka data menu di admin-pantau: salah satu Tambah/Ubah/Hapus menu jenis itu."""
    menu = MENU[jenis]
    if not any(f"{menu}:{aksi}" in rights(user) for aksi in ("tambah", "ubah", "hapus")):
        raise HTTPException(status_code=403, detail="Anda tidak punya akses ke menu ini.")


class Sheet(BaseModel):
    bulan: str
    source: str = ""
    rows: list[dict[str, Any]] = Field(default_factory=list)


class ImportBody(BaseModel):
    """Semua sheet satu upload disimpan dalam satu transaksi: gagal di satu bulan = tidak ada yang tersimpan."""
    tahun: int = Field(ge=2000, le=2100)
    jenis: Jenis
    replace: bool = True
    sheets: list[Sheet] = Field(min_length=1)


class WorkspaceBody(BaseModel):
    tahun: int = Field(ge=2000, le=2100)
    jenis: JenisRecords
    bulan: str = ""   # tidak dipakai bu_l3
    upserts: list[dict[str, Any]] = Field(default_factory=list)
    deletes: list[str] = Field(default_factory=list)


def _record(conn, user: dict, aksi: str, jenis: str, tahun: int, bulan: str, source: str, result: dict) -> None:
    """Catatan audit satu perubahan data: siapa, jenis, periode, nama file, dan jumlah baris (angka dari hasil simpan, tidak ada isi data)."""
    audit(conn, user, aksi, jenis, None, None, {"tahun": tahun, "bulan": bulan, "sumber": source,
                                                **{key: value for key, value in result.items() if isinstance(value, int)}})


def _clean(jenis: str, bulan: str, rows: list[dict[str, Any]], prefix: str = "") -> list:
    """Baris siap simpan; seluruh permintaan ditolak bila ada baris yang salah."""
    check_month(bulan)
    cleaned, errors = karyawan.clean(bulan, rows) if jenis == "karyawan" else records.clean_rows(rows)
    if errors:
        raise HTTPException(status_code=422, detail=[prefix + error for error in errors[:50]])
    return cleaned


def _read_excel(file: UploadFile, parse: Callable[[bytes], Any]) -> Any:
    # Sengaja dipanggil dari endpoint sync: parsing Excel berat CPU dan akan membekukan event loop (semua pengguna) jika async.
    if not (file.filename or "").lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(status_code=422, detail="Format file harus .xlsx atau .xlsm.")
    content = read_upload(file)
    try:
        return parse(content)
    except ExcelError as error:
        raise HTTPException(status_code=422, detail=str(error))
    except Exception:
        log.exception("Gagal membaca Excel %r", file.filename)
        raise HTTPException(status_code=422, detail="File Excel tidak dapat dibaca. Pastikan file .xlsx/.xlsm asli, tidak rusak, dan tidak dikunci kata sandi.")


@router.get("/admin", response_class=HTMLResponse)
def admin_page():
    return render_page(WEB_DIR / "admin" / "index.html")


@api.get("/summary")
def summary(tahun: int = Depends(year), user: dict = Depends(current_user)):
    """Jumlah baris dan total per bulan, hanya untuk menu yang dikelola akun (T/U/H)."""
    menus = {menu for menu in ("ppu_bu", "ppu_pn", "bu_l2", "bu_l3") if any(f"{menu}:{aksi}" in rights(user) for aksi in ("tambah", "ubah", "hapus"))}
    if not menus:
        raise HTTPException(status_code=403, detail="Anda tidak punya akses ke menu ini.")
    keys = {"bulan"} | {f"{key}_{part}" for key, menu in (("karyawan", "ppu_bu"), ("tagihan", "ppu_bu"), ("bayar", "ppu_bu"), ("ppu", "ppu_pn"),
                                                         ("bu_l2", "bu_l2")) if menu in menus for part in ("rows", "total")}
    with connect() as conn:
        per_bulan = [{k: v for k, v in item.items() if k in keys} for item in records.month_summary(conn, tahun)]
        l3 = None
        if "bu_l3" in menus:   # L3 satu daftar per tahun; bulan = bulan pencatatan upload terakhir
            l3 = conn.execute(
                "SELECT COUNT(*) AS rows, COALESCE(SUM(sisa_piutang), 0)::bigint AS total, (SELECT bulan FROM import_log WHERE jenis = 'bu_l3' "
                "AND tahun = %(tahun)s ORDER BY id DESC LIMIT 1) AS bulan FROM bu_l3 WHERE tahun = %(tahun)s", {"tahun": tahun}).fetchone()
        return {"months": MONTHS, "per_bulan": per_bulan, "bu_l3": l3}


@api.post("/ppu-pn/upload")
def upload_ppu_pn(file: UploadFile = File(...), bulan: str = "", simpan: bool = False, tahun: int = UploadYear, user: dict = Depends(current_user)):
    """simpan=False hanya membaca berkas dan melaporkan isinya, untuk ditampilkan di dialog konfirmasi."""
    need(user, "ppu_pn", "tambah")
    check_month(bulan)
    rows = _read_excel(file, lambda content: ppu_pn.read_workbook(BytesIO(content)))
    if not rows:
        raise HTTPException(status_code=422, detail="Tidak ada baris peserta di file; data lama tidak diubah.")
    if not simpan:
        return {"filename": file.filename, "rows": len(rows), "total": sum(row[6] for row in rows), "bulan_file": ppu_pn.month_from_filename(file.filename or "")}
    with connect() as conn:
        if records.has_rows(conn, "ppu_pn", tahun, bulan):
            need(user, "ppu_pn", "ubah")
    backup_db("sebelum-ganti")
    with connect() as conn:
        actor(conn, user)
        if records.has_rows(conn, "ppu_pn", tahun, bulan):   # dicek ulang di transaksi yang menulis: keadaan bisa berubah sejak pemeriksaan pertama
            need(user, "ppu_pn", "ubah")
        result = ppu_pn.import_rows(conn, rows, file.filename or "", tahun, bulan)
        _record(conn, user, "upload", "ppu_pn", tahun, bulan, file.filename or "", result)
        return result


Mode = Literal["tambah", "ganti"]


def _upload_bu(level: str, file: UploadFile, tahun: int, bulan: str, simpan: bool, mode: str, user: dict) -> dict:
    """Pratinjau (simpan=False) menjalankan import di transaksi yang dibatalkan, jadi masuk/keluar sama persis dengan saat disimpan.
    Ganti (bawaan, klien lama): data bulan/tahun di file diganti; Tambah: BU file ditambah atau, bila sudah ada, diperbarui (hak Ubah)."""
    menu = f"bu_{level}"
    need(user, menu, "tambah")
    rows, warnings = _read_excel(file, lambda content: bu.read_workbook(BytesIO(content), level, tahun))
    if not rows:
        raise HTTPException(status_code=422, detail="Tidak ada baris BU di file; data lama tidak diubah.")
    run = lambda conn: (bu.import_l2(conn, rows, file.filename or "", tahun, mode) if level == "l2"
                        else bu.import_l3(conn, rows, file.filename or "", tahun, bulan, mode))
    with connect() as conn:
        result = run(conn)
        conn.rollback()
    if not simpan:
        return {"filename": file.filename, "rows": len(rows), "mode": mode, "peringatan": warnings[:50],
                **{k: v for k, v in result.items() if k not in ("written", "deleted")}}
    if result["deleted"] or result.get("diperbarui"):
        need(user, menu, "ubah")
    backup_db("sebelum-ganti")
    with connect() as conn:
        actor(conn, user)
        result = run(conn)
        if result["deleted"] or result.get("diperbarui"):   # dihitung ulang di transaksi yang menulis (pratinjau di atas bisa sudah basi); gagal = batal
            need(user, menu, "ubah")
        _record(conn, user, mode, menu, tahun, bulan, file.filename or "", result)
    return {key: result[key] for key in ("written", "deleted", "months", "masuk", "keluar", "baru", "diperbarui", "tidak_berubah") if key in result}


@api.post("/bu-l2/upload")
def upload_l2(file: UploadFile = File(...), simpan: bool = False, mode: Mode = "ganti", tahun: int = UploadYear, user: dict = Depends(current_user)):
    return _upload_bu("l2", file, tahun, "", simpan, mode, user)


@api.post("/bu-l3/upload")
def upload_l3(file: UploadFile = File(...), bulan: str = "", simpan: bool = False, mode: Mode = "ganti", tahun: int = UploadYear, user: dict = Depends(current_user)):
    check_month(bulan)
    return _upload_bu("l3", file, tahun, bulan, simpan, mode, user)


@api.post("/upload")
def upload(file: UploadFile = File(...), jenis: str = "", bulan: str = "", user: dict = Depends(current_user)):
    need(user, "ppu_bu", "tambah")
    if jenis == "karyawan":
        # File setahun ±26 MB JSON ke browser: Karyawan hanya lewat tombol Upload per bulan, dan hanya baris bulan itu yang dikirim.
        if bulan not in MONTHS:
            raise HTTPException(status_code=422, detail="Upload Karyawan per bulan: pilih tombol Upload pada bulan yang dituju.")
        sheets = _read_excel(file, lambda content: karyawan.admin_sheets(karyawan.read_workbook(BytesIO(content)), bulan))
    else:
        sheets = _read_excel(file, lambda content: parse_workbook(content, file.filename or ""))
    if not sheets:
        detail = f"Tidak ada data bulan tagih {bulan} di file." if jenis == "karyawan" else "Tidak ada sheet berisi data."
        raise HTTPException(status_code=422, detail=detail)
    return {"filename": file.filename, "sheets": sheets}


# Nama jenis di nama file template.
TEMPLATE_NAMES = {"tagihan": "Tagihan", "pembayaran": "Pembayaran", "karyawan": "Karyawan", "ppu_pn": "PPU PN", "bu_l2": "BU L2", "bu_l3": "BU L3"}


def _xlsx(content: bytes, filename: str) -> Response:
    return Response(
        content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@api.get("/template")
def template(jenis: JenisRiwayat, bulan: str = "", tahun: int = Depends(year), user: dict = Depends(current_user)):
    manager(user, jenis)
    if jenis == "bu_l3":   # daftar setahun: tanpa bulan; parameter bulan diabaikan
        return _xlsx(bu.build_template("l3", "", tahun), f"Template BU L3 {tahun}.xlsx")
    check_month(bulan)
    if jenis == "ppu_pn":
        content, filename = ppu_pn.build_template(bulan, tahun), f"PPU PN sd {bulan} {tahun}.xlsx"
    elif jenis == "bu_l2":
        content, filename = bu.build_template("l2", bulan, tahun), f"Template {TEMPLATE_NAMES[jenis]} {bulan} {tahun}.xlsx"
    else:
        content = karyawan.build_template(bulan, tahun) if jenis == "karyawan" else build_template(bulan)
        filename = f"Template {TEMPLATE_NAMES[jenis]} {bulan} {tahun}.xlsx"
    return _xlsx(content, filename)


@api.post("/import")
def import_data(body: ImportBody, user: dict = Depends(current_user)):
    need(user, "ppu_bu", "tambah")
    prefix = len(body.sheets) > 1
    cleaned = []
    for sheet in body.sheets:
        rows = _clean(body.jenis, sheet.bulan, sheet.rows, f"{sheet.bulan}: " if prefix else "") if sheet.rows else []
        if not rows:   # termasuk file yang hanya berisi baris CONTOH
            raise HTTPException(status_code=422, detail="Tidak ada baris untuk disimpan.")
        cleaned.append((sheet, rows))
    def overwrite(conn) -> bool:
        # Mengganti bulan berisi data, atau tambah saja yang menimpa baris dengan kunci sama = Ubah.
        return any(records.has_rows(conn, body.jenis, body.tahun, sheet.bulan) if body.replace else records.has_keys(
            conn, body.jenis, body.tahun, sheet.bulan, [row[6] if body.jenis == "karyawan" else row["kode_bu"] for row in rows])
            for sheet, rows in cleaned)

    with connect() as conn:
        found = overwrite(conn)
    if found:
        need(user, "ppu_bu", "ubah")
    if body.replace:
        # Divalidasi dulu: percobaan yang pasti ditolak tidak membuat backup yang menggeser backup lama.
        backup_db("sebelum-ganti")
    with connect() as conn:
        actor(conn, user)
        if overwrite(conn):   # dicek ulang di transaksi yang menulis
            need(user, "ppu_bu", "ubah")
        per_bulan = [{"bulan": sheet.bulan, **(
            karyawan.import_month(conn, body.tahun, sheet.bulan, rows, body.replace, sheet.source) if body.jenis == "karyawan"
            else records.import_rows(conn, body.jenis, body.tahun, sheet.bulan, rows, body.replace, sheet.source)
        )} for sheet, rows in cleaned]
        audit(conn, user, "ganti" if body.replace else "tambah", body.jenis, None, None, {"tahun": body.tahun, "per_bulan": [
            {**item, "sumber": sheet.source} for item, (sheet, _) in zip(per_bulan, cleaned)]})
        return {"per_bulan": per_bulan}


@api.get("/records")
def get_records(jenis: JenisRecords, bulan: str = "", tahun: int = Depends(year), user: dict = Depends(current_user)):
    manager(user, jenis)
    if jenis != "bu_l3":   # BU L3 satu daftar per tahun
        check_month(bulan)
    with connect() as conn:
        if jenis.startswith("bu_"):
            rows = bu.workspace_rows(conn, jenis[3:], tahun, bulan)
        else:
            rows = karyawan.month_rows(conn, tahun, bulan) if jenis == "karyawan" else records.month_rows(conn, jenis, tahun, bulan)
    return {"jenis": jenis, "bulan": bulan, "rows": rows}


def _save_bu(body: WorkspaceBody, user: dict) -> dict:
    """Workspace BU L2/L3: baris baru butuh Tambah, baris yang isinya berubah Ubah, baris dihapus Hapus (diperiksa di sini, bukan hanya di tombol)."""
    menu, level = body.jenis, body.jenis[3:]
    manager(user, menu)
    if body.deletes:
        need(user, menu, "hapus")
    if level == "l2":
        check_month(body.bulan)
    rows, errors = bu.clean_rows(level, body.upserts)
    if errors:
        raise HTTPException(status_code=422, detail=errors[:50])

    def plan(conn) -> dict:
        result = bu.workspace_plan(conn, level, body.tahun, body.bulan, rows, body.deletes)
        if result["baru"]:
            need(user, menu, "tambah")
        if result["diperbarui"]:
            need(user, menu, "ubah")
        return result

    with connect() as conn:
        found = plan(conn)
    if not (found["baru"] or found["diperbarui"] or found["gone"]):
        return {"written": 0, "deleted": 0, "baru": 0, "diperbarui": 0, "tidak_berubah": len(found["sama"])}
    backup_db("sebelum-ganti")   # setelah validasi dan hak: percobaan yang ditolak tidak menggeser backup lama
    with connect() as conn:
        actor(conn, user)
        result = bu.save_workspace(conn, level, body.tahun, body.bulan, plan(conn))   # dihitung ulang di transaksi yang menulis
        _record(conn, user, "workspace", menu, body.tahun, body.bulan, "Workspace", result)
        return result


@api.put("/records")
def save_records(body: WorkspaceBody, user: dict = Depends(current_user)):
    if body.jenis.startswith("bu_"):
        return _save_bu(body, user)
    manager(user, body.jenis)
    rows = _clean(body.jenis, body.bulan, body.upserts)
    with connect() as conn:
        # Hak per aksi seperti _save_bu, dihitung di transaksi yang menulis: baris baru = Tambah, berubah = Ubah, dihapus = Hapus.
        plan = (karyawan.workspace_plan(conn, body.tahun, body.bulan, rows, body.deletes) if body.jenis == "karyawan"
                else records.workspace_plan(conn, body.jenis, body.tahun, body.bulan, rows, body.deletes))
        for key, aksi in (("baru", "tambah"), ("diubah", "ubah"), ("hapus", "hapus")):
            if plan[key]:
                need(user, "ppu_bu", aksi)
        actor(conn, user)
        result = (karyawan.save_workspace(conn, body.tahun, body.bulan, rows, body.deletes) if body.jenis == "karyawan"
                  else records.save_workspace(conn, body.jenis, body.tahun, body.bulan, rows, body.deletes))
        _record(conn, user, "workspace", body.jenis, body.tahun, body.bulan, "Workspace admin", {**result, **{f"{k}_baris": v for k, v in plan.items()}})
        return result


@api.get("/history")
def history(jenis: JenisRiwayat, tahun: int = Depends(year), user: dict = Depends(current_user)):
    manager(user, jenis)
    with connect() as conn:
        return {"rows": records.import_log(conn, jenis, tahun)}
