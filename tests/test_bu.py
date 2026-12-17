"""BU L2/L3 dan Aktivitas lewat HTTP: upload, Ubah/Hapus BU, monitoring, Semester N, hak. Jalankan: .venv/bin/python -m tests.test_bu
Data karangan; butuh pg_dump (backup sebelum simpan upload)."""
from tests import pg  # noqa: F401  (database uji, sebelum backend)

import os
import tempfile
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path

os.environ.update(PANTAU_BACKUP_DIR=str(Path(tempfile.mkdtemp()) / "backup"), PANTAU_SECRET_KEY="kunci-uji")

from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from backend.auth import hash_password
from backend.services.backup import BACKUP_DIR
from backend.db import connect, init_db
from backend.main import app

L2_HEADER = ["Kode Entitas", "Nama BU", "Periode Awal Menunggak", "Jml Bulan Menunggak", "Total Piutang", "Jumlah Bayar", "Sisa Piutang",
             "Tanggal Bayar", "Status", "Januari", "_Rekap"]
# Format L3 pemilik: header dua baris; Status Kepatuhan dan Kondisi Badan Usaha masing-masing dua kolom centang.
L3_HEAD1 = ["Kode Entitas", "Badan Usaha", "Jumlah Bulan Menunggak", "Nilai Piutang TMT 31 Desember 2025", "Nominal Piutang Terbayarkan",
            "Tanggal Terakhir Bayar", "Sisa Piutang", "Status Kepatuhan", None, "Kondisi Badan Usaha", None, "Petugas"]
L3_HEAD2 = [None] * 7 + ["Dalam Pemantauan (√)", "Selesai (√)", "Ditemukan ", "Tidak Ditemukan"]


def xlsx3(rows, head1=L3_HEAD1, head2=L3_HEAD2, name="L3 Baru.xlsx"):
    """File L3: judul, header dua baris, baris data [kode, nama, bln, nilai, bayar, tgl, sisa, DP, Selesai, Ditemukan, Tidak]; plus Sheet1 tanpa header."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Desember 2026"
    sheet.append(head1)
    sheet.append(head2)
    for row in rows:
        sheet.append(row)
    workbook.create_sheet("Sheet1").append(["catatan lain", 1, 2])
    buffer = BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    return {"file": (name, buffer, "application/octet-stream")}


def xlsx(header, rows, title_rows=2, name="L2 Baru.xlsx"):
    workbook = Workbook()
    sheet = workbook.active
    for _ in range(title_rows):   # judul laporan di atas header
        sheet.append(["DAFTAR BU MENUNGGAK"])
    sheet.append([f"  {h.upper()} " for h in header])   # beda huruf/spasi tetap dikenali
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    return {"file": (name, buffer, "application/octet-stream")}


def make_user(username, jenis="pegawai", hak=()):
    with connect() as conn:
        conn.execute("INSERT INTO users (username, jenis, hak, password_hash, must_change_password) VALUES (%s, %s, %s, %s, FALSE)",
                     (username, jenis, list(hak), hash_password("sandi-uji-1")))


init_db()
make_user("root", "superadmin")
make_user("lihat-l2", hak=["bu_l2:lihat"])
make_user("petugas", hak=["bu_l2:lihat", "bu_l3:lihat", "aktivitas:lihat", "aktivitas:tambah", "aktivitas:ubah", "aktivitas:hapus"])
make_user("upload-l2", hak=["bu_l2:tambah"])
with connect() as conn:   # BU dari data Tagihan PPU BU (pilihan form aktivitas)
    conn.execute("INSERT INTO perusahaan VALUES ('00000009', 'PT TAGIHAN SAJA'), ('00000006', 'PT ENAM')")
    # Tagihan per bulan (nama per bulan boleh kosong = nama perusahaan) untuk Kategori PPU BU di form aktivitas.
    conn.execute("INSERT INTO tagihan (tahun, kode_bu, bulan, periode, nama_bu) VALUES (2026, '00000009', 'Maret', 'Maret', NULL), "
                 "(2026, '00000009', 'Mei', 'Mei', 'PT TAGIHAN MEI'), (2026, '00000006', 'Februari', 'Februari', NULL), "
                 "(2026, '00000006', 'April', 'April', NULL), (2025, '00000009', 'Desember', 'Desember', NULL)")

with TestClient(app) as client:
    def login(username):
        token = client.post("/api/auth/login", json={"username": username, "password": "sandi-uji-1"}).json()["token"]
        return {"Authorization": f"Bearer {token}"}

    root, lihat, petugas, uploader = login("root"), login("lihat-l2"), login("petugas"), login("upload-l2")
    l2 = lambda rows, **params: client.post("/api/admin/bu-l2/upload", headers=params.pop("headers", root),
                                            params={"tahun": 2026, **params}, files=xlsx(L2_HEADER, rows))

    # Upload L2: header di bawah judul, kolom lain diabaikan, baris CONTOH dilewati. Bulan dari Periode Awal Menunggak;
    # nama bulan saja = tahun dari form upload (Desember -> Desember 2026), sel bertahun memakai tahunnya (peringatan beda_tahun).
    rows = [
        ["CONTOH", "PT CONTOH", "Januari", 1, 1, 0, 1, None, "Belum Bayar", 5, "x"],
        ["00000001", "PT SATU", "Januari", 2, 5000, 1000, 4000, "15/01/2026", "Belum Bayar", 5, "x"],
        ["1", "PT SATU", "februari", 3, 3000, 0, 3000, None, "", None, None],   # nol di depan dipulihkan, status dihitung
        [2, "PT DUA", "Januari", 1, 2000, 2000, 0, date(2026, 1, 20), "LUNAS", None, None],
        ["00000003", "PT TIGA", "November 2025", 14, 9000, 0, 9000, None, "Belum Bayar", None, None],
        ["00000004", "PT EMPAT", "Desember", 1, 100, 0, 100, None, "Belum Bayar", None, None],
    ]
    assert client.post("/api/admin/bu-l2/upload", headers=root, files=xlsx(L2_HEADER, rows)).status_code == 422   # tahun wajib dari form
    preview = l2(rows).json()
    assert preview["rows"] == 5 and preview["total_tunggakan"] == 16100, preview
    assert preview["months"] == [{"tahun": 2025, "bulan": "November"}, {"tahun": 2026, "bulan": "Januari"}, {"tahun": 2026, "bulan": "Februari"},
                                 {"tahun": 2026, "bulan": "Desember"}], preview["months"]
    assert preview["beda_tahun"] == [{"kode_bu": "00000003", "nama_bu": "PT TIGA", "tahun": 2025, "bulan": "November"}]
    assert len(preview["masuk"]) == 5 and preview["keluar"] == [] and preview["juga_l3"] == []
    assert client.get("/api/bu/l2?tahun=2026", headers=root).json()["rows"] == []   # pratinjau tidak menyimpan
    assert l2(rows, simpan=True, headers=uploader).json()["written"] == 5   # upload pertama cukup hak Tambah
    # Upload ulang Januari: hanya Januari diganti; masuk/keluar dibanding data Januari yang diganti; mengganti butuh hak Ubah.
    again = [["00000001", "PT SATU", "Januari", 2, 5000, 5000, 0, "20/01/2026", "Lunas", None, None],
             ["00000005", "PT LIMA", "Januari", 1, 700, 0, 700, None, "Belum Bayar", None, None]]
    assert l2(again, simpan=True, headers=uploader).status_code == 403
    saved = l2(again, simpan=True).json()
    assert (saved["written"], saved["deleted"]) == (2, 2)
    assert saved["masuk"] == [{"kode_bu": "00000005", "nama_bu": "PT LIMA", "bulan": "Januari", "tahun": 2026}]
    assert saved["keluar"] == [{"kode_bu": "00000002", "nama_bu": "PT DUA", "bulan": "Januari", "tahun": 2026}]
    # Ringkasan admin: hak T/U/H BU L2 cukup, tanpa hak Lihat; hanya angka menu yang dikelola akun.
    januari = client.get("/api/admin/summary?tahun=2026", headers=uploader).json()
    assert januari["per_bulan"][0] == {"bulan": "Januari", "bu_l2_rows": 2, "bu_l2_total": 700} and januari["bu_l3"] is None, januari
    history = client.get("/api/admin/history?jenis=bu_l2&tahun=2026", headers=root).json()["rows"]
    assert (history[0]["action"], history[0]["bulan"], history[0]["detail"]["masuk"][0]["kode_bu"]) == ("ganti", "Januari", "00000005")
    assert history[1]["action"] == "upload" and history[1]["bulan"] == "November 2025, Januari, Februari, Desember"
    # Baris salah: seluruh upload ditolak dengan pesan per baris; kolom wajib hilang disebut namanya.
    bad = l2([["123456789", "PT X", "Bulan13", "x", -1, 0, 0, "kemarin", "Entah", None, None]])
    assert bad.status_code == 422 and all(word in bad.json()["detail"] for word in ("8 digit", "Periode", "Tanggal Bayar", "Status", "negatif")), bad.text
    missing = client.post("/api/admin/bu-l2/upload", headers=root, params={"tahun": 2026}, files=xlsx(L2_HEADER[:3], []))
    assert missing.status_code == 422 and "Jml Bulan Menunggak" in missing.json()["detail"]
    dup = l2([["00000007", "A", "Maret", 1, 1, 0, 1, None, "", None, None], ["00000007", "A", "Maret", 1, 1, 0, 1, None, "", None, None]])
    assert dup.status_code == 422 and "duplikat" in dup.json()["detail"]
    over = l2([["00000007", "A", "Maret", 1, 100, 200, 0, None, "", None, None]])   # bayar > total ditolak
    assert over.status_code == 422 and "Jumlah Bayar tidak boleh melebihi Total Piutang" in over.json()["detail"], over.text
    odd = l2([["00000007", "A", "Maret", 1000, 1, 0, 1, "01/01/1900", "", None, None]])
    assert odd.status_code == 422 and all(w in odd.json()["detail"] for w in ("tahun 2000 dan 2100", "maksimal 999")), odd.text
    blank = l2([["00000007", "   ", "Maret", 1, 1, 0, 1, None, "", None, None]])
    assert blank.status_code == 422 and "Nama BU wajib diisi" in blank.json()["detail"], blank.text
    # Sisa dan Status dihitung server seperti Ubah BU; nilai file yang beda hanya peringatan di pratinjau.
    beda = l2([["00000007", "A", "Maret", 1, 100, 40, 99, None, "Lunas", None, None]]).json()
    assert beda["total_tunggakan"] == 60 and [w.split(": ", 1)[1] for w in beda["peringatan"]] == [
        "Sisa Piutang di file 99, dihitung 60.", "Status di file Lunas, dihitung Belum Bayar."], beda
    assert l2(rows).json()["peringatan"] == []
    assert beda["peringatan"][0].startswith("Sheet Sheet baris 4 (Kode 00000007): ")   # "Sheet <nama sheet>": nama sheet bukan bulan
    assert "Sheet Sheet baris 4 (Kode 00000007): " in odd.json()["detail"]

    # Upload L3 (format centang): bulan wajib dan dicatat; juga_l2 = BU yang juga di L2; Sheet1 tanpa header dilewati.
    # Kolom: kode, nama, bulan menunggak, nilai, terbayar, tanggal terakhir bayar, sisa, [Dalam Pemantauan, Selesai, Ditemukan, Tidak Ditemukan].
    l3_rows = [["00000001", "PT SATU", 12, 20000, 5000, "17 Januari 2026", 15000, "√", None, "✓", None, "Budi"],
               ["00000006", "PT ENAM", 13, 8000, 8000, datetime(2026, 3, 2), "Rp-", None, "v", None, "☑", None],
               ["00000007", "PT TUJUH", 1, " Rp -  ", "-", None, "-", None, None, None, None, None]]
    l3 = lambda rows, **params: client.post("/api/admin/bu-l3/upload", headers=root, params={"tahun": 2026, "bulan": "Maret", **params},
                                            files=xlsx3(rows))
    assert client.post("/api/admin/bu-l3/upload", headers=root, params={"tahun": 2026}, files=xlsx3(l3_rows)).status_code == 422
    def row3(**kw):
        base = dict(kode="00000001", nama="PT SATU", bln=1, nilai=100, bayar=30, tgl=None, sisa=70, dp=None, sel=None, dit=None, tdk=None, petugas=None)
        return list({**base, **kw}.values())
    both = l3([row3(dp="√", sel="✓")])
    assert both.status_code == 422 and "Sheet Desember 2026 baris 3 (Kode 00000001): Status Kepatuhan: hanya boleh satu centang" in both.json()["detail"], both.text
    both = l3([row3(dit="V", tdk=" v ")])
    assert both.status_code == 422 and "Kondisi Badan Usaha: hanya boleh satu centang" in both.json()["detail"], both.text
    # Aturan pemilik: centang HANYA √ ✓ ✔ ☑ atau v/V (spasi diabaikan); isi lain apa pun = kosong, tanpa galat dan tanpa peringatan.
    for blank in ("0", "00", "-", "—", "tidak", "x", "X", "Ya", "1", 0, 1, "   ", " - ", "vv", "v1", "√√"):
        response = l3([row3(dp=blank, sel=blank, dit=blank, tdk=blank)])
        assert response.status_code == 200 and response.json()["peringatan"] == [], (blank, response.text)
    for mark in ("√", "✓", "✔", "☑", "v", "V", " v ", " √ ", "✔\ufe0f"):
        assert l3([row3(dp=mark, sel="x")]).status_code == 200, mark       # satu centang + "x" (kosong) = tidak dua centang
        assert "hanya boleh satu centang" in l3([row3(dp=mark, sel="v")]).json()["detail"], mark
    assert l3([row3(dp="-", sel="√")]).status_code == 200   # "-" di satu kolom tidak membuat dua centang
    # Nilai yang tersimpan: tanda tak dikenal = null (bukan Lunas), centang = nilainya.
    def parsed(**kw):
        from backend.services import bu as bu_service
        return bu_service.read_workbook(xlsx3([row3(**kw)])["file"][1], "l3", 2026)[0][0]
    assert (parsed(dp="x", sel="0")["status_kepatuhan"], parsed(sel=" V ")["status_kepatuhan"], parsed(dit="✔")["kondisi_bu"], parsed(tdk="tidak")["kondisi_bu"]) == (None, "Lunas", "Ditemukan", None)
    over = l3([row3(bayar=200)])
    assert over.status_code == 422 and "Nominal Piutang Terbayarkan tidak boleh melebihi" in over.json()["detail"], over.text
    beda = l3([row3(), row3(kode="00000002", nama="  ")])
    assert beda.status_code == 422 and "Badan Usaha wajib diisi" in beda.json()["detail"], beda.text
    beda = l3([row3(bln=1000)])
    assert beda.status_code == 422 and "Jumlah Bulan Menunggak maksimal 999" in beda.json()["detail"], beda.text
    beda = l3([row3(sisa=0)]).json()
    assert beda["total_tunggakan"] == 70 and beda["peringatan"][0].endswith("Sisa Piutang di file 0, dihitung 70."), beda
    # Tanggal Terakhir Bayar: sel tanggal, nomor seri Excel, teks "d Bulan yyyy", dd/mm/yyyy, kosong/"-"; di luar 2000-2100 atau tak terbaca = galat.
    for good in (datetime(2026, 1, 5), 46027, "5 januari 2026", " 05/01/2026 ", "2026-01-05"):
        assert l3([row3(tgl=good)]).status_code == 200, good
    for bad in (46027 - 40000, "5 Januarie 2026", "31 Februari 2026", "kemarin", datetime(1900, 1, 1), "1 Januari 2101"):
        assert "Tanggal Terakhir Bayar" in l3([row3(tgl=bad)]).json()["detail"], bad
    assert l3([row3(tgl="-")]).status_code == 200 and l3([row3(tgl=None)]).status_code == 200
    # File format lama (Status Kepatuhan berisi teks, tanpa kolom centang) tidak didukung lagi.
    old = client.post("/api/admin/bu-l3/upload", headers=root, params={"tahun": 2026, "bulan": "Maret"}, files=xlsx(
        ["Kode Entitas", "Badan Usaha", "Jumlah Bulan Menunggak", "Nilai Piutang TMT 31 Desember 2025", "Nominal Piutang Terbayarkan",
         "Tanggal Terakhir Bayar", "Sisa Piutang", "Status Kepatuhan"], [["00000001", "PT SATU", 1, 100, 0, None, 100, "Selesai"]], title_rows=0))
    assert old.status_code == 422 and "Kolom tidak ditemukan" in old.json()["detail"] and "Dalam Pemantauan" in old.json()["detail"], old.text
    preview = l3(l3_rows).json()
    assert preview["rows"] == 3 and preview["total_tunggakan"] == 15000 and preview["peringatan"] == [] and len(preview["masuk"]) == 3, preview
    assert preview["juga_l2"] == [{"kode_bu": "00000001", "nama_bu": "PT SATU"}]
    assert l3(l3_rows, simpan=True).json()["written"] == 3
    assert client.get("/api/admin/history?jenis=bu_l3&tahun=2026", headers=root).json()["rows"][0]["bulan"] == "Maret"
    assert client.get("/api/admin/summary?tahun=2026", headers=root).json()["bu_l3"] == {"rows": 3, "total": 15000, "bulan": "Maret"}

    # Hapus Data Bulan L2 (tahun 2027 agar data 2026 di tes lain tetap): hak Hapus BU L2, tahun wajib, bulan kosong 404,
    # backup dulu, tercatat di Riwayat dan audit, bulan lain tetap.
    assert l2([["00000001", "PT SATU", "Maret", 1, 10, 0, 10, None, "", None, None], ["00000002", "PT DUA", "Maret", 1, 20, 0, 20, None, "", None, None],
               ["00000001", "PT SATU", "April", 1, 30, 0, 30, None, "", None, None]], simpan=True, tahun=2027).json()["written"] == 3
    hapus = lambda **params: client.delete("/api/bu/l2/bulan", headers=params.pop("headers", root), params=params)
    assert hapus(tahun=2027, bulan="Maret", headers=uploader).status_code == 403
    assert hapus(bulan="Maret").status_code == 422 and hapus(tahun=2027, bulan="Bulan13").status_code == 422
    assert "Tidak ada data BU L2 bulan Mei 2027" in hapus(tahun=2027, bulan="Mei").json()["detail"]
    dumps = lambda: len(list(BACKUP_DIR.glob("pantau-sebelum-ganti-*.dump")))
    before = dumps()
    assert hapus(tahun=2027, bulan="Maret").json() == {"deleted": 2} and dumps() == before + 1
    assert [(r["bulan"], r["kode_bu"]) for r in client.get("/api/bu/l2?tahun=2027&dari=Januari&sampai=Desember", headers=root).json()["rows"]] == [("April", "00000001")]
    last = client.get("/api/admin/history?jenis=bu_l2&tahun=2027", headers=root).json()["rows"][0]
    assert (last["action"], last["bulan"], last["rows_deleted"], len(last["detail"]["keluar"])) == ("hapus", "Maret", 2, 2), last
    entry = client.get("/api/aktivitas/log", headers=root).json()["rows"][0]
    assert (entry["aksi"], entry["objek"], entry["data"]) == ("hapus", "bu_l2", {"tahun": 2027, "bulan": "Maret", "baris": 2}), entry
    # Hapus Daftar L3 (tahun 2027 agar data 2026 tetap): hak Hapus BU L3, tahun wajib, tahun kosong 404, backup dulu, Riwayat (bulan pencatatan
    # terakhir) dan audit; ringkasan admin 0 baris.
    l3_2027 = client.post("/api/admin/bu-l3/upload", headers=root, params={"tahun": 2027, "bulan": "Juli", "simpan": True}, files=xlsx3(l3_rows[:2]))
    assert l3_2027.json()["written"] == 2
    hapus3 = lambda **params: client.delete("/api/bu/l3/tahun", headers=params.pop("headers", root), params=params)
    assert hapus3(tahun=2027, headers=uploader).status_code == 403 and hapus3().status_code == 422
    assert "Tidak ada data BU L3 tahun 2030" in hapus3(tahun=2030).json()["detail"]
    before = dumps()
    assert hapus3(tahun=2027).json() == {"deleted": 2} and dumps() == before + 1
    assert hapus3(tahun=2027).status_code == 404
    assert client.get("/api/bu/l3?tahun=2027", headers=root).json()["rows"] == [] and len(client.get("/api/bu/l3?tahun=2026", headers=root).json()["rows"]) == 3
    last = client.get("/api/admin/history?jenis=bu_l3&tahun=2027", headers=root).json()["rows"][0]
    assert (last["action"], last["bulan"], last["rows_deleted"], [k["kode_bu"] for k in last["detail"]["keluar"]]) == ("hapus", "Juli", 2, ["00000001", "00000006"]), last
    assert client.get("/api/aktivitas/log", headers=root).json()["rows"][0]["data"] == {"tahun": 2027, "baris": 2}
    assert client.get("/api/admin/summary?tahun=2027", headers=root).json()["bu_l3"] == {"rows": 0, "total": 0, "bulan": "Juli"}
    assert client.get("/api/admin/summary?tahun=2026", headers=root).json()["bu_l3"] == {"rows": 3, "total": 15000, "bulan": "Maret"}

    # Template: header aplikasi terbaca kembali; berisi baris CONTOH saja = tidak ada yang disimpan.
    # Template L3 tanpa bulan (bulan kalau dikirim diabaikan); tanpa kolom Keterangan; L2 tetap butuh bulan.
    for query in ("", "&bulan=Maret", "&bulan=ngawur"):
        response = client.get(f"/api/admin/template?jenis=bu_l3&tahun=2026{query}", headers=root)
        assert response.status_code == 200 and 'filename="Template BU L3 2026.xlsx"' in response.headers["content-disposition"], query
        book = load_workbook(BytesIO(response.content))
        assert len(book.worksheets) == 1 and "Keterangan" not in [c.value for c in book.active[1]]
        sheet = book.active   # format pemilik: header dua baris bergabung, satu baris CONTOH
        assert sorted(str(r) for r in sheet.merged_cells.ranges) == sorted(["A1:A2", "B1:B2", "C1:C2", "D1:D2", "E1:E2", "F1:F2", "G1:G2", "H1:I1", "J1:K1"])
        assert [c.value for c in sheet[1]] == ["Kode Entitas", "Badan Usaha", "Jumlah Bulan Menunggak", "Nilai Piutang TMT 31 Desember 2025",
                                              "Nominal Piutang Terbayarkan", "Tanggal Terakhir Bayar", "Sisa Piutang", "Status Kepatuhan", None, "Kondisi Badan Usaha", None]
        assert [c.value for c in sheet[2]][7:] == ["Dalam Pemantauan (√)", "Selesai (√)", "Ditemukan", "Tidak Ditemukan"]
        assert [c.value for c in sheet[3]][:3] == ["CONTOH", "PT CONTOH", 12]
    assert client.get("/api/admin/template?jenis=bu_l2&tahun=2026", headers=root).status_code == 422
    for jenis, header, query in (("bu_l2", "Status", "&bulan=Maret"), ("bu_l3", "Nilai Piutang TMT 31 Desember 2025", "")):
        content = client.get(f"/api/admin/template?jenis={jenis}&tahun=2026{query}", headers=root).content
        assert header in [c.value for c in load_workbook(BytesIO(content)).active[1]], jenis
        path = "/api/admin/bu-l2/upload" if jenis == "bu_l2" else "/api/admin/bu-l3/upload"
        empty = client.post(path, headers=root, params={"tahun": 2026, "bulan": "Maret"}, files={"file": ("t.xlsx", BytesIO(content), "x")})
        assert empty.status_code == 422 and "Tidak ada baris" in empty.json()["detail"], empty.text

    # Daftar L2: default periode = bulan pertama s.d. terakhir di data tahun itu; urut tunggakan; kategori L2/L3.
    page = client.get("/api/bu/l2?tahun=2026", headers=lihat).json()
    assert (page["months"], page["dari"], page["sampai"]) == (["Januari", "Februari", "Desember"], "Januari", "Desember")
    assert [(r["kode_bu"], r["bulan"]) for r in page["rows"]] == [("00000001", "Februari"), ("00000005", "Januari"), ("00000004", "Desember"),
                                                                   ("00000001", "Januari")], page["rows"]
    assert page["rows"][0]["kategori"] == ["L2", "L3"] and page["rows"][1]["kategori"] == ["L2"]
    assert [r["kode_bu"] for r in client.get("/api/bu/l2?tahun=2026&dari=Januari&sampai=Januari&status=Lunas", headers=lihat).json()["rows"]] == ["00000001"]
    assert [r["kode_bu"] for r in client.get("/api/bu/l2?tahun=2026&q=lima", headers=lihat).json()["rows"]] == ["00000005"]
    assert client.get("/api/bu/l2?tahun=2026&dari=Maret&sampai=Januari", headers=lihat).status_code == 422
    assert [r["kode_bu"] for r in client.get("/api/bu/l2?tahun=2025", headers=lihat).json()["rows"]] == ["00000003"]
    assert client.get("/api/bu/l3?tahun=2026", headers=lihat).status_code == 403
    l3_list = client.get("/api/bu/l3?tahun=2026", headers=petugas).json()["rows"]
    # Centang Selesai disimpan Lunas; tanpa centang = null; "Rp-"/"-" = 0.
    assert [(r["kode_bu"], r["status_kepatuhan"], r["tanggal_terakhir_bayar"], r["kondisi_bu"], r["kategori"], r["piutang_terbayar"]) for r in l3_list] == [
        ("00000001", "Dalam Pemantauan", "2026-01-17", "Ditemukan", ["L2", "L3"], 5000), ("00000006", "Lunas", "2026-03-02", "Tidak Ditemukan", ["L3"], 8000),
        ("00000007", None, None, None, ["L3"], 0)], l3_list
    assert all("keterangan" not in r for r in l3_list)

    # Ubah BU L2: Sisa dan Status dihitung server; Hapus BU hanya mengeluarkan dari daftar. Butuh hak Ubah/Hapus BU L2.
    row = next(r for r in page["rows"] if r["kode_bu"] == "00000005")
    body = {"nama_bu": "PT LIMA BARU", "jml_bulan_menunggak": 1, "total_piutang": 700, "jumlah_bayar": 700, "tanggal_bayar": "2026-01-25"}
    assert client.put(f"/api/bu/l2/{row['id']}", headers=lihat, json=body).status_code == 403
    edited = client.put(f"/api/bu/l2/{row['id']}", headers=root, json=body).json()["row"]
    assert (edited["sisa_piutang"], edited["status"], edited["kode_bu"], edited["bulan"]) == (0, "Lunas", "00000005", "Januari")
    assert client.put(f"/api/bu/l2/{row['id']}", headers=root, json={**body, "jumlah_bayar": 800}).status_code == 422
    assert client.put(f"/api/bu/l2/{row['id']}", headers=root, json={**body, "nama_bu": "   "}).status_code == 422
    for wrong in ({"tanggal_bayar": "1900-01-25"}, {"tanggal_bayar": "9999-01-25"}, {"jml_bulan_menunggak": 1000}, {"jml_bulan_menunggak": -1}):
        assert client.put(f"/api/bu/l2/{row['id']}", headers=root, json={**body, **wrong}).status_code == 422, wrong
    l3_id = l3_list[0]["id"]
    assert client.put(f"/api/bu/l3/{l3_id}", headers=root, json={"nama_bu": "PT SATU", "jml_bulan_menunggak": 1, "nilai_piutang": 1,
                                                                 "piutang_terbayar": 0, "status_kepatuhan": "Selesai"}).status_code == 422   # PUT: nama lama ditolak
    put3 = lambda **extra: client.put(f"/api/bu/l3/{l3_id}", headers=root, json={"nama_bu": "PT SATU", "jml_bulan_menunggak": 1, "nilai_piutang": 1,
                                                                                 "piutang_terbayar": 0, **extra})
    for wrong in ({"kondisi_bu": "Hilang"}, {"kondisi_bu": ""}, {"tanggal_terakhir_bayar": "1900-01-01"}, {"tanggal_terakhir_bayar": "9999-12-31"},
                  {"tanggal_terakhir_bayar": "kemarin"}):
        assert put3(**wrong).status_code == 422, wrong
    ok = put3(kondisi_bu="Tidak Ditemukan", tanggal_terakhir_bayar="2026-02-03").json()["row"]
    assert (ok["kondisi_bu"], ok["tanggal_terakhir_bayar"]) == ("Tidak Ditemukan", "2026-02-03")
    cleared = put3(kondisi_bu=None, tanggal_terakhir_bayar=None).json()["row"]   # FE selalu kirim keduanya, null bila kosong
    assert (cleared["kondisi_bu"], cleared["tanggal_terakhir_bayar"]) == (None, None)
    assert client.put(f"/api/bu/l3/{l3_id}", headers=root, json={"nama_bu": "PT SATU", "jml_bulan_menunggak": 10 ** 15, "nilai_piutang": 1,
                                                                 "piutang_terbayar": 0}).status_code == 422
    edited = client.put(f"/api/bu/l3/{l3_id}", headers=root, json={"nama_bu": "PT SATU", "jml_bulan_menunggak": 12, "nilai_piutang": 20000,
                                                                   "piutang_terbayar": 8000, "status_kepatuhan": "Lunas", "keterangan": "diabaikan"}).json()["row"]
    assert (edited["sisa_piutang"], edited["status_kepatuhan"], "keterangan" in edited) == (12000, "Lunas", False)

    # Aktivitas: aturan isian per jenis; BU harus ada di L2, L3, atau Tagihan.
    add = lambda **body: client.post("/api/aktivitas", headers=petugas, json={"jenis": "kantor", "kode_bu": "00000001", "tanggal": "2026-03-10",
                                                                             "jam_mulai": "10:00", "jam_selesai": "12:00", **body})
    for wrong in ({"jam_mulai": None}, {"jam_mulai": "09:15"}, {"jam_selesai": "09:30"}, {"hasil": "Ya"}, {"kode_bu": "99999999"}, {"jenis": "rapat"},
                  {"jenis": "skk", "jam_mulai": "10:00"}, {"tanggal": "2026-02-30"}, {"tanggal": "1900-01-01"}, {"tanggal": "9999-12-31"}):
        assert add(**wrong).status_code == 422, wrong
    assert client.post("/api/aktivitas", headers=lihat, json={"jenis": "lapse", "kode_bu": "00000001", "tanggal": "2026-03-01"}).status_code == 403
    kantor = add(hasil="Hadir", catatan="Baris 1\nBaris 2").json()["row"]
    assert (kantor["jam_mulai"], kantor["kategori"], kantor["catatan"], kantor["perlu_diisi"]) == ("10:00", ["L2", "L3"], "Baris 1\nBaris 2", False)
    assert add(kode_bu=9).json()["row"]["nama_bu"] == "PT TAGIHAN SAJA"   # BU dari Tagihan: kategori Lainnya
    past = (date.today() - timedelta(days=3)).isoformat()
    future = (date.today() + timedelta(days=30)).isoformat()
    later = lambda jenis, tanggal, **body: client.post("/api/aktivitas", headers=petugas, json={"jenis": jenis, "kode_bu": "00000006", "tanggal": tanggal, **body}).json()["row"]
    assert later("lapangan", past)["perlu_diisi"] and not later("lapangan", future)["perlu_diisi"]
    assert not later("lapse", past)["perlu_diisi"] and later("lapse", past)["hasil"] is None   # Lapse boleh berulang
    assert later("lapangan", past, hasil="Ditemukan")["perlu_diisi"] is False

    # Semester N: urutan kegiatan SKK BU itu dalam tahun menurut tanggal; dihitung ulang saat tanggal diubah atau kegiatan dihapus.
    skk = lambda tanggal, **body: client.post("/api/aktivitas", headers=petugas, json={"jenis": "skk", "kode_bu": "00000001", "tanggal": tanggal, **body}).json()["row"]
    juni, januari, maret = skk("2026-06-01"), skk("2026-01-05", hasil="Hadir"), skk("2026-03-10", hasil="Tidak hadir")
    skk("2025-12-01")   # tahun lain tidak ikut dihitung
    semesters = lambda: {r["tanggal"]: r["semester"] for r in client.get("/api/aktivitas/rincian?jenis=skk&kode_bu=00000001&tahun=2026", headers=petugas).json()["rows"]}
    assert semesters() == {"2026-06-01": 3, "2026-03-10": 2, "2026-01-05": 1}
    assert client.delete(f"/api/aktivitas/{januari['id']}", headers=petugas).json() == {"ok": True}
    assert semesters() == {"2026-06-01": 2, "2026-03-10": 1}
    moved = client.put(f"/api/aktivitas/{juni['id']}", headers=petugas, json={"kode_bu": "00000001", "tanggal": "2026-02-01", "hasil": "Hadir"}).json()["row"]
    assert moved["semester"] == 1 and semesters() == {"2026-03-10": 2, "2026-02-01": 1}
    assert client.delete(f"/api/aktivitas/{januari['id']}", headers=petugas).status_code == 404

    # Daftar per bulan: Lapangan/Kantor satu baris per BU (jumlah, tanggal terakhir), SKK per kegiatan; paginasi dan urutan di server.
    add(tanggal="2026-03-20")
    month = client.get("/api/aktivitas?jenis=kantor&tahun=2026&bulan=Maret", headers=petugas).json()
    by_bu = {r["kode_bu"]: r for r in month["rows"]}
    assert month["total"] == 2 and by_bu["00000001"]["jumlah"] == 2 and by_bu["00000001"]["tanggal_terakhir"] == "2026-03-20"
    assert by_bu["00000009"]["kategori"] == [] and "id" not in by_bu["00000001"]
    kat = lambda k: [r["kode_bu"] for r in client.get(f"/api/aktivitas?jenis=kantor&tahun=2026&bulan=Maret&kategori={k}", headers=petugas).json()["rows"]]
    assert (kat("L2"), kat("L3"), kat("Lainnya")) == (["00000001"], ["00000001"], ["00000009"])
    assert client.get("/api/aktivitas?jenis=kantor&tahun=2026&bulan=Maret&kategori=L4", headers=petugas).status_code == 422
    first = client.get("/api/aktivitas?jenis=kantor&tahun=2026&bulan=Maret&sort=jumlah&dir=desc&size=1", headers=petugas).json()
    assert (first["total"], [r["kode_bu"] for r in first["rows"]]) == (2, ["00000001"])
    assert client.get("/api/aktivitas?jenis=kantor&tahun=2026&bulan=Maret&sort=x", headers=petugas).status_code == 422
    skk_month = client.get("/api/aktivitas?jenis=skk&tahun=2026&bulan=Februari", headers=petugas).json()["rows"]
    assert [(r["semester"], r["hasil"]) for r in skk_month] == [(1, "Hadir")]
    assert client.get("/api/aktivitas/bu?tahun=2026&q=tagihan", headers=petugas).json()["rows"] == [{"kode_bu": "00000009", "nama_bu": "PT TAGIHAN SAJA", "kategori": []}]

    # Form Tambah/Ubah: Kategori BU dan Bulan Tagih hanya menyaring pilihan BU (tidak disimpan).
    get = lambda path, **kw: client.get(path, headers=kw.get("headers", petugas))
    months = lambda kategori, tahun=2026: get(f"/api/aktivitas/bulan?tahun={tahun}&kategori={kategori}").json()["rows"]
    assert months("l2") == ["Januari", "Februari", "Desember"] and months("ppu_bu") == ["Februari", "Maret", "April", "Mei"] and months("l3") == []
    assert months("l2", 2025) == ["November"] and months("ppu_bu", 2025) == ["Desember"] and months("l2", 2030) == []
    assert get("/api/aktivitas/bulan?tahun=2026&kategori=l4").status_code == 422 and get("/api/aktivitas/bulan?tahun=2026").status_code == 422
    opts = lambda kategori, **q: get("/api/aktivitas/bu?tahun=2026&kategori=" + kategori + "".join(f"&{k}={v}" for k, v in q.items()))
    names = lambda response: [(r["kode_bu"], r["nama_bu"]) for r in response.json()["rows"]]
    januari = opts("l2", bulan="Januari")
    assert names(januari) == [("00000005", "PT LIMA BARU"), ("00000001", "PT SATU")], januari.text
    assert [r["kategori"] for r in januari.json()["rows"]] == [["L2"], ["L2", "L3"]]
    assert names(opts("l2", bulan="Desember")) == [("00000004", "PT EMPAT")] and names(opts("l2", bulan="Maret")) == []
    assert names(opts("l2", bulan="Januari", q="satu")) == [("00000001", "PT SATU")]
    assert names(opts("ppu_bu", bulan="Maret")) == [("00000009", "PT TAGIHAN SAJA")]      # nama bulan kosong: nama perusahaan
    assert names(opts("ppu_bu", bulan="Mei")) == [("00000009", "PT TAGIHAN MEI")]         # nama per bulan
    assert names(opts("ppu_bu", bulan="Februari")) == [("00000006", "PT ENAM")] and names(opts("ppu_bu", bulan="Januari")) == []
    all_l3 = [("00000001", "PT SATU"), ("00000007", "PT TUJUH")]   # 00000006 sudah di-Lapse (aktivitas di atas): tidak muncul lagi (aturan lengkap: tests/test_lapse.py)
    assert names(opts("l3")) == all_l3 and names(opts("l3", bulan="Juni")) == all_l3 and names(opts("l3", bulan="ngawur")) == all_l3   # L3 tanpa bulan: bulan diabaikan
    assert names(opts("l3", q="satu")) == [("00000001", "PT SATU")]
    for bad in (opts("l2"), opts("l2", bulan="Bulan13"), opts("ppu_bu"), opts("ppu_bu", bulan=""), opts("l4", bulan="Januari")):
        assert bad.status_code == 422, bad.text
    assert [r["kode_bu"] for r in get("/api/aktivitas/bu?tahun=2026&q=satu").json()["rows"]] == ["00000001"]   # tanpa kategori: seperti dulu
    # Dropdown lengkap: lebih dari 50 BU per kategori (dan bulan) semuanya dikembalikan, tanpa batas; q tetap menyaring. Tahun 2028 agar data lain tetap.
    with connect() as conn:
        conn.execute("INSERT INTO perusahaan SELECT '7' || LPAD(g::text, 7, '0'), 'PT BANYAK ' || LPAD(g::text, 3, '0') FROM generate_series(1, 130) g")
        conn.execute("INSERT INTO bu_l2 (tahun, bulan, kode_bu, nama_bu, status) SELECT 2028, 'Januari', kode_bu, nama_bu, 'Lunas' FROM perusahaan WHERE kode_bu LIKE '7%' AND kode_bu::bigint <= 70000120")
        conn.execute("INSERT INTO bu_l3 (tahun, kode_bu, nama_bu) SELECT 2028, kode_bu, nama_bu FROM perusahaan WHERE kode_bu LIKE '7%' AND kode_bu::bigint <= 70000070")
        conn.execute("INSERT INTO tagihan (tahun, kode_bu, bulan, periode) SELECT 2028, kode_bu, 'Maret', 'Maret' FROM perusahaan WHERE kode_bu LIKE '7%'")
    many = lambda kategori, bulan="", q="": get(f"/api/aktivitas/bu?tahun=2028&kategori={kategori}&bulan={bulan}&q={q}").json()["rows"]
    assert (len(many("l2", "Januari")), len(many("l3")), len(many("ppu_bu", "Maret"))) == (120, 70, 130)
    assert [r["nama_bu"] for r in many("ppu_bu", "Maret")] == [f"PT BANYAK {i:03d}" for i in range(1, 131)]   # urut nama, lengkap
    assert len(many("ppu_bu", "Maret", "BANYAK 1")) == 31 and len(many("ppu_bu", "Maret", "BANYAK 13")) == 1   # q tetap menyaring (100-130)
    assert len(get("/api/aktivitas/bu?tahun=2028&q=banyak").json()["rows"]) == 50   # panggilan lama tanpa kategori tetap dibatasi

    # Isian awal Ubah: kategori pertama L2 > L3 > PPU BU yang punya BU itu di tahun itu; bulan terbaru; L3 tanpa bulan.
    asal = lambda kode, tahun=2026, **kw: get(f"/api/aktivitas/bu/asal?tahun={tahun}&kode_bu={kode}", **kw).json()
    assert asal("00000001") == {"kategori": "l2", "bulan": "Februari"} and asal("00000004") == {"kategori": "l2", "bulan": "Desember"}
    assert asal("00000006") == {"kategori": "l3", "bulan": None} and asal("6") == {"kategori": "l3", "bulan": None}   # L3 di depan PPU BU
    assert asal("00000009") == {"kategori": "ppu_bu", "bulan": "Mei"} and asal("00000009", 2025) == {"kategori": "ppu_bu", "bulan": "Desember"}
    assert asal("00000003", 2025) == {"kategori": "l2", "bulan": "November"} and asal("00000003") == {"kategori": None, "bulan": None}
    assert asal("99999999") == {"kategori": None, "bulan": None}
    for path in ("/api/aktivitas/bulan?kategori=l2", "/api/aktivitas/bu?kategori=l3", "/api/aktivitas/bu/asal?kode_bu=1"):
        assert get(path, headers=lihat).status_code == 403, path   # lihat-l2 tidak punya menu aktivitas

    # Riwayat aktivitas BU di BU L2/L3 (semua jenis) dan aktivitas tetap ada setelah BU dihapus dari daftar.
    rows = client.get("/api/bu/aktivitas?kode_bu=00000001&tahun=2026&dari=Januari&sampai=Desember", headers=lihat).json()["rows"]
    assert {r["jenis"] for r in rows} == {"kantor", "skk"} and len(rows) == 4
    feb = next(r for r in page["rows"] if r["kode_bu"] == "00000001" and r["bulan"] == "Februari")
    assert client.delete(f"/api/bu/l2/{feb['id']}", headers=petugas).status_code == 403
    assert client.delete(f"/api/bu/l2/{feb['id']}", headers=root).json() == {"ok": True}
    assert len(client.get("/api/bu/aktivitas?kode_bu=00000001&tahun=2026", headers=lihat).json()["rows"]) == 4
    counts = {(r["kode_bu"], r["bulan"]): r["aktivitas"] for r in client.get("/api/bu/l2?tahun=2026", headers=lihat).json()["rows"]}
    assert counts[("00000001", "Januari")] == 4
    assert [r["kode_bu"] for r in client.get("/api/bu/l2?tahun=2026&jenis=skk", headers=lihat).json()["rows"]] == ["00000001"]

    # Monitoring Badan Usaha.
    mon = client.get("/api/bu/monitoring?tahun=2026", headers=petugas).json()
    assert {k: mon["l2"][k] for k in ("jumlah_bu", "total_tunggakan", "total_aktivitas")} == {"jumlah_bu": 3, "total_tunggakan": 100, "total_aktivitas": 4}, mon["l2"]
    assert mon["l2"]["trend"] == [{"bulan": "Januari", "jumlah_bu": 2, "tunggakan": 0, "pembayaran": 5700}, {"bulan": "Desember", "jumlah_bu": 1, "tunggakan": 100, "pembayaran": 0}]
    assert [t["kode_bu"] for t in mon["l2"]["top"]][0] == "00000004"
    assert (mon["l3"]["jumlah_bu"], mon["l3"]["total_tunggakan"]) == (2, 12000) and mon["l3"]["top"][0]["kode_bu"] == "00000001"   # 00000006 (L3) sudah di-Lapse: tidak dihitung
    assert mon["l3"]["top"][0]["aktivitas_terakhir"] == {"jenis": "kantor", "tanggal": "2026-03-20"}   # BU ber-Lapse (00000006) tidak ikut top
    assert {k: mon["skk"][k] for k in ("jumlah_bu", "kehadiran", "total_tunggakan")} == {"jumlah_bu": 1, "kehadiran": 1, "total_tunggakan": 12000}
    assert mon["lapse"]["jumlah_bu"] == 1 and "kehadiran" not in mon["lapse"]
    only_l2 = client.get("/api/bu/monitoring?tahun=2026", headers=lihat).json()
    assert only_l2["l3"] is None and only_l2["l2"]["jumlah_bu"] == 3

    # hasil_terakhir (Lapangan/Kantor per BU): hasil aktivitas terbaru di bulan itu, urutan sama dengan tanggal_terakhir (tanggal lalu id); null bila hasilnya belum diisi.
    with connect() as conn:
        for jenis, kode, tanggal, hasil in (("lapangan", "00000091", "2026-08-03", "Ditemukan"), ("lapangan", "00000091", "2026-08-10", "Tidak ditemukan"), ("lapangan", "00000091", "2026-08-10", None),
                                            ("lapangan", "00000092", "2026-08-20", "Ditemukan"), ("lapangan", "00000092", "2026-08-05", "Tidak ditemukan"), ("lapangan", "00000093", "2026-08-01", "Tidak ditemukan"),
                                            ("kantor", "00000094", "2026-08-02", "Hadir"), ("kantor", "00000094", "2026-08-09", "Tidak hadir"), ("skk", "00000091", "2026-08-04", "Hadir")):
            conn.execute("INSERT INTO aktivitas (jenis, kode_bu, nama_bu, tanggal, hasil) VALUES (%s, %s, %s, %s, %s)", (jenis, kode, f"PT {kode}", tanggal, hasil))
    month = lambda jenis, **q: client.get(f"/api/aktivitas?jenis={jenis}&tahun=2026&bulan=Agustus&" + "&".join(f"{k}={v}" for k, v in q.items()), headers=petugas).json()["rows"]
    got = {r["kode_bu"]: (r["jumlah"], r["tanggal_terakhir"], r["hasil_terakhir"]) for r in month("lapangan")}
    assert got == {"00000091": (3, "2026-08-10", None), "00000092": (2, "2026-08-20", "Ditemukan"), "00000093": (1, "2026-08-01", "Tidak ditemukan")}, got   # id terbesar menang di tanggal sama
    assert {r["kode_bu"]: r["hasil_terakhir"] for r in month("kantor")} == {"00000094": "Tidak hadir"}
    assert [r["kode_bu"] for r in month("lapangan", sort="hasil", dir="asc")] == ["00000092", "00000093", "00000091"]   # null terakhir
    assert [r["kode_bu"] for r in month("lapangan", sort="hasil", dir="desc")] == ["00000093", "00000092", "00000091"]
    assert [r["hasil"] for r in month("skk", sort="hasil")] == ["Hadir"] and "hasil_terakhir" not in month("skk")[0]   # SKK per kegiatan: tetap kolom hasil

    # Catatan siapa menambah/mengubah/menghapus: hanya superadmin.
    assert client.get("/api/aktivitas/log", headers=petugas).status_code == 403
    log = client.get("/api/aktivitas/log?kode_bu=00000001", headers=root).json()["rows"]
    assert {(r["objek"], r["aksi"]) for r in log} >= {("aktivitas", "tambah"), ("aktivitas", "ubah"), ("aktivitas", "hapus"), ("bu_l2", "hapus"), ("bu_l3", "ubah")}
    assert {r["username"] for r in log} == {"petugas", "root"}
print("ok")
