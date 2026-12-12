"""PPU PN: peserta per Satker per SKPD, untuk menu PPU PN di web monitoring.

Import: lewat admin-pantau (menu PPU PN), atau python -m backend.services.ppu_pn "Data/PPU PN sd Oktober 2026.xlsx" 2026
Sumber: sheet Gabungan, satu baris per peserta/keluarga. Kolom wajib: SKPD, Satker, nmpst, pisapst, ketjnspeserta,
bulan_menunggak, saldo. Bila ada, nokapst (hanya kunci riwayat, tidak pernah dikirim ke browser), nomor_hp, email,
nohp_mobjkn, dan email_mobjkn ikut disimpan; alamat tidak. Tunggakan = jumlah saldo, cocok dengan sheet SKPD dan Satker.
Tiap file berisi posisi satu bulan (dari nama file: "sd Oktober 2026" = Oktober), jadi import hanya mengganti bulan itu.
"""
import re
import sys
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from ..config import MONTHS
from ..db import log_change
from .excel import template_workbook
from .normalize import ExcelError, amount_error, like_pattern, normalize_name, parse_amount

SHEET = "Gabungan"
COLUMNS = {
    "skpd": "skpd", "satker": "satker", "nama_peserta": "nmpst", "status": "pisapst",
    "jenis": "ketjnspeserta", "bulan_menunggak": "bulan_menunggak", "saldo": "saldo",
}
OPTIONAL = ("nokapst", "nomor_hp", "email", "nohp_mobjkn", "email_mobjkn")
# Kode pisapst -> label yang sama dengan Status Peserta di Daftar Karyawan.
STATUS = {"P": "Peserta", "I": "Istri", "S": "Suami", "A": "Anak", "T": "Keluarga Tambahan"}
# Kolom yang bisa diurutkan di tabel Karyawan; nama ini masuk ke SQL, jadi hanya dari daftar ini.
SORT_COLUMNS = ("nama_peserta", "status", "satker", "skpd")
# Lingkup akun SKPD/Satker; None = semua (pegawai).
SCOPE_SQL = "(%(scope_skpd)s::text IS NULL OR skpd = %(scope_skpd)s) AND (%(scope_satker)s::text IS NULL OR satker = %(scope_satker)s)"


def scope_params(skpd: str | None = None, satker: str | None = None) -> dict[str, str | None]:
    return {"scope_skpd": skpd, "scope_satker": satker}


def _text(value: Any) -> str | None:
    """Nomor dari Excel bisa berupa angka (float); simpan sebagai teks tanpa .0."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value if value is not None else "").strip()
    return text or None


def read_workbook(path: Any) -> list[tuple]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        if SHEET not in workbook.sheetnames:
            raise ExcelError(f"Sheet {SHEET} tidak ditemukan.")
        rows = workbook[SHEET].iter_rows(values_only=True)
        header = [str(cell or "").strip().lower() for cell in next(rows, ())]
        missing = [name for name in COLUMNS.values() if name not in header]
        if missing:
            raise ExcelError(f"Kolom tidak ditemukan di sheet {SHEET}: {', '.join(missing)}")
        index = [header.index(name) for name in COLUMNS.values()]
        extra = [header.index(name) if name in header else None for name in OPTIONAL]
        parsed, problems = [], []
        for position, row in enumerate(rows, start=2):
            row = (*row, *[None] * (len(header) - len(row)))
            values = [row[i] for i in index]
            skpd, satker, nama, status, jenis = (normalize_name(value) for value in values[:5])
            if not (skpd and satker) or skpd == "CONTOH":   # ribuan baris kosong di bawah data; baris contoh template
                continue
            errors = [amount_error(values[5], "bulan_menunggak"), amount_error(values[6], "saldo")]
            problems += [f"Baris {position}: {error}" for error in errors if error]
            contacts = [_text(row[i]) if i is not None else None for i in extra]
            parsed.append((skpd, satker, nama, STATUS.get(status.upper(), status), jenis, parse_amount(values[5]), parse_amount(values[6]), *contacts))
        if problems:
            raise ExcelError("Data lama tidak diubah. Perbaiki dulu:\n" + "\n".join(problems[:50]))
        return parsed
    finally:
        workbook.close()


def build_template(bulan: str, tahun: int) -> bytes:
    headers = ["SKPD", "Satker", "nokapst", "nmpst", "pisapst", "ketjnspeserta", "bulan_menunggak", "saldo", *OPTIONAL[1:]]
    example = ["CONTOH", "SATKER CONTOH", "0000000000001", "PESERTA CONTOH", "P", "PNS DAERAH", 1, 100000, "081200000000",
               "contoh@contoh.id", "081200000000", "contoh@contoh.id"]
    return template_workbook(SHEET, headers, example, text_columns=(2, 8, 10))


def month_from_filename(path: Any) -> str | None:
    """Bulan terakhir yang disebut di nama file: "PPU PN Januari sd Oktober 2026.xlsx" -> Oktober."""
    found = [word.title() for word in re.findall(r"[A-Za-z]+", Path(path).stem) if word.title() in MONTHS]
    return found[-1] if found else None


def import_rows(conn: Any, rows: list[tuple], source: str, tahun: int, bulan: str) -> dict[str, int]:
    deleted = conn.execute("DELETE FROM ppu_pn WHERE tahun = %s AND bulan = %s", (tahun, bulan)).rowcount
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO ppu_pn (tahun, bulan, skpd, satker, nama_peserta, status, jenis, bulan_menunggak, saldo, "
            f"{', '.join(OPTIONAL)}) VALUES ({', '.join(['%s'] * 14)})",
            [(tahun, bulan, *row) for row in rows],
        )
    log_change(conn, "upload", source, "ppu_pn", tahun, bulan, len(rows), deleted)
    return {"written": len(rows), "deleted": deleted}


def available_months(conn: Any, tahun: int, scope: dict | None = None) -> list[str]:
    found = {row["bulan"] for row in conn.execute(
        f"SELECT DISTINCT bulan FROM ppu_pn WHERE tahun = %(tahun)s AND {SCOPE_SQL}", {"tahun": tahun, **(scope or scope_params())})}
    return [bulan for bulan in MONTHS if bulan in found]


def satker_summary(conn: Any, tahun: int, bulan: str, scope: dict | None = None) -> list[dict[str, Any]]:
    """Peserta dan tunggakan per Satker beserta SKPD induknya; daftar SKPD dikelompokkan dari sini di browser."""
    return conn.execute(
        "SELECT skpd, satker, COUNT(*) AS peserta, SUM(saldo)::bigint AS tunggakan FROM ppu_pn "
        f"WHERE tahun = %(tahun)s AND bulan = %(bulan)s AND {SCOPE_SQL} GROUP BY skpd, satker ORDER BY LOWER(skpd), LOWER(satker)",
        {"tahun": tahun, "bulan": bulan, **(scope or scope_params())},
    ).fetchall()


def summary(conn: Any, tahun: int, bulan: str, scope: dict | None = None) -> dict[str, Any]:
    rows = satker_summary(conn, tahun, bulan, scope)
    skpd_totals: dict[str, int] = {}
    for row in rows:
        skpd_totals[row["skpd"]] = skpd_totals.get(row["skpd"], 0) + row["tunggakan"]
    return {"rows": rows, "skpd_totals": skpd_totals, "total_tunggakan": sum(skpd_totals.values())}


SEBARAN = ((1, "1 bulan"), (2, "2 bulan"), (3, "3 bulan atau lebih"))


def spread(conn: Any, tahun: int, bulan: str, skpd: str, satker: str, scope: dict | None = None) -> dict[str, Any]:
    """Sebaran lama menunggak (1, 2, 3+ bulan) di lingkup akun; skpd/satker kosong = semua di lingkup."""
    found = conn.execute(
        "SELECT LEAST(bulan_menunggak, 3) AS urut, COUNT(*) AS peserta, COALESCE(SUM(saldo), 0)::bigint AS tunggakan, "
        "COALESCE(SUM(bulan_menunggak), 0)::bigint AS bulan FROM ppu_pn "
        f"WHERE tahun = %(tahun)s AND bulan = %(bulan)s AND {SCOPE_SQL} AND (%(skpd)s = '' OR skpd = %(skpd)s) "
        "AND (%(satker)s = '' OR satker = %(satker)s) GROUP BY 1",
        {"tahun": tahun, "bulan": bulan, "skpd": skpd, "satker": satker, **(scope or scope_params())},
    ).fetchall()
    by = {row["urut"]: row for row in found}
    peserta = sum(row["peserta"] for row in found)
    return {
        "peserta": peserta, "tunggakan": sum(row["tunggakan"] for row in found),
        "rata_rata_bulan": round(sum(row["bulan"] for row in found) / peserta, 2) if peserta else 0,
        "rows": [{"urut": urut, "label": label, "peserta": by.get(urut, {}).get("peserta", 0), "tunggakan": by.get(urut, {}).get("tunggakan", 0)}
                 for urut, label in SEBARAN],
    }


def detail(conn: Any, tahun: int, bulan: str, skpd: str, satker: str, scope: dict | None = None) -> dict[str, Any] | None:
    """Rincian satu SKPD (satker kosong) atau satu Satker pada satu bulan. Hanya angka agregat, tanpa nama orang."""
    clause = f"WHERE tahun = %(tahun)s AND bulan = %(bulan)s AND skpd = %(skpd)s AND {SCOPE_SQL}" + (" AND satker = %(satker)s" if satker else "")
    params = {"tahun": tahun, "bulan": bulan, "skpd": skpd, "satker": satker, **(scope or scope_params())}
    total = conn.execute(
        f"SELECT COUNT(*) AS peserta, COUNT(DISTINCT satker) AS jumlah_satker, SUM(saldo)::bigint AS tunggakan FROM ppu_pn {clause}",
        params,
    ).fetchone()
    if not total["peserta"]:
        return None
    per_jenis = conn.execute(
        f"SELECT jenis AS label, COUNT(*) AS peserta, SUM(saldo)::bigint AS tunggakan FROM ppu_pn {clause} "
        "GROUP BY label ORDER BY peserta DESC, label",
        params,
    ).fetchall()
    return {"skpd": skpd, "satker": satker, **total, "per_jenis": per_jenis}


def peserta_page(
    conn: Any, tahun: int, bulan: str, skpd: str, satker: str, q: str, page: int, size: int, sort: str = "", desc: bool = False,
    status: str = "", scope: dict | None = None,
) -> dict[str, Any]:
    where, params = [f"tahun = %(tahun)s AND bulan = %(bulan)s AND {SCOPE_SQL}"], {"tahun": tahun, "bulan": bulan, **(scope or scope_params())}
    for key, value, sql in (("skpd", skpd, "skpd = %(skpd)s"), ("satker", satker, "satker = %(satker)s"),
                            ("status", status, "LOWER(status) = LOWER(%(status)s)"), ("q", q and like_pattern(q), "nama_peserta ILIKE %(q)s ESCAPE '\\'")):
        if value:
            where.append(sql)
            params[key] = value
    clause = f"WHERE {' AND '.join(where)}"
    total = conn.execute(f"SELECT COUNT(*) AS n FROM ppu_pn {clause}", params).fetchone()["n"]
    page = min(max(1, page), max(1, -(-total // size)))
    sort_by = f"LOWER({sort}) {'DESC' if desc else 'ASC'}, " if sort in SORT_COLUMNS else ""
    # Kolom urutan menjaga urutan asli file Excel di PostgreSQL, sekaligus id baris untuk riwayat.
    rows = conn.execute(
        f"SELECT urutan AS id, bulan, skpd, satker, nama_peserta, status, jenis, bulan_menunggak, saldo FROM ppu_pn {clause} "
        f"ORDER BY {sort_by}LOWER(skpd), LOWER(satker), urutan LIMIT %(limit)s OFFSET %(offset)s",
        {**params, "limit": size, "offset": (page - 1) * size},
    )
    return {"total": total, "page": page, "rows": rows.fetchall()}


def history(conn: Any, tahun: int, row_id: int, scope: dict | None = None) -> dict[str, Any] | None:
    """Tunggakan per bulan satu peserta di tahun itu, dikaitkan lewat nokapst (tanpa nokapst: baris itu saja). Kontak dari bulan terakhir."""
    params = {"tahun": tahun, "id": row_id, **(scope or scope_params())}
    rows = conn.execute(
        "WITH p AS (SELECT nokapst, urutan FROM ppu_pn WHERE urutan = %(id)s AND tahun = %(tahun)s AND " + SCOPE_SQL + ") "
        "SELECT x.bulan, x.bulan_menunggak, x.saldo, x.nama_peserta, x.status, x.skpd, x.satker, "
        f"{', '.join('x.' + name for name in OPTIONAL[1:])} FROM ppu_pn x, p "
        "WHERE x.tahun = %(tahun)s AND (x.urutan = p.urutan OR x.nokapst = p.nokapst) "
        "ORDER BY array_position(%(months)s::text[], x.bulan)",
        {**params, "months": MONTHS},
    ).fetchall()
    if not rows:
        return None
    last = rows[-1]
    return {
        "peserta": {key: last[key] for key in ("nama_peserta", "status", "skpd", "satker", *OPTIONAL[1:])},
        "rows": [{key: row[key] for key in ("bulan", "bulan_menunggak", "saldo")} for row in rows],
    }


if __name__ == "__main__":
    from ..db import connect, init_db
    from .backup import backup_db

    if len(sys.argv) != 3 or not sys.argv[2].isdigit():
        sys.exit('Pakai: python -m backend.services.ppu_pn "Data/PPU PN sd Oktober 2026.xlsx" 2026')
    init_db()
    bulan = month_from_filename(sys.argv[1])
    if not bulan:
        sys.exit('Nama file harus menyebut bulan, contoh: "PPU PN sd Oktober 2026.xlsx"; data lama tidak diubah.')
    try:
        parsed = read_workbook(sys.argv[1])
    except ValueError as error:
        sys.exit(str(error))
    if not parsed:
        sys.exit("Tidak ada baris peserta di file; data lama tidak diubah.")
    backup_db("sebelum-ganti")
    with connect() as conn:
        result = import_rows(conn, parsed, sys.argv[1], int(sys.argv[2]), bulan)
    print(f"{result['written']} peserta PPU PN bulan {bulan} disimpan; {result['deleted']} baris lama bulan itu diganti.")
