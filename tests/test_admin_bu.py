"""Admin BU L2/L3: workspace (tambah/ubah/hapus, aturan sama dengan upload, hak per tindakan, riwayat) dan upload mode Tambah vs Ganti.
Jalankan: .venv/bin/python -m tests.test_admin_bu. Data karangan; butuh pg_dump (backup sebelum simpan)."""
from tests import pg  # noqa: F401  (database uji, sebelum backend)

import os
import tempfile
from io import BytesIO
from pathlib import Path

os.environ.update(PANTAU_BACKUP_DIR=str(Path(tempfile.mkdtemp()) / "backup"), PANTAU_SECRET_KEY="kunci-uji")

from fastapi.testclient import TestClient
from openpyxl import Workbook

from backend.auth import hash_password
from backend.db import connect, init_db
from backend.main import app
from backend.services.backup import BACKUP_DIR

L2_HEADER = ["Kode Entitas", "Nama BU", "Periode Awal Menunggak", "Jml Bulan Menunggak", "Total Piutang", "Jumlah Bayar", "Sisa Piutang", "Tanggal Bayar", "Status"]
L3_HEAD1 = ["Kode Entitas", "Badan Usaha", "Jumlah Bulan Menunggak", "Nilai Piutang TMT 31 Desember 2025", "Nominal Piutang Terbayarkan",
            "Tanggal Terakhir Bayar", "Sisa Piutang", "Status Kepatuhan", None, "Kondisi Badan Usaha", None]
L3_HEAD2 = [None] * 7 + ["Dalam Pemantauan (√)", "Selesai (√)", "Ditemukan", "Tidak Ditemukan"]


def xlsx(header, rows, second=None):
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(header)
    if second:
        sheet.append(second)
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    return {"file": ("data.xlsx", buffer, "application/octet-stream")}


def make_user(username, jenis="pegawai", hak=()):
    with connect() as conn:
        conn.execute("INSERT INTO users (username, jenis, hak, password_hash, must_change_password) VALUES (%s, %s, %s, %s, FALSE)",
                     (username, jenis, list(hak), hash_password("sandi-uji-1")))


init_db()
make_user("root", "superadmin")
for level in ("l2", "l3"):
    make_user(f"{level}-tambah", hak=[f"bu_{level}:tambah"])
    make_user(f"{level}-ubah", hak=[f"bu_{level}:ubah"])
    make_user(f"{level}-hapus", hak=[f"bu_{level}:hapus"])
    make_user(f"{level}-tu", hak=[f"bu_{level}:tambah", f"bu_{level}:ubah"])
make_user("lihat", hak=["bu_l2:lihat", "bu_l3:lihat"])

with TestClient(app) as client:
    def login(username):
        token = client.post("/api/auth/login", json={"username": username, "password": "sandi-uji-1"}).json()["token"]
        return {"Authorization": f"Bearer {token}"}

    users = {name: login(name) for name in ("root", "lihat", *(f"{level}-{kind}" for level in ("l2", "l3") for kind in ("tambah", "ubah", "hapus", "tu")))}
    root = users["root"]
    dumps = lambda: len(list(BACKUP_DIR.glob("pantau-sebelum-ganti-*.dump")))
    logs = lambda jenis: client.get(f"/api/admin/history?jenis={jenis}&tahun=2026", headers=root).json()["rows"]

    def db(sql, *args):
        with connect() as conn:
            return conn.execute(sql, args).fetchall()

    # ------------------------------------------------------------------ L2: upload Ganti (bawaan) lalu Tambah
    def l2_file(*rows):
        return xlsx(L2_HEADER, [[k, n, bulan, 2, total, bayar, None, None, None] for k, n, bulan, total, bayar in rows])
    up2 = lambda *rows, who="root", **params: client.post("/api/admin/bu-l2/upload", headers=users[who], params={"tahun": 2026, **params}, files=l2_file(*rows))
    base = [("00000021", "PT SATU", "Maret", 1000, 100), ("00000022", "PT DUA", "Maret", 2000, 0), ("00000023", "PT TIGA", "Januari", 500, 500)]
    assert up2(*base, simpan="true").json()["written"] == 3   # tanpa mode = Ganti, perilaku lama
    assert logs("bu_l2")[0]["action"] == "upload"
    ids = {r["kode_bu"]: r["id"] for r in db("SELECT id, kode_bu FROM bu_l2 WHERE tahun = 2026")}
    change = [("00000022", "PT DUA BARU", "Maret", 2500, 0), ("00000024", "PT EMPAT", "Maret", 400, 0), ("00000021", "PT SATU", "Maret", 1000, 100)]
    before = db("SELECT * FROM bu_l2 ORDER BY id")
    preview = up2(*change, mode="tambah").json()
    assert [r["kode_bu"] for r in preview["baru"]] == ["00000024"] and [r["kode_bu"] for r in preview["diperbarui"]] == ["00000022"], preview
    assert preview["tidak_berubah"] == 1 and preview["keluar"] == [] and preview["mode"] == "tambah"
    assert db("SELECT * FROM bu_l2 ORDER BY id") == before   # pratinjau tidak menulis
    dumps_before = dumps()
    assert up2(*change, mode="tambah", simpan="true", who="l2-tambah").status_code == 403   # ada baris diperbarui: butuh Ubah
    assert up2(*change, mode="tambah", simpan="true", who="l2-ubah").status_code == 403   # Tambah selalu perlu hak Tambah
    assert dumps() == dumps_before and db("SELECT * FROM bu_l2 ORDER BY id") == before   # ditolak: tidak ada backup, tidak ada perubahan
    saved = up2(*change, mode="tambah", simpan="true", who="l2-tu").json()
    assert (saved["written"], saved["deleted"], len(saved["baru"]), len(saved["diperbarui"]), saved["tidak_berubah"]) == (2, 0, 1, 1, 1), saved
    assert dumps() == dumps_before + 1
    now = {r["kode_bu"]: r for r in db("SELECT * FROM bu_l2 WHERE tahun = 2026")}
    assert set(now) == {"00000021", "00000022", "00000023", "00000024"}   # BU lain di bulan itu dan bulan lain tidak disentuh
    assert now["00000022"]["nama_bu"] == "PT DUA BARU" and now["00000022"]["sisa_piutang"] == 2500 and now["00000022"]["id"] == ids["00000022"]
    assert now["00000021"]["id"] == ids["00000021"] and now["00000023"]["id"] == ids["00000023"] and now["00000024"]["status"] == "Belum Bayar"
    last = logs("bu_l2")[0]
    assert (last["action"], last["rows_written"], last["rows_deleted"], last["bulan"]) == ("tambah", 2, 0, "Maret"), last
    assert last["detail"]["keluar"] == [] and len(last["detail"]["masuk"]) == 1 and len(last["detail"]["diperbarui"]) == 1
    # Hanya BU baru: cukup hak Tambah.
    assert up2(("00000025", "PT LIMA", "Maret", 10, 0), mode="tambah", simpan="true", who="l2-tambah").json()["written"] == 1
    assert up2(("00000025", "PT LIMA", "Maret", 10, 0), mode="tambah", simpan="true", who="l2-tambah").json()["written"] == 0   # sama: tidak ada yang berubah
    assert up2(("00000025", "PT LIMA", "Maret", 10, 0), mode="lain").status_code == 422
    # Ganti tidak berubah: data bulan di file diganti, bulan lain tetap; BU yang tidak ada di file keluar.
    ganti = up2(("00000021", "PT SATU", "Maret", 1000, 100), mode="ganti", simpan="true").json()
    assert ganti["written"] == 1 and ganti["deleted"] == 4 and sorted(k["kode_bu"] for k in ganti["keluar"]) == ["00000022", "00000024", "00000025"], ganti

    # ------------------------------------------------------------------ L3: upload Ganti lalu Tambah
    def l3_file(*rows):
        return xlsx(L3_HEAD1, [[k, n, 2, nilai, bayar, None, None, dp, None, dit, None] for k, n, nilai, bayar, dp, dit in rows], L3_HEAD2)
    up3 = lambda *rows, who="root", **params: client.post("/api/admin/bu-l3/upload", headers=users[who], params={"tahun": 2026, "bulan": "Maret", **params}, files=l3_file(*rows))
    assert up3(("00000031", "PT E", 1000, 100, "v", None), ("00000032", "PT F", 2000, 0, None, "v"), simpan="true").json()["written"] == 2
    ids3 = {r["kode_bu"]: r["id"] for r in db("SELECT id, kode_bu FROM bu_l3 WHERE tahun = 2026")}
    change3 = [("00000032", "PT F", 2600, 100, "v", "v"), ("00000033", "PT G", 300, 0, None, None), ("00000031", "PT E", 1000, 100, "v", None)]
    preview = up3(*change3, mode="tambah").json()
    assert [r["kode_bu"] for r in preview["baru"]] == ["00000033"] and [r["kode_bu"] for r in preview["diperbarui"]] == ["00000032"], preview
    assert preview["tidak_berubah"] == 1 and preview["keluar"] == [] and len(db("SELECT 1 FROM bu_l3 WHERE tahun = 2026")) == 2
    assert up3(*change3, mode="tambah", simpan="true", who="l3-tambah").status_code == 403
    assert up3(*change3, mode="tambah", simpan="true", who="l3-tu").json()["written"] == 2
    now3 = {r["kode_bu"]: r for r in db("SELECT * FROM bu_l3 WHERE tahun = 2026")}
    assert set(now3) == {"00000031", "00000032", "00000033"} and now3["00000032"]["sisa_piutang"] == 2500 and now3["00000032"]["id"] == ids3["00000032"]
    assert now3["00000031"]["id"] == ids3["00000031"] and (now3["00000032"]["status_kepatuhan"], now3["00000032"]["kondisi_bu"]) == ("Dalam Pemantauan", "Ditemukan")
    last = logs("bu_l3")[0]
    assert (last["action"], last["rows_written"], last["rows_deleted"], last["bulan"]) == ("tambah", 2, 0, "Maret"), last
    assert up3(("00000034", "PT H", 10, 0, None, None), mode="tambah", simpan="true", who="l3-tambah").json()["written"] == 1   # BU baru saja: hak Tambah cukup
    ganti3 = up3(("00000033", "PT G", 300, 0, None, None), mode="ganti", simpan="true").json()
    assert ganti3["deleted"] == 4 and sorted(k["kode_bu"] for k in ganti3["keluar"]) == ["00000031", "00000032", "00000034"] and ganti3["masuk"] == []
    assert [r["kode_bu"] for r in db("SELECT kode_bu FROM bu_l3 WHERE tahun = 2026")] == ["00000033"]

    # ------------------------------------------------------------------ Workspace L2 (bulan Mei)
    with connect() as conn:
        for kode, nama, total, bayar in (("00000041", "PT WS SATU", 1000, 0), ("00000042", "PT WS DUA", 2000, 500)):
            conn.execute("INSERT INTO bu_l2 (tahun, bulan, kode_bu, nama_bu, total_piutang, jumlah_bayar, sisa_piutang, status) VALUES (2026, 'Mei', %s, %s, %s, %s, %s, 'Belum Bayar')",
                         (kode, nama, total, bayar, total - bayar))
        conn.execute("INSERT INTO aktivitas (jenis, kode_bu, nama_bu, tanggal) VALUES ('lapse', '00000042', 'X', '2026-02-10')")
    records = lambda jenis, who="root", **params: client.get("/api/admin/records", headers=users[who], params={"jenis": jenis, "tahun": 2026, **params})
    put = lambda who, jenis="bu_l2", upserts=(), deletes=(), bulan="Mei": client.put("/api/admin/records", headers=users[who], json={
        "tahun": 2026, "jenis": jenis, "bulan": bulan, "upserts": list(upserts), "deletes": list(deletes)})
    row = lambda kode, nama="PT BARU", total=100, bayar=0, **extra: {"kode_bu": kode, "nama_bu": nama, "jml_bulan_menunggak": 1, "total_piutang": total, "jumlah_bayar": bayar, **extra}
    mei = lambda: {r["kode_bu"]: r for r in db("SELECT * FROM bu_l2 WHERE tahun = 2026 AND bulan = 'Mei'")}

    assert records("bu_l2", "lihat", bulan="Mei").status_code == 403 and records("bu_l2", bulan="").status_code == 422
    assert [r["kode_bu"] for r in records("bu_l2", bulan="Mei").json()["rows"]] == ["00000042", "00000041"]   # Lapse tidak menyembunyikan di admin
    assert "00000042" not in [r["kode_bu"] for r in client.get("/api/bu/l2?tahun=2026&dari=Mei&sampai=Mei", headers=root).json()["rows"]]
    first = records("bu_l2", bulan="Mei").json()["rows"][0]
    assert set(first) == {"kode_bu", "nama_bu", "jml_bulan_menunggak", "total_piutang", "jumlah_bayar", "sisa_piutang", "tanggal_bayar", "status"}, first

    # Hak per tindakan: tambah baris, ubah sel, hapus baris masing-masing diperiksa di server.
    count, dumps_before = len(logs("bu_l2")), dumps()
    added = put("l2-tambah", upserts=[row("00000043", "  pt   baru ", 300, 100, sisa_piutang=999999, status="Lunas")])
    assert added.status_code == 200 and (added.json()["written"], added.json()["baru"], added.json()["diperbarui"], added.json()["deleted"]) == (1, 1, 0, 0), added.text
    new = mei()["00000043"]
    assert (new["nama_bu"], new["sisa_piutang"], new["status"]) == ("pt baru", 200, "Belum Bayar")   # sisa dan status dihitung server; nilai klien diabaikan
    assert put("l2-tambah", upserts=[row("00000041", "PT WS SATU GANTI", 1000, 0)]).status_code == 403   # mengubah baris yang ada
    assert put("l2-tambah", deletes=["00000043"]).status_code == 403 and put("l2-ubah", upserts=[row("00000044")]).status_code == 403
    assert put("l2-hapus", upserts=[row("00000044")]).status_code == 403 and put("lihat", upserts=[row("00000044")]).status_code == 403
    assert "00000044" not in mei() and mei()["00000041"]["nama_bu"] == "PT WS SATU"
    edited = put("l2-ubah", upserts=[row("00000041", "PT WS SATU GANTI", 1000, 1000, tanggal_bayar="2026-05-20")])
    assert edited.json()["diperbarui"] == 1 and (mei()["00000041"]["status"], mei()["00000041"]["sisa_piutang"]) == ("Lunas", 0) and str(mei()["00000041"]["tanggal_bayar"]) == "2026-05-20"
    n_dumps = dumps()
    same = put("l2-ubah", upserts=[row("00000041", "PT WS SATU GANTI", 1000, 1000, tanggal_bayar="2026-05-20")])
    assert same.json() == {"written": 0, "deleted": 0, "baru": 0, "diperbarui": 0, "tidak_berubah": 1} and dumps() == n_dumps   # tidak berubah: tidak ada tulis, log, backup
    assert put("l2-hapus", deletes=["00000043", "99999999"]).json()["deleted"] == 1 and "00000043" not in mei()
    assert put("l2-hapus", deletes=["99999999"]).json()["deleted"] == 0
    assert put("l2-tu", upserts=[row("00000045")], deletes=["00000044"]).status_code == 403   # hapus butuh hak Hapus walau kodenya tidak ada

    # Validasi sama dengan upload: satu baris salah = seluruh simpan ditolak, pesan per baris; tidak ada yang tertulis, backup, atau riwayat.
    n_logs, n_dumps, snapshot = len(logs("bu_l2")), dumps(), db("SELECT * FROM bu_l2 ORDER BY id")
    bad = [row("00000046", "PT OK"), row("ABC123", "PT KODE"), row("00000047", " "), row("00000048", "PT NEG", -5), row("00000049", "PT BAYAR", 100, 150),
           row("00000050", "PT TGL", tanggal_bayar="31/31/2026"), row("00000051", "PT JML", jml_bulan_menunggak=1000), row("00000046", "PT DUP"),
           row("00000052", "PT TEKS", "abc")]
    rejected = put("root", upserts=bad)
    assert rejected.status_code == 422 and len(rejected.json()["detail"]) >= 8, rejected.text
    for position in (2, 3, 4, 5, 6, 7, 8, 9):
        assert any(msg.startswith(f"Baris {position}") for msg in rejected.json()["detail"]), (position, rejected.json()["detail"])
    assert not any(msg.startswith("Baris 1:") or msg.startswith("Baris 1 ") for msg in rejected.json()["detail"])
    assert len(logs("bu_l2")) == n_logs and dumps() == n_dumps and db("SELECT * FROM bu_l2 ORDER BY id") == snapshot   # baris sah (00000046) juga tidak tertulis
    assert put("root", upserts=[row("00000046")], bulan="Bukan").status_code == 422 and put("root", upserts=[row("00000046")], bulan="").status_code == 422
    # Hapus + upsert kode yang sama = ubah (bukan hapus); BU di bulan lain tidak disentuh.
    both = put("root", upserts=[row("00000042", "PT WS DUA", 2000, 600)], deletes=["00000042"]).json()
    assert (both["diperbarui"], both["deleted"]) == (1, 0) and mei()["00000042"]["sisa_piutang"] == 1400
    assert {r["kode_bu"] for r in db("SELECT kode_bu FROM bu_l2 WHERE tahun = 2026 AND bulan = 'Maret'")} == {"00000021"}
    # Satu simpan campuran: tambah + ubah + hapus, satu transaksi, satu baris riwayat.
    n_logs = len(logs("bu_l2"))
    mixed = put("root", upserts=[row("00000053", "PT TIGA LIMA", 50, 0), row("00000041", "PT WS SATU GANTI", 1000, 900)], deletes=["00000042"]).json()
    assert (mixed["written"], mixed["baru"], mixed["diperbarui"], mixed["deleted"]) == (2, 1, 1, 1) and set(mei()) == {"00000041", "00000053"}
    last = logs("bu_l2")[0]
    assert len(logs("bu_l2")) == n_logs + 1 and (last["action"], last["source"], last["jenis"], last["bulan"], last["rows_written"], last["rows_deleted"]) == (
        "workspace", "Workspace", "bu_l2", "Mei", 2, 1), last
    assert [r["kode_bu"] for r in last["detail"]["masuk"]] == ["00000053"] and [r["kode_bu"] for r in last["detail"]["keluar"]] == ["00000042"]
    assert [r["kode_bu"] for r in last["detail"]["diperbarui"]] == ["00000041"]
    assert client.get("/api/admin/summary?tahun=2026", headers=root).json()["per_bulan"][4]["bu_l2_rows"] == 2

    # ------------------------------------------------------------------ Workspace L3 (tahun 2026, satu daftar; bulan tidak dipakai)
    with connect() as conn:
        conn.execute("INSERT INTO aktivitas (jenis, kode_bu, nama_bu, tanggal) VALUES ('lapse', '00000033', 'X', '2026-01-10')")
    assert "00000033" not in [r["kode_bu"] for r in client.get("/api/bu/l3?tahun=2026&dari=Januari&sampai=Desember", headers=root).json()["rows"]]
    assert [r["kode_bu"] for r in records("bu_l3").json()["rows"]] == ["00000033"]   # tanpa bulan; Lapse tidak menyembunyikan di admin
    assert records("bu_l3", "lihat").status_code == 403
    row3 = lambda kode, nama="PT TIGA", nilai=1000, bayar=100, **extra: {"kode_bu": kode, "nama_bu": nama, "jml_bulan_menunggak": 2, "nilai_piutang": nilai, "piutang_terbayar": bayar, **extra}
    full = row3("00000061", "PT ENAM SATU", 1000, 400, sisa_piutang=1, status_kepatuhan="Lunas", kondisi_bu="Ditemukan", tanggal_terakhir_bayar="2026-05-01")
    assert put("l3-ubah", "bu_l3", [full], bulan="").status_code == 403 and put("l3-hapus", "bu_l3", [full], bulan="").status_code == 403
    done = put("l3-tambah", "bu_l3", [full], bulan="")
    assert done.status_code == 200 and (done.json()["written"], done.json()["baru"]) == (1, 1), done.text
    got = db("SELECT * FROM bu_l3 WHERE tahun = 2026 AND kode_bu = '00000061'")[0]
    assert (got["sisa_piutang"], got["status_kepatuhan"], got["kondisi_bu"], str(got["tanggal_terakhir_bayar"])) == (600, "Lunas", "Ditemukan", "2026-05-01")
    assert put("l3-tambah", "bu_l3", [{**full, "nama_bu": "PT ENAM SATU GANTI"}], bulan="").status_code == 403
    assert put("l3-ubah", "bu_l3", [{**full, "nama_bu": "PT ENAM SATU GANTI", "piutang_terbayar": 1000}], bulan="").json()["diperbarui"] == 1
    assert db("SELECT sisa_piutang FROM bu_l3 WHERE kode_bu = '00000061'")[0]["sisa_piutang"] == 0
    bad3 = [row3("00000062"), row3("00000063", status_kepatuhan="Selesai"), row3("00000064", kondisi_bu="Hilang"), row3("00000065", bayar=2000), row3("00000066", nilai=-1),
            row3("abc"), row3("00000067", " "), row3("00000062"), row3("00000068", tanggal_terakhir_bayar="besok")]
    rejected = put("root", "bu_l3", bad3, bulan="")
    assert rejected.status_code == 422 and all(any(m.startswith(f"Baris {n}") for m in rejected.json()["detail"]) for n in range(2, 10)), rejected.text
    assert [r["kode_bu"] for r in db("SELECT kode_bu FROM bu_l3 WHERE tahun = 2026 ORDER BY kode_bu")] == ["00000033", "00000061"]
    assert put("l3-ubah", "bu_l3", deletes=["00000061"], bulan="").status_code == 403
    gone = put("l3-hapus", "bu_l3", deletes=["00000061"], bulan="").json()
    assert (gone["written"], gone["deleted"]) == (0, 1) and [r["kode_bu"] for r in db("SELECT kode_bu FROM bu_l3 WHERE tahun = 2026")] == ["00000033"]
    last = logs("bu_l3")[0]
    assert (last["action"], last["source"], last["jenis"], last["bulan"], last["rows_deleted"]) == ("workspace", "Workspace", "bu_l3", "Maret", 1), last   # bulan pencatatan upload terakhir
    assert [r["kode_bu"] for r in last["detail"]["keluar"]] == ["00000061"]
    assert client.get("/api/admin/summary?tahun=2026", headers=root).json()["bu_l3"]["bulan"] == "Maret"
    # Jenis lama tetap: workspace Tagihan masih menolak jenis yang tidak dikenal.
    assert client.put("/api/admin/records", headers=root, json={"tahun": 2026, "jenis": "ppu_pn", "bulan": "Mei"}).status_code == 422

    # Hak dihitung ulang di transaksi yang menulis: BU yang baru muncul antara pratinjau dan simpan (di sini lewat backup) membuat unggahan Tambah menjadi Ubah.
    import backend.routers.admin as admin_router

    real_backup = admin_router.backup_db

    def racing_backup(kind):
        with connect() as conn:
            conn.execute("INSERT INTO bu_l2 (tahun, bulan, kode_bu, nama_bu, total_piutang, jumlah_bayar, sisa_piutang, status) VALUES (2026, 'Agustus', '00000051', 'PT BALAP', 100, 0, 100, 'Belum Bayar')")
        return real_backup(kind)

    admin_router.backup_db = racing_backup
    try:
        late = up2(("00000051", "PT BALAP", "Agustus", 700, 0), who="l2-tambah", mode="tambah", simpan="true")
    finally:
        admin_router.backup_db = real_backup
    assert late.status_code == 403
    assert [(r["kode_bu"], r["total_piutang"]) for r in db("SELECT kode_bu, total_piutang FROM bu_l2 WHERE kode_bu = '00000051'")] == [("00000051", 100)]   # unggahan dibatalkan
    assert up2(("00000051", "PT BALAP", "Agustus", 700, 0), who="l2-tu", mode="tambah", simpan="true").status_code == 200   # dengan hak Ubah lolos

print("ok")
