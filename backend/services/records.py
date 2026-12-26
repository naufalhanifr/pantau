from typing import Any, Iterable

from ..config import MONTHS
from ..db import log_change
from .normalize import amount_error, normalize_kode, normalize_name, parse_amount

JENIS_TABLE = {"tagihan": "tagihan", "pembayaran": "pembayaran"}

# Semua bulan sekaligus; BU yang hanya ada di tagihan atau hanya di pembayaran tetap muncul.
MONITORING_SQL = """
WITH keys AS (
    SELECT kode_bu, bulan FROM tagihan WHERE tahun = %(tahun)s
    UNION
    SELECT kode_bu, bulan FROM pembayaran WHERE tahun = %(tahun)s
)
SELECT k.kode_bu,
       COALESCE(t.nama_bu, b.nama_bu, p.nama_bu, '') AS nama_bu,
       array_position(%(months)s::text[], k.bulan) AS month,
       k.bulan,
       COALESCE(t.nominal, 0) AS tagihan,
       COALESCE(b.nominal, 0) AS bayar
FROM keys k
LEFT JOIN perusahaan p ON p.kode_bu = k.kode_bu
LEFT JOIN tagihan t ON t.tahun = %(tahun)s AND t.kode_bu = k.kode_bu AND t.bulan = k.bulan
LEFT JOIN pembayaran b ON b.tahun = %(tahun)s AND b.kode_bu = k.kode_bu AND b.bulan = k.bulan
WHERE k.bulan = ANY(%(months)s) AND (%(kode_bu)s::text IS NULL OR k.kode_bu = %(kode_bu)s)
ORDER BY month, tagihan DESC, k.kode_bu
"""


def monitoring_rows(conn: Any, tahun: int, kode_bu: str | None = None) -> list[dict[str, Any]]:
    """Baris per BU per bulan untuk web monitoring (format yang dipakai dashboard); kode_bu untuk akun BU."""
    return conn.execute(MONITORING_SQL, {"months": MONTHS, "tahun": tahun, "kode_bu": kode_bu}).fetchall()


def month_rows(conn: Any, jenis: str, tahun: int, bulan: str) -> list[dict[str, Any]]:
    """Baris satu jenis (tagihan/pembayaran) pada satu bulan untuk workspace admin."""
    table = JENIS_TABLE[jenis]
    sql = (
        "SELECT t.kode_bu, COALESCE(t.nama_bu, p.nama_bu, '') AS nama_bu, t.peserta, t.nominal "
        f"FROM {table} t LEFT JOIN perusahaan p ON p.kode_bu = t.kode_bu "
        "WHERE t.tahun = %s AND t.bulan = %s ORDER BY t.nominal DESC, t.kode_bu"
    )
    return conn.execute(sql, (tahun, bulan)).fetchall()


# Ringkasan per bulan di halaman Upload admin: awalan kunci hasil -> (tabel, kolom nominal).
SUMMARY_SOURCES = {
    "karyawan": ("karyawan", "nominal_tagihan"), "tagihan": ("tagihan", "nominal"),
    "bayar": ("pembayaran", "nominal"), "ppu": ("ppu_pn", "saldo"), "bu_l2": ("bu_l2", "sisa_piutang"),
}


def month_summary(conn: Any, tahun: int) -> list[dict[str, Any]]:
    summary = {bulan: {"bulan": bulan} for bulan in MONTHS}
    for key, (table, column) in SUMMARY_SOURCES.items():   # konstanta, bukan input
        found = {row["bulan"]: row for row in conn.execute(
            f"SELECT bulan, COUNT(*) AS n, SUM({column})::bigint AS total FROM {table} WHERE tahun = %s GROUP BY bulan", (tahun,)
        )}
        for bulan, item in summary.items():
            row = found.get(bulan)
            item[f"{key}_rows"], item[f"{key}_total"] = (row["n"], row["total"]) if row else (0, 0)
    return list(summary.values())


def clean_rows(rows: Iterable[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    cleaned, errors, seen = [], [], set()
    for position, row in enumerate(rows, start=1):
        kode = normalize_kode(row.get("kode_bu"))
        if kode == "CONTOH":   # baris contoh template
            continue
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


def _save(conn: Any, table: str, tahun: int, bulan: str, cleaned: list[dict[str, Any]]) -> None:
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
            f"INSERT INTO {table} (tahun, kode_bu, bulan, periode, peserta, nominal, nama_bu) "
            "VALUES (%(tahun)s, %(kode_bu)s, %(bulan)s, %(bulan)s, %(peserta)s, %(nominal)s, NULLIF(%(nama_bu)s, '')) "
            "ON CONFLICT (tahun, kode_bu, bulan) DO UPDATE SET peserta = excluded.peserta, nominal = excluded.nominal, "
            f"nama_bu = COALESCE(excluded.nama_bu, {table}.nama_bu)",
            [{**row, "tahun": tahun, "bulan": bulan} for row in cleaned],
        )


def has_rows(conn: Any, jenis: str, tahun: int, bulan: str) -> bool:
    table = {"karyawan": "karyawan", "ppu_pn": "ppu_pn", **JENIS_TABLE}[jenis]
    return conn.execute(f"SELECT 1 FROM {table} WHERE tahun = %s AND bulan = %s LIMIT 1", (tahun, bulan)).fetchone() is not None


def has_keys(conn: Any, jenis: str, tahun: int, bulan: str, keys: list[str]) -> bool:
    """Ada baris bulan itu dengan kunci yang sama (upload tambah saja akan menimpanya)."""
    table, column = ("karyawan", "noka_keluarga") if jenis == "karyawan" else (JENIS_TABLE[jenis], "kode_bu")
    return conn.execute(f"SELECT 1 FROM {table} WHERE tahun = %s AND bulan = %s AND {column} = ANY(%s) LIMIT 1", (tahun, bulan, keys)).fetchone() is not None


def workspace_plan(conn: Any, jenis: str, tahun: int, bulan: str, cleaned: list[dict[str, Any]], deletes: list[str]) -> dict[str, int]:
    """Jumlah baris workspace tagihan/pembayaran yang baru (hak Tambah), berubah (hak Ubah, termasuk ganti nama master perusahaan) dan
    dihapus (hak Hapus). Kode di deletes sekaligus di upserts dihitung sebagai upsert."""
    table = JENIS_TABLE[jenis]
    kodes = [row["kode_bu"] for row in cleaned]
    found = {r["kode_bu"]: r for r in conn.execute(
        f"SELECT t.kode_bu, t.peserta, t.nominal, COALESCE(t.nama_bu, p.nama_bu) AS nama_bu FROM {table} t "
        "LEFT JOIN perusahaan p ON p.kode_bu = t.kode_bu WHERE t.tahun = %s AND t.bulan = %s AND t.kode_bu = ANY(%s)", (tahun, bulan, kodes))}
    master = {r["kode_bu"]: r["nama_bu"] for r in conn.execute("SELECT kode_bu, nama_bu FROM perusahaan WHERE kode_bu = ANY(%s)", (kodes,))}
    baru = diubah = 0
    for row in cleaned:
        old, nama = found.get(row["kode_bu"]), row["nama_bu"]
        baru += old is None
        # Nama kosong tidak mengubah apa pun (_save); nama terisi yang beda dari master mengganti nama master perusahaan.
        diubah += (old is not None and ((old["peserta"], old["nominal"]) != (row["peserta"], row["nominal"]) or bool(nama) and nama != old["nama_bu"])
                   or bool(nama) and master.get(row["kode_bu"], nama) != nama)
    wanted = [k for k in dict.fromkeys(normalize_kode(k) for k in deletes) if k and k not in set(kodes)]
    hapus = conn.execute(f"SELECT COUNT(*) AS n FROM {table} WHERE tahun = %s AND bulan = %s AND kode_bu = ANY(%s)", (tahun, bulan, wanted)).fetchone()["n"]
    return {"baru": baru, "diubah": diubah, "hapus": hapus}


def import_rows(conn: Any, jenis: str, tahun: int, bulan: str, cleaned: list[dict[str, Any]], replace: bool, source: str) -> dict[str, int]:
    """Simpan hasil upload satu jenis (tagihan | pembayaran) pada satu bulan; baris dari clean_rows."""
    table = JENIS_TABLE[jenis]
    deleted = conn.execute(f"DELETE FROM {table} WHERE tahun = %s AND bulan = %s", (tahun, bulan)).rowcount if replace else 0
    _save(conn, table, tahun, bulan, cleaned)
    log_change(conn, "upload", source, jenis, tahun, bulan, len(cleaned), deleted)
    return {"written": len(cleaned), "deleted": deleted}


def save_workspace(conn: Any, jenis: str, tahun: int, bulan: str, cleaned: list[dict[str, Any]], deletes: list[str]) -> dict[str, int]:
    """Simpan perubahan dari workspace spreadsheet satu jenis: baris diubah/ditambah (dari clean_rows) dan baris dihapus."""
    table = JENIS_TABLE[jenis]
    kodes = [normalize_kode(k) for k in deletes if k]
    deleted = conn.execute(f"DELETE FROM {table} WHERE tahun = %s AND bulan = %s AND kode_bu = ANY(%s)", (tahun, bulan, kodes)).rowcount
    _save(conn, table, tahun, bulan, cleaned)
    log_change(conn, "workspace", "Workspace admin", jenis, tahun, bulan, len(cleaned), deleted)
    return {"written": len(cleaned), "deleted": deleted}


def import_log(conn: Any, jenis: str, tahun: int, limit: int = 100) -> list[dict[str, Any]]:
    """Riwayat satu jenis pada satu tahun, termasuk upload rekap yang mengubah tagihan dan pembayaran sekaligus."""
    rekap = "rekap" if jenis in JENIS_TABLE else jenis
    sql = "SELECT * FROM import_log WHERE jenis IN (%s, %s) AND tahun = %s ORDER BY id DESC LIMIT %s"
    return conn.execute(sql, (jenis, rekap, tahun, limit)).fetchall()
