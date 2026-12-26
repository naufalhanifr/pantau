"""PPU PN: baca sheet Gabungan, ringkasan Satker, filter peserta, lingkup akun, riwayat. Jalankan: .venv/bin/python -m tests.test_ppu_pn"""
from tests import pg  # noqa: F401  (database uji, sebelum backend)

from io import BytesIO

from openpyxl import Workbook

from backend.db import connect, init_db
from backend.services.ppu_pn import (
    available_months, detail, history, import_rows, month_from_filename, peserta_page, read_workbook, satker_summary, scope_params, spread, summary,
)

workbook = Workbook()
workbook.active.title = "SKPD"   # sheet lain diabaikan
sheet = workbook.create_sheet("Gabungan")
sheet.append(["SKPD", "Satker", "nokapst", "nmpst", "pisapst", "nomor_hp", "ketjnspeserta", "bulan_menunggak", "saldo", "alamat"])
sheet.append(["CONTOH", "SATKER", 9, "CONTOH", "P", None, "PNS", 1, 1])   # baris contoh template dilewati
sheet.append(["DINAS A", "SATKER A1", 1, "BUDI", "P", 812.0, "PPPK", 12, 1000, "JL RAHASIA"])
sheet.append(["DINAS A", "SATKER A1", 2, "SITI", "I", None, "PPPK", 5, 500])
sheet.append(["DINAS A", " SATKER  A2 ", 3, "ANDI", "A", None, "PNS DAERAH", 2, 200])   # spasi berlebih dirapikan
sheet.append(["DINAS B", "SATKER B1", 4, "RINA", "X", None, "PPPK", 0, None])           # kode tak dikenal: apa adanya
sheet.append([None] * 9)                                                                 # baris kosong di bawah data
buffer = BytesIO()
workbook.save(buffer)
buffer.seek(0)

rows = read_workbook(buffer)
# Kolom kontak yang tidak ada di file (email, ...) = None; alamat tidak dibaca.
assert [row[:9] for row in rows] == [
    ("DINAS A", "SATKER A1", "BUDI", "Peserta", "PPPK", 12, 1000, "1", "812"), ("DINAS A", "SATKER A1", "SITI", "Istri", "PPPK", 5, 500, "2", None),
    ("DINAS A", "SATKER A2", "ANDI", "Anak", "PNS DAERAH", 2, 200, "3", None), ("DINAS B", "SATKER B1", "RINA", "X", "PPPK", 0, 0, "4", None),
], rows
assert all(len(row) == 12 and row[9:] == (None, None, None) for row in rows)

init_db()
conn = connect()
assert month_from_filename("Data/PPU PN sd Oktober 2026.xlsx") == "Oktober"
assert month_from_filename("PPU_PN_Januari_sd_MARET.xlsx") == "Maret"
assert month_from_filename("Data Oktober/PPU PN.xlsx") is None   # hanya nama file, bukan foldernya
assert import_rows(conn, rows, "test", 2026, "Oktober") == {"written": 4, "deleted": 0}
assert import_rows(conn, rows, "test", 2026, "Oktober") == {"written": 4, "deleted": 4}   # import ulang mengganti, tidak menumpuk
# Bulan lain disimpan terpisah dan tidak bercampur; urutan bulan mengikuti kalender.
assert import_rows(conn, rows[:1], "test", 2026, "Februari") == {"written": 1, "deleted": 0}
assert import_rows(conn, rows[:2], "test", 2025, "Oktober") == {"written": 2, "deleted": 0}   # tahun lain terpisah
assert available_months(conn, 2026) == ["Februari", "Oktober"] and available_months(conn, 2025) == ["Oktober"]
assert satker_summary(conn, 2026, "Februari") == [{"skpd": "DINAS A", "satker": "SATKER A1", "peserta": 1, "tunggakan": 1000}]
assert satker_summary(conn, 2026, "Maret") == []
assert detail(conn, 2026, "Februari", "DINAS A", "")["peserta"] == 1
assert detail(conn, 2026, "Februari", "DINAS B", "") is None
assert [r["nama_peserta"] for r in peserta_page(conn, 2026, "Februari", "", "", "", 1, 10)["rows"]] == ["BUDI"]

assert satker_summary(conn, 2026, "Oktober") == [
    {"skpd": "DINAS A", "satker": "SATKER A1", "peserta": 2, "tunggakan": 1500}, {"skpd": "DINAS A", "satker": "SATKER A2", "peserta": 1, "tunggakan": 200},
    {"skpd": "DINAS B", "satker": "SATKER B1", "peserta": 1, "tunggakan": 0},
]
assert detail(conn, 2026, "Oktober", "DINAS A", "") == {
    "skpd": "DINAS A", "satker": "", "peserta": 3, "jumlah_satker": 2, "tunggakan": 1700,
    "per_jenis": [{"label": "PPPK", "peserta": 2, "tunggakan": 1500}, {"label": "PNS DAERAH", "peserta": 1, "tunggakan": 200}],
}
one_satker = detail(conn, 2026, "Oktober", "DINAS A", "SATKER A2")
assert (one_satker["peserta"], one_satker["jumlah_satker"], one_satker["tunggakan"]) == (1, 1, 200)
assert detail(conn, 2026, "Oktober", "DINAS A", "SATKER B1") is None   # Satker harus di bawah SKPD itu
assert detail(conn, 2026, "Oktober", "TIDAK ADA", "") is None
names = lambda **filters: [r["nama_peserta"] for r in peserta_page(conn, **{"tahun": 2026, "bulan": "Oktober", "skpd": "", "satker": "", "q": "", "page": 1, "size": 10, **filters})["rows"]]
assert names() == ["BUDI", "SITI", "ANDI", "RINA"]
assert names(skpd="DINAS A") == ["BUDI", "SITI", "ANDI"]
assert names(skpd="DINAS A", satker="SATKER A2") == ["ANDI"]
assert names(skpd="DINAS B", satker="SATKER A1") == []
assert names(q="ri") == ["RINA"]
assert names(sort="nama_peserta") == ["ANDI", "BUDI", "RINA", "SITI"]
assert names(sort="status", desc=True) == ["RINA", "BUDI", "SITI", "ANDI"]
from backend.services.ppu_pn import SORT_COLUMNS
for key in SORT_COLUMNS:
    for direction in (False, True):
        assert sorted(names(sort=key, desc=direction)) == ["ANDI", "BUDI", "RINA", "SITI"], (key, direction)   # setiap kunci urut jalan
assert names(sort="saldo; DROP TABLE ppu_pn") == ["BUDI", "SITI", "ANDI", "RINA"]   # di luar SORT_COLUMNS: tidak masuk SQL
# Halaman di luar jangkauan dikembalikan ke halaman terakhir.
last = peserta_page(conn, 2026, "Oktober", "", "", "", 9, 3)
assert (last["total"], last["page"]) == (4, 2) and [{k: v for k, v in r.items() if k != "id"} for r in last["rows"]] == [dict(bulan="Oktober", skpd="DINAS B", satker="SATKER B1", nama_peserta="RINA", status="X", jenis="PPPK", bulan_menunggak=0, saldo=0)]
assert "nokapst" not in last["rows"][0]
assert names(status="istri") == ["SITI"]

# Lingkup akun: SKPD melihat semua Satker-nya, Satker hanya dirinya; di luar lingkup = tidak ada.
skpd_a, satker_a2 = scope_params("DINAS A"), scope_params("DINAS A", "SATKER A2")
assert summary(conn, 2026, "Oktober", skpd_a) == {"rows": satker_summary(conn, 2026, "Oktober")[:2], "skpd_totals": {"DINAS A": 1700}, "total_tunggakan": 1700}
assert summary(conn, 2026, "Oktober")["skpd_totals"] == {"DINAS A": 1700, "DINAS B": 0}   # tanpa masking: semua di balik login
assert [r["satker"] for r in satker_summary(conn, 2026, "Oktober", satker_a2)] == ["SATKER A2"]
assert detail(conn, 2026, "Oktober", "DINAS B", "", skpd_a) is None
assert detail(conn, 2026, "Oktober", "DINAS A", "SATKER A1", satker_a2) is None
assert names(scope=satker_a2) == ["ANDI"] and names(scope=skpd_a, skpd="DINAS B") == []
# Sebaran lama menunggak: 1, 2, 3+ bulan; total termasuk bulan_menunggak 0; lingkup akun tetap berlaku.
assert spread(conn, 2026, "Oktober", "", "") == {"peserta": 4, "tunggakan": 1700, "rata_rata_bulan": 4.75, "rows": [
    {"urut": 1, "label": "1 bulan", "peserta": 0, "tunggakan": 0}, {"urut": 2, "label": "2 bulan", "peserta": 1, "tunggakan": 200},
    {"urut": 3, "label": "3 bulan atau lebih", "peserta": 2, "tunggakan": 1500}]}
assert (spread(conn, 2026, "Oktober", "", "", skpd_a)["peserta"], spread(conn, 2026, "Oktober", "", "", skpd_a)["rata_rata_bulan"]) == (3, 6.33)
assert spread(conn, 2026, "Oktober", "DINAS B", "", skpd_a)["peserta"] == 0 and spread(conn, 2026, "Oktober", "", "", satker_a2)["tunggakan"] == 200
assert spread(conn, 2026, "Maret", "", "")["rata_rata_bulan"] == 0

# Riwayat: semua bulan peserta itu di tahun yang sama (lewat nokapst), kontak dari bulan terakhir; di luar lingkup = None.
budi = next(r["id"] for r in peserta_page(conn, 2026, "Oktober", "", "", "BUDI", 1, 10)["rows"])
riwayat = history(conn, 2026, budi)
assert riwayat == {"peserta": {"nama_peserta": "BUDI", "status": "Peserta", "skpd": "DINAS A", "satker": "SATKER A1", "nomor_hp": "812", "email": None,
                               "nohp_mobjkn": None, "email_mobjkn": None},
                   "rows": [{"bulan": "Februari", "bulan_menunggak": 12, "saldo": 1000}, {"bulan": "Oktober", "bulan_menunggak": 12, "saldo": 1000}]}, riwayat
assert history(conn, 2026, budi, satker_a2) is None and history(conn, 2025, budi) is None
print("ok")
