"""Aktivitas BU (Pemeriksaan Lapangan, Pemeriksaan Kantor, SKK, Lapse): diisi manual lewat form, menempel ke Kode BU."""
import re
from datetime import date, datetime
from typing import Any

from ..config import MONTHS
from ..db import WIB
from .bu import kategori_sql, l2_visible, l3_end, l3_visible
from .normalize import like_pattern
from .surat import NOMOR_SQL, active_numbers

JENIS = ("lapangan", "kantor", "skk", "lapse")
# Isian hasil per jenis: Ditemukan (lapangan) atau Kehadiran (kantor, skk); None = "Belum diisi".
HASIL = {"lapangan": ("Ditemukan", "Tidak ditemukan"), "kantor": ("Hadir", "Tidak hadir"), "skk": ("Hadir", "Tidak hadir"), "lapse": ()}
JAM = re.compile(r"([01]\d|2[0-3]):(00|30)")
# Surat Riktor/Riklap aktif milik aktivitas ini (modal Lihat rincian: Unduh surat).
SURAT_SQL = (f"(SELECT jsonb_build_object('id', s.id, 'nomor', {NOMOR_SQL}, 'tanggal_surat', s.tanggal_surat) FROM surat s "
             "WHERE s.aktivitas_id = a.id AND s.dibatalkan_at IS NULL) AS surat")
# Lapangan/Kantor dikelompokkan per BU; SKK dan Lapse satu baris per kegiatan.
GROUPED = ("lapangan", "kantor")
SORT = {"tanggal": "tanggal", "kode_bu": "kode_bu", "nama_bu": "LOWER(nama_bu)", "jumlah": "jumlah", "hasil": "hasil"}


def today() -> date:
    return datetime.now(WIB).date()


def _rows_sql(where: str) -> str:
    """Baris aktivitas satu jenis di satu tahun, dengan Semester N (urutan kegiatan BU itu di tahun itu) dan kategori."""
    return (
        "WITH a AS (SELECT a.*, CASE WHEN a.jenis = 'skk' THEN ROW_NUMBER() OVER (PARTITION BY a.kode_bu ORDER BY a.tanggal, a.id) END AS semester "
        "FROM aktivitas a WHERE a.jenis = %(jenis)s AND a.tanggal >= make_date(%(tahun)s, 1, 1) AND a.tanggal < make_date(%(tahun)s + 1, 1, 1)) "
        f"SELECT a.id, a.jenis, a.kode_bu, a.nama_bu, {kategori_sql('a.kode_bu')}, a.tanggal, a.jam_mulai, a.jam_selesai, a.hasil, a.catatan, "
        f"a.semester, (a.jenis <> 'lapse' AND a.hasil IS NULL AND a.tanggal < %(today)s) AS perlu_diisi, {SURAT_SQL} FROM a WHERE {where}"
    )


# Filter hasil (hasil_terakhir per BU untuk Lapangan/Kantor, hasil per kegiatan untuk SKK); belum = hasil belum diisi.
HASIL_FILTER = {"ya": "Ditemukan", "tidak": "Tidak ditemukan", "hadir": "Hadir", "tidak_hadir": "Tidak hadir", "belum": None}


def surat_errors(conn: Any, current: dict[int, dict], proposed: dict[int, dict]) -> list[str]:
    """current/proposed: id -> {kode_bu, tanggal, jam_mulai, jam_selesai}. Aktivitas yang suratnya masih aktif tidak boleh pindah BU, tanggal,
    atau jam (isi surat sudah memuatnya); hasil dan catatan tetap boleh. Pesan sama dengan Hapus: batalkan suratnya dulu."""
    moved = [i for i, row in current.items() if any(row[f] != proposed[i][f] for f in ("kode_bu", "tanggal", "jam_mulai", "jam_selesai"))]
    active = active_numbers(conn, moved) if moved else {}
    return [f"Aktivitas {i}: batalkan dulu surat {active[i]} sebelum mengubah BU, tanggal, atau jam." for i in moved if i in active]


def month_page(conn: Any, jenis: str, tahun: int, bulan_index: int, q: str, sort: str, desc: bool, page: int, size: int,
               kategori: str = "", hasil: str = "") -> dict[str, Any]:
    """bulan_index 1-12 = satu bulan; 0 = semua bulan di tahun itu (Lapangan/Kantor dikelompokkan per BU di seluruh tahun)."""
    params = {"jenis": jenis, "tahun": tahun, "today": today(), "mulai": date(tahun, bulan_index or 1, 1),
              "akhir": date(tahun + 1, 1, 1) if bulan_index in (0, 12) else date(tahun, bulan_index + 1, 1),
              "q": q, "like": like_pattern(q), "kategori": kategori, "hasil_on": bool(hasil), "hasil": HASIL_FILTER.get(hasil)}
    rows = _rows_sql("a.tanggal >= %(mulai)s AND a.tanggal < %(akhir)s "
                     "AND (%(q)s = '' OR a.nama_bu ILIKE %(like)s ESCAPE '\\' OR a.kode_bu ILIKE %(like)s ESCAPE '\\')")
    # Kategori: L2/L3 = BU di daftar itu (boleh juga di daftar lain); Lainnya = tidak di keduanya.
    rows = (f"SELECT * FROM ({rows}) k WHERE %(kategori)s = '' OR %(kategori)s = ANY(k.kategori) "
            "OR (%(kategori)s = 'Lainnya' AND cardinality(k.kategori) = 0)")
    if jenis in GROUPED:
        source = (f"SELECT r.kode_bu, MIN(r.nama_bu) AS nama_bu, r.kategori, COUNT(*) AS jumlah, MAX(r.tanggal) AS tanggal_terakhir, "
                  "(ARRAY_AGG(r.hasil ORDER BY r.tanggal DESC, r.id DESC))[1] AS hasil_terakhir, "   # hasil aktivitas terbaru (tanggal lalu id), sama urutan dengan tanggal_terakhir
                  "(ARRAY_AGG(r.id ORDER BY r.tanggal DESC, r.id DESC))[1] AS aktivitas_terakhir_id, "
                  f"BOOL_OR(r.perlu_diisi) AS perlu_diisi, MAX(r.tanggal) AS tanggal FROM ({rows}) r GROUP BY r.kode_bu, r.kategori")
        tie, hasil_column = "kode_bu", "hasil_terakhir"
    else:
        source, tie, hasil_column = rows, "id", "hasil"
    source = f"SELECT * FROM ({source}) h WHERE NOT %(hasil_on)s OR h.{hasil_column} IS NOT DISTINCT FROM %(hasil)s::text"
    column = SORT.get(sort if sort != "jumlah" or jenis in GROUPED else "tanggal", "tanggal")
    if column == "hasil" and jenis in GROUPED:
        column = "hasil_terakhir"
    total = conn.execute(f"SELECT COUNT(*) AS n FROM ({source}) s", params).fetchone()["n"]
    page = min(max(1, page), max(1, -(-total // size)))
    found = conn.execute(
        f"SELECT * FROM ({source}) s ORDER BY {column} {'DESC' if desc else 'ASC'} NULLS LAST, {tie} DESC LIMIT %(limit)s OFFSET %(offset)s",
        {**params, "limit": size, "offset": (page - 1) * size},
    ).fetchall()
    if jenis in GROUPED:
        for row in found:
            row.pop("tanggal")
    return {"total": total, "page": page, "rows": found}


def data_months(conn: Any, tahun: int) -> list[str]:
    """Bulan di tahun itu yang punya aktivitas atau Rencana Pemeriksaan, urut kalender (pilihan filter Monitoring Aktivitas)."""
    found = {r["m"] for r in conn.execute(
        "SELECT DISTINCT EXTRACT(MONTH FROM tanggal)::int AS m FROM aktivitas WHERE tanggal >= make_date(%(tahun)s, 1, 1) AND tanggal < make_date(%(tahun)s + 1, 1, 1) "
        "UNION SELECT array_position(%(months)s::text[], bulan) FROM rencana WHERE tahun = %(tahun)s", {"tahun": tahun, "months": list(MONTHS)})}
    return [bulan for i, bulan in enumerate(MONTHS, start=1) if i in found]


def monitoring(conn: Any, tahun: int, first: int, last: int) -> dict[str, Any]:
    """Monitoring Aktivitas bulan first..last (1-12): jumlah aktivitas per jenis dan per bulan, hasil pemeriksaan, dan Rencana vs realisasi.
    Dihitung per aktivitas dari semua aktivitas (penyaring Lapse BU L2/L3 tidak berlaku)."""
    mulai, akhir = date(tahun, first, 1), date(tahun + 1, 1, 1) if last == 12 else date(tahun, last + 1, 1)
    per_bulan = {i: {"bulan": MONTHS[i - 1], **dict.fromkeys(JENIS, 0)} for i in range(first, last + 1)}
    hasil = {"lapangan": {"ya": 0, "tidak": 0}, "kantor": {"hadir": 0, "tidak_hadir": 0}}
    for r in conn.execute(
            "SELECT EXTRACT(MONTH FROM tanggal)::int AS m, jenis, hasil, COUNT(*) AS n FROM aktivitas WHERE tanggal >= %s AND tanggal < %s GROUP BY 1, 2, 3", (mulai, akhir)):
        per_bulan[r["m"]][r["jenis"]] += r["n"]
        key = {"Ditemukan": "ya", "Tidak ditemukan": "tidak", "Hadir": "hadir", "Tidak hadir": "tidak_hadir"}.get(r["hasil"])
        if r["jenis"] in hasil and key in hasil[r["jenis"]]:
            hasil[r["jenis"]][key] += r["n"]
    per_jenis = {jenis: sum(month[jenis] for month in per_bulan.values()) for jenis in JENIS}
    for jenis in hasil:   # belum diisi = sisanya, jadi jumlah ketiganya selalu sama dengan jumlah aktivitas jenis itu
        hasil[jenis]["belum"] = per_jenis[jenis] - sum(hasil[jenis].values())
    plan = conn.execute(
        "SELECT COUNT(*) AS total, COUNT(*) FILTER (WHERE EXISTS (SELECT 1 FROM aktivitas a WHERE a.rencana_id = r.id)) AS sudah FROM rencana r "
        "WHERE r.tahun = %s AND array_position(%s::text[], r.bulan) BETWEEN %s AND %s", (tahun, list(MONTHS), first, last)).fetchone()
    return {"per_jenis": per_jenis, "per_bulan": list(per_bulan.values()), "hasil": hasil,
            "rencana": {"total": plan["total"], "sudah": plan["sudah"], "belum": plan["total"] - plan["sudah"]}}


def history(conn: Any, kode_bu: str) -> list[dict[str, Any]]:
    """Semua aktivitas satu BU (semua jenis dan tahun), terbaru dulu, untuk Riwayat Pemeriksaan di modal Detail BU. Semester = urutan SKK BU itu di tahunnya."""
    return conn.execute(
        "SELECT a.id, a.jenis, a.kode_bu, a.nama_bu, a.tanggal, a.jam_mulai, a.jam_selesai, a.hasil, a.catatan, a.rencana_id, "
        "CASE WHEN a.jenis = 'skk' THEN ROW_NUMBER() OVER (PARTITION BY a.kode_bu, a.jenis, EXTRACT(YEAR FROM a.tanggal) ORDER BY a.tanggal, a.id) END AS semester, "
        f"(a.jenis <> 'lapse' AND a.hasil IS NULL AND a.tanggal < %(today)s) AS perlu_diisi, {SURAT_SQL} FROM aktivitas a WHERE a.kode_bu = %(kode)s "
        "ORDER BY a.tanggal DESC, a.id DESC", {"kode": kode_bu, "today": today()}).fetchall()


def detail(conn: Any, jenis: str, kode_bu: str, tahun: int) -> list[dict[str, Any]]:
    """Semua aktivitas jenis itu untuk satu BU di satu tahun (modal Lihat), terbaru dulu."""
    return conn.execute(_rows_sql("a.kode_bu = %(kode_bu)s") + " ORDER BY a.tanggal DESC, a.id DESC",
                        {"jenis": jenis, "tahun": tahun, "kode_bu": kode_bu, "today": today()}).fetchall()


def one(conn: Any, row_id: int) -> dict[str, Any] | None:
    found = conn.execute("SELECT jenis, EXTRACT(YEAR FROM tanggal)::int AS tahun FROM aktivitas WHERE id = %s", (row_id,)).fetchone()
    if not found:
        return None
    return conn.execute(_rows_sql("a.id = %(id)s"), {**found, "id": row_id, "today": today()}).fetchone()


def of_bu(conn: Any, kode_bu: str, mulai: date, akhir: date, jenis: str, tahun: int) -> list[dict[str, Any]]:
    """Riwayat aktivitas semua jenis untuk satu BU di periode (modal Lihat di BU L2/L3)."""
    rows = []
    for item in (JENIS if not jenis else (jenis,)):
        rows += conn.execute(_rows_sql("a.kode_bu = %(kode_bu)s AND a.tanggal >= %(mulai)s AND a.tanggal < %(akhir)s"),
                             {"jenis": item, "tahun": tahun, "kode_bu": kode_bu, "mulai": mulai, "akhir": akhir, "today": today()}).fetchall()
    return sorted(rows, key=lambda row: (row["tanggal"], row["id"]), reverse=True)


# Semua BU yang bisa dipilih di form: daftar L2, L3, dan data Tagihan PPU BU. tahun NULL = tahun mana pun.
BU_SOURCE = (
    "SELECT kode_bu, nama_bu, 1 AS asal, tahun FROM bu_l2 WHERE %(tahun)s::int IS NULL OR tahun = %(tahun)s "
    "UNION ALL SELECT kode_bu, nama_bu, 2, tahun FROM bu_l3 WHERE %(tahun)s::int IS NULL OR tahun = %(tahun)s "
    "UNION ALL SELECT kode_bu, nama_bu, 3, 0 FROM perusahaan"
)


def bu_options(conn: Any, tahun: int, q: str) -> list[dict[str, Any]]:
    return conn.execute(
        f"SELECT b.kode_bu, b.nama_bu, {kategori_sql('b.kode_bu')} FROM (SELECT DISTINCT ON (kode_bu) kode_bu, nama_bu FROM ({BU_SOURCE}) s "
        "WHERE %(q)s = '' OR nama_bu ILIKE %(like)s ESCAPE '\\' OR kode_bu ILIKE %(like)s ESCAPE '\\' ORDER BY kode_bu, asal, tahun DESC) b "
        "ORDER BY LOWER(b.nama_bu), b.kode_bu LIMIT 50",
        {"tahun": tahun, "q": q, "like": like_pattern(q)},
    ).fetchall()


# Form Tambah/Ubah: Kategori BU dan Bulan Tagih hanya menyaring pilihan BU, tidak disimpan di aktivitas.
# BU per kategori: l2 = bu_l2 di bulan itu, l3 = bu_l3 tahun itu (tanpa bulan), ppu_bu = tagihan di bulan itu.
FORM_BU = {
    "l2": f"SELECT x.kode_bu, x.nama_bu FROM bu_l2 x WHERE x.tahun = %(tahun)s AND x.bulan = %(bulan)s AND {l2_visible('x')}",
    "l3": f"SELECT x.kode_bu, x.nama_bu FROM bu_l3 x WHERE x.tahun = %(tahun)s AND {l3_visible('x', '%(akhir)s')}",
    "ppu_bu": "SELECT t.kode_bu, COALESCE(t.nama_bu, p.nama_bu) AS nama_bu FROM tagihan t JOIN perusahaan p ON p.kode_bu = t.kode_bu "
              "WHERE t.tahun = %(tahun)s AND t.bulan = %(bulan)s",
}
FORM_MONTH_TABLE = {"l2": "bu_l2", "ppu_bu": "tagihan"}
FORM_MONTH_VISIBLE = {"l2": l2_visible("x"), "ppu_bu": "TRUE"}   # BU L2 yang sudah di-Lapse tidak menghitung bulan Lapse dan sesudahnya


def form_months(conn: Any, tahun: int, kategori: str) -> list[str]:
    """Bulan yang punya data kategori itu di tahun itu, urut kalender. L3 tidak punya bulan."""
    if kategori not in FORM_MONTH_TABLE:
        return []
    return [r["bulan"] for r in conn.execute(
        f"SELECT x.bulan FROM {FORM_MONTH_TABLE[kategori]} x WHERE x.tahun = %s AND {FORM_MONTH_VISIBLE[kategori]} GROUP BY x.bulan "
        "ORDER BY array_position(%s::text[], x.bulan)", (tahun, MONTHS)).fetchall()]


def form_bu(conn: Any, tahun: int, kategori: str, bulan: str, q: str) -> list[dict[str, Any]]:
    """Semua BU kategori (dan bulan) itu, tanpa batas jumlah: dropdown form harus lengkap."""
    return conn.execute(
        f"SELECT b.kode_bu, b.nama_bu, {kategori_sql('b.kode_bu')} FROM ({FORM_BU[kategori]}) b "
        "WHERE %(q)s = '' OR b.nama_bu ILIKE %(like)s ESCAPE '\\' OR b.kode_bu ILIKE %(like)s ESCAPE '\\' ORDER BY LOWER(b.nama_bu), b.kode_bu",
        {"tahun": tahun, "bulan": bulan, "q": q, "like": like_pattern(q), "akhir": l3_end(tahun, today())},
    ).fetchall()


def bu_origin(conn: Any, tahun: int, kode_bu: str) -> dict[str, str | None]:
    """Prefill Ubah: kategori pertama (L2, L3, PPU BU) yang punya BU itu di tahun itu, dan bulan terbarunya (L3: tanpa bulan)."""
    for kategori in ("l2", "l3", "ppu_bu"):
        if kategori == "l3":
            if conn.execute("SELECT 1 FROM bu_l3 WHERE tahun = %s AND kode_bu = %s LIMIT 1", (tahun, kode_bu)).fetchone():
                return {"kategori": "l3", "bulan": None}
            continue
        found = conn.execute(f"SELECT bulan FROM {FORM_MONTH_TABLE[kategori]} WHERE tahun = %s AND kode_bu = %s "
                             "ORDER BY array_position(%s::text[], bulan) DESC LIMIT 1", (tahun, kode_bu, MONTHS)).fetchone()
        if found:
            return {"kategori": kategori, "bulan": found["bulan"]}
    return {"kategori": None, "bulan": None}


def bu_name(conn: Any, kode_bu: str) -> str | None:
    row = conn.execute(f"SELECT nama_bu FROM ({BU_SOURCE}) s WHERE kode_bu = %(kode)s ORDER BY asal, tahun DESC LIMIT 1",
                       {"tahun": None, "kode": kode_bu}).fetchone()
    return row and row["nama_bu"]


def problems(jenis: str, hasil: str | None, jam_mulai: str | None, jam_selesai: str | None) -> list[str]:
    """Aturan isian form per jenis."""
    errors = []
    if hasil is not None and hasil not in HASIL[jenis]:
        errors.append(f"Isian hasil untuk {jenis} harus salah satu: {', '.join(HASIL[jenis]) or 'kosong'}.")
    if jenis == "kantor":
        if not (jam_mulai and jam_selesai and JAM.fullmatch(jam_mulai) and JAM.fullmatch(jam_selesai)):
            errors.append("Jam mulai dan Jam selesai wajib, per 30 menit (mis. 09:00, 09:30).")
        elif jam_selesai <= jam_mulai:
            errors.append("Jam selesai harus setelah Jam mulai.")
    elif jam_mulai or jam_selesai:
        errors.append("Jam hanya untuk Pemeriksaan Kantor.")
    return errors
