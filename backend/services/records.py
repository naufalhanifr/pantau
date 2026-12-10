from typing import Any, Iterable

from ..config import MONTHS
from ..db import log_change
from .normalize import amount_error, normalize_kode, normalize_name, parse_amount

JENIS_TABLE = {"tagihan": "tagihan", "pembayaran": "pembayaran"}

# Semua bulan sekaligus; BU yang hanya ada di tagihan atau hanya di pembayaran tetap muncul.
MONITORING_SQL = """
WITH keys AS (
    SELECT kode_bu, bulan FROM tagihan
    UNION
    SELECT kode_bu, bulan FROM pembayaran
)
SELECT k.kode_bu,
       COALESCE(t.nama_bu, b.nama_bu, p.nama_bu, '') AS nama_bu,
       array_position(%(months)s::text[], k.bulan) AS month,
       k.bulan,
       COALESCE(t.nominal, 0) AS tagihan,
       COALESCE(b.nominal, 0) AS bayar
FROM keys k
LEFT JOIN perusahaan p ON p.kode_bu = k.kode_bu
LEFT JOIN tagihan t ON t.kode_bu = k.kode_bu AND t.bulan = k.bulan
LEFT JOIN pembayaran b ON b.kode_bu = k.kode_bu AND b.bulan = k.bulan
WHERE k.bulan = ANY(%(months)s)
ORDER BY month, tagihan DESC, k.kode_bu
"""


def monitoring_rows(conn: Any) -> list[dict[str, Any]]:
    """Baris per BU per bulan untuk web monitoring (format yang dipakai dashboard)."""
    return conn.execute(MONITORING_SQL, {"months": MONTHS}).fetchall()


def month_rows(conn: Any, jenis: str, bulan: str) -> list[dict[str, Any]]:
    """Baris satu jenis (tagihan/pembayaran) pada satu bulan untuk workspace admin."""
    table = JENIS_TABLE[jenis]
    sql = (
        "SELECT t.kode_bu, COALESCE(t.nama_bu, p.nama_bu, '') AS nama_bu, t.peserta, t.nominal "
        f"FROM {table} t LEFT JOIN perusahaan p ON p.kode_bu = t.kode_bu "
        "WHERE t.bulan = %s ORDER BY t.nominal DESC, t.kode_bu"
    )
    return conn.execute(sql, (bulan,)).fetchall()


# Ringkasan per bulan di halaman Upload admin: awalan kunci hasil -> (tabel, kolom nominal).
SUMMARY_SOURCES = {
    "karyawan": ("karyawan", "nominal_tagihan"), "tagihan": ("tagihan", "nominal"),
    "bayar": ("pembayaran", "nominal"), "ppu": ("ppu_pn", "saldo"),
}


def month_summary(conn: Any) -> list[dict[str, Any]]:
    summary = {bulan: {"bulan": bulan} for bulan in MONTHS}
    for key, (table, column) in SUMMARY_SOURCES.items():   # konstanta, bukan input
        found = {row["bulan"]: row for row in conn.execute(
            f"SELECT bulan, COUNT(*) AS n, SUM({column})::bigint AS total FROM {table} GROUP BY bulan"
        )}
        for bulan, item in summary.items():
            row = found.get(bulan)
            item[f"{key}_rows"], item[f"{key}_total"] = (row["n"], row["total"]) if row else (0, 0)
    return list(summary.values())


def clean_rows(rows: Iterable[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    cleaned, errors, seen = [], [], set()
    for position, row in enumerate(rows, start=1):
        kode = normalize_kode(row.get("kode_bu"))
        if not kode:
            errors.append(f"Baris {position}: KODE BU kosong.")
            continue
        if kode in seen:
            errors.append(f"Baris {position}: KODE BU {kode} duplikat.")
            continue
        seen.add(kode)
        if not (kode.isdigit() and len(kode) == 8):
            errors.append(f"Baris {position}: KODE BU harus 8 digit angka ({kode[:40]}).")
            continue
        problems = [amount_error(row.get(field), label) for field, label in (("peserta", "Peserta"), ("nominal", "Nominal"))]
        if any(problems):
            errors += [f"Baris {position} (KODE BU {kode}): {problem}" for problem in problems if problem]
            continue
        cleaned.append({
            "kode_bu": kode,
            "nama_bu": normalize_name(row.get("nama_bu")),
            "peserta": parse_amount(row.get("peserta")),
            "nominal": parse_amount(row.get("nominal")),
        })
    return cleaned, errors


def _save(conn: Any, table: str, bulan: str, cleaned: list[dict[str, Any]]) -> None:
    """Baris dari clean_rows (KODE BU unik). Perusahaan dulu: tabel jumlah merujuk ke sana."""
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO perusahaan (kode_bu, nama_bu) VALUES (%(kode_bu)s, %(nama_bu)s) "
            "ON CONFLICT (kode_bu) DO UPDATE SET nama_bu = excluded.nama_bu",
            [row for row in cleaned if row["nama_bu"]],
        )
        # Tanpa nama: KODE BU dipakai sebagai nama, dan nama yang sudah ada tidak ditimpa.
        cur.executemany(
            "INSERT INTO perusahaan (kode_bu, nama_bu) VALUES (%(kode_bu)s, %(kode_bu)s) ON CONFLICT (kode_bu) DO NOTHING",
            [row for row in cleaned if not row["nama_bu"]],
        )
        # Nama ikut disimpan per bulan: BU yang berganti nama tidak mengubah tampilan bulan-bulan sebelumnya.
        cur.executemany(
            f"INSERT INTO {table} (kode_bu, bulan, periode, peserta, nominal, nama_bu) "
            "VALUES (%(kode_bu)s, %(bulan)s, %(bulan)s, %(peserta)s, %(nominal)s, NULLIF(%(nama_bu)s, '')) "
            "ON CONFLICT (kode_bu, bulan) DO UPDATE SET peserta = excluded.peserta, nominal = excluded.nominal, "
            f"nama_bu = COALESCE(excluded.nama_bu, {table}.nama_bu)",
            [{**row, "bulan": bulan} for row in cleaned],
        )


def import_rows(conn: Any, jenis: str, bulan: str, cleaned: list[dict[str, Any]], replace: bool, source: str) -> dict[str, int]:
    """Simpan hasil upload satu jenis (tagihan | pembayaran) pada satu bulan; baris dari clean_rows."""
    table = JENIS_TABLE[jenis]
    deleted = conn.execute(f"DELETE FROM {table} WHERE bulan = %s", (bulan,)).rowcount if replace else 0
    _save(conn, table, bulan, cleaned)
    log_change(conn, "upload", source, jenis, bulan, len(cleaned), deleted)
    return {"written": len(cleaned), "deleted": deleted}


def save_workspace(conn: Any, jenis: str, bulan: str, cleaned: list[dict[str, Any]], deletes: list[str]) -> dict[str, int]:
    """Simpan perubahan dari workspace spreadsheet satu jenis: baris diubah/ditambah (dari clean_rows) dan baris dihapus."""
    table = JENIS_TABLE[jenis]
    kodes = [normalize_kode(k) for k in deletes if k]
    deleted = conn.execute(f"DELETE FROM {table} WHERE bulan = %s AND kode_bu = ANY(%s)", (bulan, kodes)).rowcount
    _save(conn, table, bulan, cleaned)
    log_change(conn, "workspace", "Workspace admin", jenis, bulan, len(cleaned), deleted)
    return {"written": len(cleaned), "deleted": deleted}


def import_log(conn: Any, jenis: str, limit: int = 100) -> list[dict[str, Any]]:
    """Riwayat satu jenis, termasuk upload rekap yang mengubah tagihan dan pembayaran sekaligus."""
    rekap = "rekap" if jenis in JENIS_TABLE else jenis
    sql = "SELECT * FROM import_log WHERE jenis IN (%s, %s) ORDER BY id DESC LIMIT %s"
    return conn.execute(sql, (jenis, rekap, limit)).fetchall()
