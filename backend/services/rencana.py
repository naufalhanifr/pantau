"""Rencana Pemeriksaan: BU yang direncanakan diperiksa per Bulan Rencana, sebelum jenis dan tanggalnya pasti."""
import json
from datetime import date
from typing import Any

from ..config import MONTHS
from .aktivitas import BU_SOURCE
from .bu import l2_visible, l3_visible
from .normalize import like_pattern
from .records import monitoring_rows

KATEGORI = ("l2", "l3", "ppu_bu")
STATUS = ("belum", "draft", "dijadwalkan")
LABEL = {"l2": "BU L2", "l3": "BU L3", "ppu_bu": "PPU BU"}
# BU per kategori: satu baris per BU per bulan tagih; L3 satu daftar per tahun (tanpa bulan). BU ber-Lapse tidak muncul (L2 per bulan tagih;
# L3 bila Lapse sebelum akhir Bulan Rencana = %(akhir_bulan)s).
SOURCE = {
    "l2": f"SELECT x.kode_bu, x.bulan, x.nama_bu FROM bu_l2 x WHERE x.tahun = %(tahun)s AND {l2_visible('x')}",
    "l3": f"SELECT x.kode_bu, NULL::text AS bulan, x.nama_bu FROM bu_l3 x WHERE x.tahun = %(tahun)s AND {l3_visible('x', '%(akhir_bulan)s')}",
    "ppu_bu": "SELECT t.kode_bu, t.bulan, COALESCE(t.nama_bu, p.nama_bu) AS nama_bu FROM tagihan t JOIN perusahaan p ON p.kode_bu = t.kode_bu "
              "WHERE t.tahun = %(tahun)s",
}
# aktivitas_terakhir = elemen terakhir daftar aktivitas (urut tanggal, id), null bila belum ada.
# Status dari aktivitas.rencana_id: dijadwalkan = ada aktivitas dari rencana ini; draft = ada Jenis tapi belum ada aktivitas; selain itu belum.
# sisa_piutang per baris (null bila tidak ada datanya), tanpa penyaring Lapse: L2 = jumlah Sisa Piutang di bulan tagih rencana; L3 = Sisa Piutang BU di tahun itu;
# PPU BU = tagihan - pembayaran semua bulan tahun itu (sama dengan jumlah rincian di detail).
SISA = (
    "(SELECT CASE r.kategori "
    "WHEN 'l2' THEN (SELECT SUM(b.sisa_piutang)::bigint FROM bu_l2 b WHERE b.tahun = r.tahun AND b.kode_bu = r.kode_bu AND b.bulan = ANY(r.bulan_tagih)) "
    "WHEN 'l3' THEN (SELECT b.sisa_piutang FROM bu_l3 b WHERE b.tahun = r.tahun AND b.kode_bu = r.kode_bu) "
    "ELSE (SELECT CASE WHEN t.n IS NULL AND p.n IS NULL THEN NULL ELSE COALESCE(t.n, 0) - COALESCE(p.n, 0) END FROM "
    "(SELECT SUM(nominal)::bigint AS n FROM tagihan WHERE tahun = r.tahun AND kode_bu = r.kode_bu) t, "
    "(SELECT SUM(nominal)::bigint AS n FROM pembayaran WHERE tahun = r.tahun AND kode_bu = r.kode_bu) p) END)"
)
ROWS = (
    "SELECT * FROM (SELECT r.id, r.tahun, r.bulan, r.kode_bu, r.nama_bu, r.kategori, r.bulan_tagih, r.jenis, r.tanggal, r.jam_mulai, r.jam_selesai, "
    f"{SISA} AS sisa_piutang, "
    "COALESCE(l.items, '[]'::jsonb) AS aktivitas, l.items -> -1 AS aktivitas_terakhir, CASE WHEN l.items IS NOT NULL THEN 'dijadwalkan' WHEN r.jenis IS NOT NULL THEN 'draft' ELSE 'belum' END AS status "
    "FROM rencana r LEFT JOIN LATERAL (SELECT jsonb_agg(jsonb_build_object('id', a.id, 'jenis', a.jenis, 'tanggal', a.tanggal, "
    "'jam_mulai', a.jam_mulai, 'jam_selesai', a.jam_selesai) ORDER BY a.tanggal, a.id) AS items FROM aktivitas a WHERE a.rencana_id = r.id) l ON TRUE) x "
    "WHERE {where} ORDER BY LOWER(x.nama_bu), x.kode_bu"
)


def rows(conn: Any, where: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    return conn.execute(ROWS.format(where=where), params).fetchall()


def listing(conn: Any, tahun: int, bulan: str, q: str, kategori: str, status: str) -> list[dict[str, Any]]:
    return rows(conn, "x.tahun = %(tahun)s AND x.bulan = %(bulan)s AND (%(q)s = '' OR x.nama_bu ILIKE %(like)s ESCAPE '\\' OR x.kode_bu ILIKE %(like)s ESCAPE '\\') "
                      "AND (%(kategori)s = '' OR x.kategori = %(kategori)s) AND (%(status)s = '' OR x.status = %(status)s)",
                {"tahun": tahun, "bulan": bulan, "q": q, "like": like_pattern(q), "kategori": kategori, "status": status})


def month_end(tahun: int, bulan: str) -> date:
    """Awal bulan sesudah Bulan Rencana: batas Lapse yang menyembunyikan BU L3."""
    index = MONTHS.index(bulan) + 1
    return date(tahun + (index == 12), index % 12 + 1, 1)


def candidates(conn: Any, tahun: int, bulan: str, kategori: str, dari: str, sampai: str) -> list[dict[str, Any]]:
    """Semua BU unik kategori itu yang punya data di rentang bulan tagih (L3: seluruh daftar tahun itu), plus tanda sudah di rencana bulan itu."""
    return conn.execute(
        "SELECT * FROM (SELECT s.kode_bu, (ARRAY_AGG(s.nama_bu ORDER BY s.i DESC NULLS LAST))[1] AS nama_bu, "
        "COALESCE(ARRAY_AGG(s.bulan ORDER BY s.i) FILTER (WHERE s.bulan IS NOT NULL), '{}') AS bulan_tagih, "
        "EXISTS (SELECT 1 FROM rencana r WHERE r.tahun = %(tahun)s AND r.bulan = %(bulan)s AND r.kode_bu = s.kode_bu) AS sudah "
        f"FROM (SELECT x.*, array_position(%(months)s::text[], x.bulan) AS i FROM ({SOURCE[kategori]}) x) s "
        "WHERE %(kategori)s = 'l3' OR s.i BETWEEN array_position(%(months)s::text[], %(dari)s) AND array_position(%(months)s::text[], %(sampai)s) "
        "GROUP BY s.kode_bu) c ORDER BY LOWER(c.nama_bu), c.kode_bu",
        {"tahun": tahun, "bulan": bulan, "kategori": kategori, "dari": dari, "sampai": sampai, "months": list(MONTHS),
         "akhir_bulan": month_end(tahun, bulan)}).fetchall()


def source_names(conn: Any, tahun: int, bulan: str, kategori: str, kodes: list[str]) -> dict[str, tuple[str, set[str]]]:
    """kode_bu -> (nama terbaru, bulan tagih yang ada datanya) untuk BU kategori itu; BU yang tidak ada tidak muncul."""
    found: dict[str, tuple[str, set[str]]] = {}
    for row in conn.execute(f"SELECT s.kode_bu, s.bulan, s.nama_bu FROM ({SOURCE[kategori]}) s WHERE s.kode_bu = ANY(%(kodes)s) "
                            "ORDER BY array_position(%(months)s::text[], s.bulan) NULLS FIRST", {"tahun": tahun, "kodes": kodes, "months": list(MONTHS), "akhir_bulan": month_end(tahun, bulan)}):
        months = found.get(row["kode_bu"], ("", set()))[1]
        found[row["kode_bu"]] = (row["nama_bu"], months | ({row["bulan"]} if row["bulan"] else set()))   # nama dari bulan terakhir
    return found


def add(conn: Any, user: dict, tahun: int, bulan: str, kategori: str, items: list[tuple[str, str, list[str]]]) -> list[dict[str, Any]]:
    """Tambah BU (kode, nama, bulan tagih) ke rencana; yang sudah ada dilewati. Mengembalikan baris yang benar-benar ditambah."""
    added = conn.execute(
        "INSERT INTO rencana (tahun, bulan, kode_bu, nama_bu, kategori, bulan_tagih) SELECT %(tahun)s, %(bulan)s, t.kode, t.nama, %(kategori)s, "
        "COALESCE(string_to_array(NULLIF(t.months, ''), ','), '{}') FROM unnest(%(kodes)s::text[], %(names)s::text[], %(months)s::text[]) AS t(kode, nama, months) "
        "ON CONFLICT (tahun, bulan, kode_bu) DO NOTHING RETURNING id, kode_bu",
        {"tahun": tahun, "bulan": bulan, "kategori": kategori, "kodes": [i[0] for i in items], "names": [i[1] for i in items],
         "months": [",".join(i[2]) for i in items]}).fetchall()
    log(conn, user, "tambah", [(r["id"], r["kode_bu"], {"tahun": tahun, "bulan": bulan, "kategori": kategori}) for r in added])
    return added


def log(conn: Any, user: dict, aksi: str, entries: list[tuple[int, str, dict]], objek: str = "rencana") -> None:
    """Catatan perubahan, satu baris per objek, dalam satu perintah."""
    if entries:
        conn.execute(
            "INSERT INTO audit_log (user_id, username, aksi, objek, objek_id, kode_bu, data) SELECT %s, %s, %s, %s, t.id, t.kode_bu, t.data::jsonb "
            "FROM unnest(%s::bigint[], %s::text[], %s::text[]) AS t(id, kode_bu, data)",
            (user["id"], user["username"], aksi, objek, [e[0] for e in entries], [e[1] for e in entries],
             [json.dumps({k: str(v) if isinstance(v, date) else v for k, v in e[2].items()}) for e in entries]))


def lock(conn: Any, ids: list[int]) -> dict[int, dict[str, Any]]:
    """Kunci baris rencana (urut id, agar dua permintaan serentak tidak saling tunggu melingkar)."""
    return {r["id"]: r for r in conn.execute("SELECT * FROM rencana WHERE id = ANY(%s) ORDER BY id FOR UPDATE", (ids,)).fetchall()}


def unnamed(conn: Any, ids: list[int]) -> list[dict[str, Any]]:
    """Rencana yang BU-nya sudah tidak ada di daftar L2, L3, atau Tagihan PPU BU: aktivitasnya tidak bisa dibuat."""
    return conn.execute(f"SELECT r.id, r.kode_bu, r.nama_bu FROM rencana r WHERE r.id = ANY(%(ids)s) AND NOT EXISTS "
                        f"(SELECT 1 FROM ({BU_SOURCE}) s WHERE s.kode_bu = r.kode_bu) ORDER BY r.id", {"ids": ids, "tahun": None}).fetchall()


def schedule(conn: Any, user: dict, ids: list[int], jenis: str, tanggal: date, jam_mulai: str | None, jam_selesai: str | None) -> list[dict[str, Any]]:
    """Satu aktivitas per rencana (hasil kosong, tertaut rencana_id), lalu isian draft rencana dikosongkan."""
    made = conn.execute(
        "INSERT INTO aktivitas (jenis, kode_bu, nama_bu, tanggal, jam_mulai, jam_selesai, hasil, catatan, rencana_id) "
        f"SELECT %(jenis)s, r.kode_bu, n.nama_bu, %(tanggal)s, %(jam_mulai)s, %(jam_selesai)s, NULL, '', r.id FROM rencana r JOIN LATERAL "
        f"(SELECT s.nama_bu FROM ({BU_SOURCE}) s WHERE s.kode_bu = r.kode_bu ORDER BY s.asal, s.tahun DESC LIMIT 1) n ON TRUE "
        "WHERE r.id = ANY(%(ids)s) ORDER BY r.id RETURNING id, kode_bu, rencana_id",
        {"jenis": jenis, "tanggal": tanggal, "jam_mulai": jam_mulai, "jam_selesai": jam_selesai, "ids": ids, "tahun": None}).fetchall()
    conn.execute("UPDATE rencana SET jenis = NULL, tanggal = NULL, jam_mulai = NULL, jam_selesai = NULL WHERE id = ANY(%s)", (ids,))
    log(conn, user, "tambah", [(r["id"], r["kode_bu"], {"jenis": jenis, "tanggal": tanggal, "jam_mulai": jam_mulai, "jam_selesai": jam_selesai,
                                                      "rencana_id": r["rencana_id"]}) for r in made], "aktivitas")
    return made


def duplicates(conn: Any, ids: list[int], jenis: str, tanggal: date, jam_mulai: str | None, jam_selesai: str | None) -> list[dict[str, Any]]:
    """Rencana yang sudah punya aktivitas dengan Jenis, Tanggal, dan Jam yang sama: Periksa yang terulang (klik ganda, permintaan serentak)
    tidak boleh membuat duplikat. Dipanggil setelah lock(): permintaan yang menunggu kunci melihat aktivitas yang baru di-commit."""
    return conn.execute(
        "SELECT r.id, r.kode_bu, r.nama_bu FROM rencana r WHERE r.id = ANY(%(ids)s) AND EXISTS (SELECT 1 FROM aktivitas a WHERE a.rencana_id = r.id "
        "AND a.jenis = %(jenis)s AND a.tanggal = %(tanggal)s AND a.jam_mulai IS NOT DISTINCT FROM %(jam_mulai)s AND a.jam_selesai IS NOT DISTINCT FROM %(jam_selesai)s) "
        "ORDER BY r.id", {"ids": ids, "jenis": jenis, "tanggal": tanggal, "jam_mulai": jam_mulai, "jam_selesai": jam_selesai}).fetchall()


def activity(conn: Any, row_id: int, aktivitas_id: int | None) -> dict[str, Any] | None:
    """Aktivitas milik rencana ini: yang dipilih (aktivitas_id), atau yang terakhir (tanggal lalu id). None bila tidak ada atau bukan milik rencana ini."""
    return conn.execute("SELECT id, jenis, kode_bu FROM aktivitas WHERE rencana_id = %(rencana)s AND (%(id)s::bigint IS NULL OR id = %(id)s) "
                        "ORDER BY tanggal DESC, id DESC LIMIT 1", {"rencana": row_id, "id": aktivitas_id}).fetchone()


def update_activity(conn: Any, user: dict, target: dict[str, Any], tanggal: date, jam_mulai: str | None, jam_selesai: str | None) -> None:
    """Ubah Tanggal/Jam aktivitas yang dibuat dari rencana (Jenis, Hasil, Catatan tidak diubah); tercatat sebagai ubah aktivitas."""
    conn.execute("UPDATE aktivitas SET tanggal = %s, jam_mulai = %s, jam_selesai = %s WHERE id = %s", (tanggal, jam_mulai, jam_selesai, target["id"]))
    log(conn, user, "ubah", [(target["id"], target["kode_bu"], {"jenis": target["jenis"], "tanggal": tanggal, "jam_mulai": jam_mulai, "jam_selesai": jam_selesai})], "aktivitas")


def detail(conn: Any, row: dict[str, Any]) -> dict[str, Any]:
    """Lihat: rincian BU sesuai kategorinya (L2: baris bulan tagih rencana ini; L3: baris tahun itu; PPU BU: tagihan/pembayaran per bulan)."""
    tahun, kode, kategori = row["tahun"], row["kode_bu"], row["kategori"]
    if kategori == "l2":
        rincian = conn.execute("SELECT bulan, jml_bulan_menunggak, total_piutang, jumlah_bayar, sisa_piutang, tanggal_bayar, status FROM bu_l2 "
                               "WHERE tahun = %s AND kode_bu = %s AND (cardinality(%s::text[]) = 0 OR bulan = ANY(%s)) "
                               "ORDER BY array_position(%s::text[], bulan)", (tahun, kode, row["bulan_tagih"], row["bulan_tagih"], list(MONTHS))).fetchall()
    elif kategori == "l3":
        rincian = conn.execute("SELECT jml_bulan_menunggak, nilai_piutang, piutang_terbayar, sisa_piutang, status_kepatuhan, tanggal_terakhir_bayar, kondisi_bu "
                               "FROM bu_l3 WHERE tahun = %s AND kode_bu = %s", (tahun, kode)).fetchall()
    else:
        rincian = monitoring_rows(conn, tahun, kode)
    history = conn.execute("SELECT id, jenis, tanggal, jam_mulai, jam_selesai, hasil, catatan, rencana_id FROM aktivitas WHERE kode_bu = %s "
                           "ORDER BY tanggal DESC, id DESC", (kode,)).fetchall()
    return {"row": row, "rincian": {"kategori": kategori, "rows": rincian}, "aktivitas": history}
