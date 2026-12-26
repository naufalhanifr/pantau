"""Lewat HTTP: auth tiap endpoint, penolakan nilai rusak, backup, privasi ringkasan terbuka. Jalankan: .venv/bin/python -m tests.test_http
Butuh requirements-dev.txt. Memakai database PANTAU_TEST_DATABASE_URL (lihat tests/pg.py); butuh pg_dump dan pg_restore."""
from tests import pg  # noqa: F401  (database uji, sebelum backend)

import os
import subprocess
import tempfile
import zipfile
from io import BytesIO
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ.update(PANTAU_BACKUP_DIR=str(tmp / "backup"), PANTAU_SECRET_KEY="kunci-uji")

from datetime import datetime, timedelta, timezone

import psycopg
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from fastapi import HTTPException
from types import SimpleNamespace

from backend import auth, routers
from backend.auth import hash_password
from backend.db import connect, init_db, log_change
from backend.main import app


def ppu_file(rows) -> tuple[str, BytesIO, str]:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Gabungan"
    sheet.append(["SKPD", "Satker", "nmpst", "pisapst", "ketjnspeserta", "bulan_menunggak", "saldo"])
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    return ("PPU PN sd Oktober 2026.xlsx", buffer, "application/octet-stream")


def xlsx(sheets: dict[str, list[list]], name: str) -> tuple[str, BytesIO, str]:
    workbook = Workbook()
    workbook.remove(workbook.active)
    for title, rows in sheets.items():
        sheet = workbook.create_sheet(title)
        for row in rows:
            sheet.append(row)
    buffer = BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    return (name, buffer, "application/octet-stream")


def bu(kode="00000001", peserta=1, nominal=1000, nama="PT UJI"):
    return {"kode_bu": kode, "nama_bu": nama, "peserta": peserta, "nominal": nominal}


def make_user(username, jenis="pegawai", hak=(), **scope):
    with connect() as conn:
        conn.execute(
            "INSERT INTO users (username, jenis, hak, password_hash, must_change_password, kode_bu, skpd, satker) VALUES (%s, %s, %s, %s, FALSE, %s, %s, %s)",
            (username, jenis, list(hak), hash_password("sandi-uji-1"), scope.get("kode_bu"), scope.get("skpd"), scope.get("satker")),
        )


TUH = [f"{menu}:{aksi}" for menu in ("ppu_bu", "ppu_pn") for aksi in ("tambah", "ubah", "hapus")]
init_db()
make_user("root@contoh.id", "superadmin")
make_user("lihat-bu", hak=["ppu_bu:lihat"])
make_user("lihat-pn", hak=["ppu_pn:lihat"])
make_user("admin-data", hak=TUH)
make_user("tambah-bu", hak=["ppu_bu:tambah"])
make_user("hanya-aktivitas", hak=["aktivitas:tambah", "aktivitas:ubah", "aktivitas:hapus", "ppu_bu:lihat"])
for _name, _hak in (("admin-surat", "surat:ubah"), ("admin-user", "user:tambah"), ("admin-l2", "bu_l2:hapus")):
    make_user(_name, hak=[_hak])
make_user("00000001", "bu", kode_bu="00000001")
make_user("skpd-a", "skpd", skpd="DINAS A")

with TestClient(app) as client:
    def login(username, password="sandi-uji-1", web="pantau"):
        response = client.post("/api/auth/login", json={"username": username, "password": password, "web": web})
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['token']}"}

    # Dokumentasi otomatis mati, header keamanan terpasang, health tidak menyebut nama database.
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404, path
    page = client.get("/")
    assert "default-src 'self'" in page.headers["content-security-policy"] and "https://" not in page.text.split("</head>")[0]
    assert client.get("/api/health").json() == {"status": "ok"}

    admin = login("admin-data", web="admin")
    pegawai = login("lihat-bu")
    ppu = login("lihat-pn")
    akun_bu = login("00000001")
    akun_skpd = login("skpd-a")
    root = login("root@contoh.id", web="admin")

    # admin-pantau hanya untuk akun dengan hak Tambah/Ubah/Hapus; akun luar tidak pernah.
    for name in ("lihat-bu", "00000001", "skpd-a", "hanya-aktivitas"):   # Aktivitas tidak punya halaman admin
        denied = client.post("/api/auth/login", json={"username": name, "password": "sandi-uji-1", "web": "admin"})
        assert denied.status_code == 403 and denied.json()["detail"] == "Akun ini tidak punya akses ke admin PANTAU.", name
    for name in ("admin-surat", "admin-user", "admin-l2"):
        assert client.post("/api/auth/login", json={"username": name, "password": "sandi-uji-1", "web": "admin"}).status_code == 200, name
    assert login("hanya-aktivitas")   # tetap bisa masuk pantau
    assert client.post("/api/auth/login", json={"username": "lihat-bu", "password": "salah"}).status_code == 401

    # /me: hak per menu, lingkup akun luar, tahun tersedia.
    me = client.get("/api/auth/me", headers=akun_skpd).json()
    assert me["jenis"] == "skpd" and me["scope"] == {"kode_bu": None, "skpd": "DINAS A", "satker": None}
    assert me["hak"]["ppu_pn"] == {"lihat": True, "tambah": False, "ubah": False, "hapus": False} and not me["hak"]["ppu_bu"]["lihat"]
    assert me["years"][0] == datetime.now(timezone(timedelta(hours=7))).year and me["batas_hak"] is None
    assert all(all(v.values()) for v in client.get("/api/auth/me", headers=root).json()["hak"].values())

    # Tanpa token, token rusak, dan akun tanpa hak menu ditolak di semua endpoint data dan perubahan data.
    protected = [
        ("POST", "/api/karyawan/search", pegawai, {"bulan": "Januari"}), ("POST", "/api/karyawan/riwayat", pegawai, {"noka": "1", "bulan": "Januari"}),
        ("GET", "/api/karyawan/meta", pegawai, None), ("GET", "/api/data", pegawai, None), ("POST", "/api/ppu-pn/peserta", ppu, {"bulan": "Januari"}),
        ("GET", "/api/ppu-pn/satker", ppu, None), ("GET", "/api/ppu-pn/sebaran?bulan=Januari", ppu, None),
        ("GET", "/api/admin/summary", admin, None), ("POST", "/api/admin/import", admin, {"tahun": 2026, "jenis": "tagihan", "sheets": [{"bulan": "Januari", "rows": [bu()]}]}),
        ("GET", "/api/admin/users", root, None),
    ]
    for method, path, owner, body in protected:
        assert client.request(method, path, json=body).status_code == 401, path
        assert client.request(method, path, headers={"Authorization": "Bearer rusak"}, json=body).status_code == 401, path
        others = [token for token in (admin, pegawai, ppu, akun_bu, akun_skpd) if token is not owner]
        allowed = {
            "/api/karyawan/search": [akun_bu], "/api/karyawan/riwayat": [akun_bu], "/api/karyawan/meta": [akun_bu], "/api/data": [akun_bu],
            "/api/ppu-pn/peserta": [akun_skpd], "/api/ppu-pn/satker": [akun_skpd], "/api/ppu-pn/sebaran?bulan=Januari": [akun_skpd],
        }.get(path, [])
        for headers in others:
            expected = 200 if headers in allowed else 403
            assert client.request(method, path, headers=headers, json=body).status_code == expected, (path, headers)
        assert client.request(method, path, headers=owner, json=body).status_code == 200, path

    # Keluar mencabut token di server.
    temp = login("lihat-bu")
    assert client.post("/api/auth/logout", headers=temp).status_code == 200
    assert client.get("/api/karyawan/meta", headers=temp).status_code == 401
    assert client.get("/api/admin/summary", headers=admin).status_code == 200

    # Kelola User: akun pegawai baru wajib ganti kata sandi dulu; hak di luar batas pengelola ditolak.
    created = client.post("/api/admin/users", headers=root, json={"username": "petugas@contoh.id", "nama": "Petugas", "hak": {"ppu_bu": {"lihat": True}},
                                                                   "batas_hak": {"ppu_bu": {"lihat": True}, "user": {"tambah": True, "ubah": True}}}).json()
    assert created["user"]["hak"]["ppu_bu"]["lihat"] and created["user"]["must_change_password"]
    assert client.post("/api/admin/users", headers=root, json={"username": "PETUGAS@contoh.id"}).status_code == 422   # username unik tanpa beda huruf
    assert client.post("/api/admin/users", headers=root, json={"username": "ada spasi"}).status_code == 422
    petugas = login("petugas@contoh.id", created["password"])
    assert client.get("/api/karyawan/meta", headers=petugas).status_code == 403   # wajib ganti dulu
    assert client.post("/api/auth/password", headers=petugas, json={"old": created["password"], "new": "pendek"}).status_code == 422
    for blank in (" " * 9, "\t \n" * 4):   # hanya spasi/whitespace
        assert "hanya spasi" in client.post("/api/auth/password", headers=petugas, json={"old": created["password"], "new": blank}).json()["detail"]
    assert client.post("/api/auth/password", headers=petugas, json={"old": "salah", "new": "sandi-baru-1"}).status_code == 422
    changed = client.post("/api/auth/password", headers=petugas, json={"old": created["password"], "new": "sandi-baru-1"})
    assert changed.status_code == 200
    assert client.get("/api/karyawan/meta", headers=petugas).status_code == 401   # token lama mati bersama kata sandi lamanya
    petugas = {"Authorization": f"Bearer {changed.json()['token']}"}
    assert client.get("/api/karyawan/meta", headers=petugas).status_code == 200
    user_id = created["user"]["id"]
    # Superadmin memberi hak Kelola User dalam batas; pengelola itu tidak bisa memberi hak di luar batas atau mengubah superadmin.
    assert client.put(f"/api/admin/users/{user_id}", headers=root, json={"hak": {"ppu_bu": {"lihat": True}, "user": {"tambah": True, "ubah": True}}}).status_code == 200
    pengelola = login("petugas@contoh.id", "sandi-baru-1", web="admin")
    assert client.post("/api/admin/users", headers=pengelola, json={"username": "x", "hak": {"surat": {"lihat": True}}}).status_code == 403
    assert client.put(f"/api/admin/users/{user_id}", headers=pengelola, json={"batas_hak": None}).status_code == 403
    root_id = next(r["id"] for r in client.get("/api/admin/users", headers=root, params={"jenis": "superadmin"}).json()["rows"])
    assert client.put(f"/api/admin/users/{root_id}", headers=root, json={"aktif": False}).status_code == 422   # akun sendiri
    assert client.post(f"/api/admin/users/{root_id}/reset", headers=pengelola).status_code == 403
    assert "password_hash" not in client.get("/api/admin/users", headers=pengelola).json()["rows"][0]
    # Reset: kata sandi lama tidak berlaku lagi, wajib ganti. Nonaktif: token yang masih ada langsung ditolak.
    reset = client.post(f"/api/admin/users/{user_id}/reset", headers=root).json()["password"]
    assert client.post("/api/auth/login", json={"username": "petugas@contoh.id", "password": "sandi-baru-1"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "petugas@contoh.id", "password": reset}).json()["must_change_password"]
    assert client.put(f"/api/admin/users/{user_id}", headers=root, json={"aktif": False}).json()["user"]["aktif"] is False
    assert client.get("/api/auth/me", headers=pengelola).status_code == 401
    # Akun luar sekaligus: satu item salah = semua ditolak; username BU = Kode BU; kata sandi hanya tampil sekali.
    bulk = lambda body: client.post("/api/admin/users/bulk", headers=root, json=body)
    assert bulk({"jenis": "bu", "items": [{"kode_bu": "2"}, {"kode_bu": "x"}]}).status_code == 422
    assert bulk({"jenis": "bu", "items": [{"kode_bu": "00000001"}]}).status_code == 422   # sudah ada
    assert bulk({"jenis": "satker", "items": [{"username": "s1", "skpd": "DINAS A"}]}).status_code == 422   # Satker kosong
    made = bulk({"jenis": "bu", "items": [{"kode_bu": 2, "pic_nama": "Pak A", "pic_wa": "0812"}, {"kode_bu": "00000003"}]}).json()["akun"]
    assert [a["username"] for a in made] == ["00000002", "00000003"] and all(len(a["password"]) >= 12 for a in made)
    assert client.post("/api/auth/login", json={"username": "00000002", "password": made[0]["password"]}).json()["must_change_password"]
    assert client.put(f"/api/admin/users/{root_id}", headers=root, json={"hak": {"ppu_bu": {"lihat": True}}}).status_code == 422   # hak hanya untuk pegawai

    # Pengelola berbatas: akun buatannya mewarisi batas, dan pegawai di luar batasnya tidak bisa diubah atau direset (jalan pintas mengambil hak).
    def activate(username, temp, new="sandi-baru-123"):
        first = client.post("/api/auth/login", json={"username": username, "password": temp, "web": "admin"}).json()
        changed = client.post("/api/auth/password", headers={"Authorization": f"Bearer {first['token']}"}, json={"old": temp, "new": new})
        assert changed.status_code == 200, changed.text
        return {"Authorization": f"Bearer {changed.json()['token']}"}
    batas = {"ppu_bu": {"lihat": True}, "user": {"tambah": True, "ubah": True}}
    lim = client.post("/api/admin/users", headers=root, json={"username": "lim@contoh.id", "hak": batas, "batas_hak": batas}).json()
    lim_h = activate("lim@contoh.id", lim["password"])
    anak = client.post("/api/admin/users", headers=lim_h, json={"username": "anak@contoh.id", "hak": {"user": {"tambah": True, "ubah": True}}}).json()
    assert anak["user"]["batas_hak"] == lim["user"]["batas_hak"]   # mewarisi batas pembuatnya
    anak_h = activate("anak@contoh.id", anak["password"])
    assert client.put(f"/api/admin/users/{anak['user']['id']}", headers=anak_h, json={"hak": {"surat": {"hapus": True}}}).status_code == 403
    kuat = client.post("/api/admin/users", headers=root, json={"username": "kuat@contoh.id", "hak": {"surat": {"hapus": True}}}).json()["user"]["id"]
    assert client.post(f"/api/admin/users/{kuat}/reset", headers=lim_h).status_code == 403
    assert client.put(f"/api/admin/users/{kuat}", headers=lim_h, json={"aktif": False}).status_code == 403
    assert client.post(f"/api/admin/users/{anak['user']['id']}/reset", headers=lim_h).status_code == 200   # di dalam batas
    assert client.get("/api/auth/me", headers=anak_h).status_code == 401   # reset mematikan token lama
    # Ganti kata sandi: minimal 8 karakter untuk semua akun (akun admin juga), token lama mati, token baru langsung dipakai, refresh berjalan.
    assert client.post("/api/auth/password", headers=lim_h, json={"old": "sandi-baru-123", "new": "tujuh-7"}).status_code == 422
    ganti = client.post("/api/auth/password", headers=lim_h, json={"old": "sandi-baru-123", "new": "delapan8"})
    baru = {"Authorization": f"Bearer {ganti.json()['token']}"}
    assert client.get("/api/auth/me", headers=lim_h).status_code == 401 and client.get("/api/auth/me", headers=baru).status_code == 200
    refreshed = client.post("/api/auth/refresh", headers=baru).json()["token"]
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {refreshed}"}).status_code == 200
    assert client.get("/api/auth/me", headers=baru).status_code == 401   # refresh mencabut token lama
    # Salah kata sandi lama ikut kuota 10x per akun (kunci yang sama dengan login), lalu ganti kata sandi dan login akun itu sama-sama 429.
    lim_h = {"Authorization": f"Bearer {refreshed}"}
    auth._failed_logins.clear()
    for _ in range(10):
        assert client.post("/api/auth/password", headers=lim_h, json={"old": "salah-tebak", "new": "sandi-baru-9"}).status_code == 422
    assert client.post("/api/auth/password", headers=lim_h, json={"old": "delapan8", "new": "sandi-baru-9"}).status_code == 429
    assert client.post("/api/auth/login", json={"username": "lim@contoh.id", "password": "y"}).status_code == 429
    assert client.post("/api/auth/login", json={"username": "x", "password": "y"}).status_code == 401   # akun lain dari IP yang sama tidak ikut terkunci
    auth._failed_logins.clear()
    # Upload dibatasi ukuran dan ukuran isi zip; kata sandi tidak masuk log galat validasi.
    fake = lambda data: SimpleNamespace(file=BytesIO(data))
    try:
        routers.read_upload(fake(b"x" * 11), 10)
        raise AssertionError("harus 413")
    except HTTPException as error:
        assert error.status_code == 413
    bomb = BytesIO()
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as book:
        book.writestr("a.xml", b"0" * 5000)
    routers.MAX_UNZIPPED_BYTES = 1000
    try:
        routers.read_upload(fake(bomb.getvalue()))
        raise AssertionError("harus 413")
    except HTTPException as error:
        assert error.status_code == 413
    routers.MAX_UNZIPPED_BYTES = 200 * 1024 * 1024
    assert "unsafe-inline" not in client.get("/").headers["content-security-policy"].split("style-src")[0]

    # Nilai rusak ditolak utuh: tidak ada baris yang tersimpan.
    def upload_status(rows, jenis="tagihan", bulan="Februari"):
        return client.post("/api/admin/import", headers=admin, json={"tahun": 2026, "jenis": jenis, "sheets": [{"bulan": bulan, "rows": rows}]})

    for rows in (
        [bu(nominal="lima juta")], [bu(nominal=-5000)], [bu(kode="KODE-SALAH")], [bu(kode="123456789012345678")],
        [bu(nominal="99999999999999999999")], [bu(peserta="abc")], [bu(), bu()],
    ):
        response = upload_status(rows)
        assert response.status_code == 422, rows
        assert isinstance(response.json()["detail"], list)
    assert not [m for m in client.get("/api/admin/summary", headers=admin).json()["per_bulan"] if m["bulan"] == "Februari" and m["tagihan_rows"]]
    assert upload_status([bu(nominal="Rp 1.234.567", kode=123)]).status_code == 200

    person = {"kode_bu": "00000001", "nama_bu": "PT UJI", "noka_peserta": "1", "nama_peserta": "A", "noka_keluarga": "1", "nama_keluarga": "A", "status": "Peserta", "bulan_menunggak": 1, "nominal_tagihan": 100, "tanggal_bayar": "15/02/2026", "jumlah_bayar": 50}
    for wrong in ({"tanggal_bayar": "31/12/2026"}, {"jumlah_bayar": "abc"}, {"nominal_tagihan": -1}, {"noka_keluarga": "12345678901234"}, {"kode_bu": "x"}, {"bulan_menunggak": "tiga"}):
        assert upload_status([{**person, **wrong}], "karyawan").status_code == 422, wrong
    assert upload_status([person], "karyawan").status_code == 200
    row = client.post("/api/karyawan/search", headers=pegawai, json={"bulan": "Februari", "bayar": "nyicil"}).json()["rows"][0]
    assert row["status_bayar"] == "nyicil"
    # Setiap kunci urutan yang diizinkan, naik dan turun, tidak boleh 500 (alias SELECT di dalam ORDER BY ditolak PostgreSQL).
    from backend.services.karyawan import SORT_COLUMNS
    for key in SORT_COLUMNS:
        for direction in ("asc", "desc"):
            sorted_rows = client.post("/api/karyawan/search", headers=pegawai, json={"bulan": "Februari", "sort": key, "dir": direction})
            assert sorted_rows.status_code == 200 and sorted_rows.json()["total"] >= 1, (key, direction, sorted_rows.text)
    # % dan _ dicari sebagai huruf, bukan pola.
    assert client.post("/api/karyawan/search", headers=pegawai, json={"bulan": "Februari", "q": "%"}).json()["total"] == 0
    assert client.post("/api/karyawan/search", headers=pegawai, json={"bulan": "Februari", "q": "UJI"}).json()["total"] == 1

    # Mengganti bulan membuat backup yang bisa dibuka; percobaan yang ditolak tidak.
    backups = lambda: sorted((tmp / "backup").glob("pantau-sebelum-ganti-*.dump"))
    before = len(backups())
    assert upload_status([bu(nominal="abc")]).status_code == 422
    assert len(backups()) == before
    assert upload_status([bu(nominal=2000)]).status_code == 200
    assert len(backups()) == before + 1
    dump = subprocess.run(["pg_restore", "--data-only", "--table=tagihan", "-f", "-", str(backups()[-1])], check=True, capture_output=True, text=True).stdout
    assert "2026\t00000123\tFebruari\tFebruari\t1\t1234567" in dump, dump   # isi sebelum diganti
    assert oct(backups()[-1].stat().st_mode)[-3:] == "600"

    # Nama BU berganti di bulan baru: bulan lama tetap memakai nama lamanya.
    assert "Maret" not in {r["bulan"] for r in client.get("/api/data", headers=pegawai).json()["data"]}   # isi cache /api/data; impor berikut harus membatalkannya
    assert upload_status([bu(nominal=3000, nama="PT BARU")], bulan="Maret").status_code == 200
    data = client.get("/api/data", headers=pegawai).json()
    names = {row["bulan"]: row["nama_bu"] for row in data["data"]}
    assert names["Februari"] == "PT UJI" and names["Maret"] == "PT BARU" and data["year"] == datetime.now().year
    # Dua upload serentak, id import_log lebih kecil commit belakangan: cache /api/data tetap ikut (kunci MAX(id) + COUNT).
    months = lambda: {row["bulan"] for row in client.get("/api/data", headers=pegawai).json()["data"]}
    with connect() as slow, connect() as fast:
        slow.execute("INSERT INTO tagihan (tahun, kode_bu, bulan, periode, peserta, nominal) VALUES (2026, '00000001', 'Juni', 'Juni', 1, 42)")
        log_change(slow, "upload", "lambat", "tagihan", 2026, "Juni", 1, 0)
        log_change(fast, "upload", "cepat", "tagihan", 2026, "Juli", 0, 0)
        fast.commit()
        assert "Juni" not in months()
        slow.commit()
        assert "Juni" in months()
        slow.execute("DELETE FROM tagihan WHERE tahun = 2026 AND bulan = 'Juni'")
        log_change(slow, "hapus", "uji", "tagihan", 2026, "Juni", 0, 1)
    # Tambah saja (replace=false): baris baru (di sini tahun lain, supaya data Maret tetap) cukup hak Tambah; menimpa Kode BU yang sudah ada di bulan itu butuh Ubah.
    tambah_bu = login("tambah-bu", web="admin")
    tambah = lambda kode, headers, tahun=2026: client.post("/api/admin/import", headers=headers, json={
        "tahun": tahun, "jenis": "tagihan", "replace": False, "sheets": [{"bulan": "Maret", "rows": [bu(kode=kode, nominal=3000, nama="PT BARU")]}]}).status_code
    assert (tambah("00000001", tambah_bu), tambah("00000001", admin), tambah("00000077", tambah_bu, 2024)) == (403, 200, 200)

    # Tahun: data tahun lain terpisah; akun BU hanya melihat BU-nya.
    assert 2025 not in client.get("/api/auth/me", headers=pegawai).json()["years"]   # isi cache tahun; impor 2025 harus membatalkannya
    assert client.post("/api/admin/import", headers=admin, json={"tahun": 2025, "jenis": "tagihan", "sheets": [{"bulan": "Maret", "rows": [bu(nominal=7)]}]}).status_code == 200
    assert [r["tagihan"] for r in client.get("/api/data?tahun=2025", headers=pegawai).json()["data"]] == [7]
    assert 2025 in client.get("/api/auth/me", headers=pegawai).json()["years"]
    assert client.get("/api/data?tahun=1999", headers=pegawai).status_code == 422
    own_rows = client.get("/api/data", headers=akun_bu).json()["data"]
    assert own_rows and {r["kode_bu"] for r in own_rows} == {"00000001"}   # 00000123 tidak terlihat

    # Upload PPU PN: pratinjau tidak mengubah data, simpan mengganti bulan itu dan tercatat di riwayat dengan bulannya.
    rows = [
        ["DINAS A", "SATKER A1", "BUDI", "P", "PNS", 1, 1000], ["DINAS A", "SATKER A1", "SITI", "I", "PNS", 1, 2000], ["DINAS A", "SATKER A1", "ANDI", "A", "PNS", 1, 3000],
        ["DINAS A", "SATKER A2", "RINA", "P", "PPPK", 1, 4000], ["DINAS A", "SATKER A3", "TONO", "P", "PNS", 1, 5000],
        ["DINAS A", "SATKER A3", "TINI", "I", "PNS", 1, 6000], ["DINAS A", "SATKER A3", "TATA", "A", "PNS", 1, 7000],
        ["DINAS B", "SATKER B1", "DEDI", "P", "PNS", 1, 8000],
        ["DINAS C", "SATKER C1", "EKO", "P", "PNS", 1, 1000], ["DINAS C", "SATKER C1", "EVI", "I", "PNS", 1, 1000], ["DINAS C", "SATKER C1", "EGA", "A", "PNS", 1, 1000],
    ]
    url = "/api/admin/ppu-pn/upload?bulan=Oktober&tahun=2026"
    preview = client.post(url, headers=admin, files={"file": ppu_file(rows)}).json()
    assert preview == {"filename": "PPU PN sd Oktober 2026.xlsx", "rows": 11, "total": 39000, "bulan_file": "Oktober"}, preview
    assert client.get("/api/ppu-pn/satker", headers=ppu).json()["months"] == []
    assert client.post(url + "&simpan=true", headers=admin, files={"file": ppu_file(rows)}).json() == {"written": 11, "deleted": 0}
    assert client.post(url + "&simpan=true", files={"file": ppu_file(rows)}).status_code == 401
    bad = client.post(url + "&simpan=true", headers=admin, files={"file": ppu_file([["DINAS A", "SATKER A1", "X", "P", "PNS", 1, "abc"]])})
    assert bad.status_code == 422 and "saldo bukan angka" in bad.json()["detail"]
    log = client.get("/api/admin/history?jenis=ppu_pn", headers=admin).json()["rows"]
    assert log[0]["bulan"] == "Oktober" and log[0]["rows_written"] == 11

    # Ringkasan PPU PN: nominal lengkap untuk pegawai; akun SKPD hanya SKPD-nya, SKPD lain 404.
    summary = client.get("/api/ppu-pn/satker", headers=ppu).json()
    assert summary["skpd_totals"] == {"DINAS A": 28000, "DINAS B": 8000, "DINAS C": 3000} and summary["total_tunggakan"] == 39000
    own = client.get("/api/ppu-pn/satker", headers=akun_skpd).json()
    assert own["skpd_totals"] == {"DINAS A": 28000} and {r["skpd"] for r in own["rows"]} == {"DINAS A"}
    assert client.get("/api/ppu-pn/detail", headers=akun_skpd, params={"bulan": "Oktober", "skpd": "DINAS B"}).status_code == 404
    detail = client.get("/api/ppu-pn/detail", headers=akun_skpd, params={"bulan": "Oktober", "skpd": "DINAS A"}).json()
    assert {row["label"]: row["tunggakan"] for row in detail["per_jenis"]}["PPPK"] == 4000
    peserta = client.post("/api/ppu-pn/peserta", headers=akun_skpd, json={"bulan": "Oktober", "skpd": "DINAS B"}).json()
    assert peserta["total"] == 0
    sebaran = lambda headers, **params: client.get("/api/ppu-pn/sebaran", headers=headers, params={"bulan": "Oktober", **params}).json()
    assert sebaran(akun_skpd)["tunggakan"] == 28000 and sebaran(ppu)["tunggakan"] == 39000 and sebaran(akun_skpd, skpd="DINAS B")["peserta"] == 0
    assert [r["label"] for r in sebaran(ppu)["rows"]] == ["1 bulan", "2 bulan", "3 bulan atau lebih"]
    first = client.post("/api/ppu-pn/peserta", headers=ppu, json={"bulan": "Oktober", "skpd": "DINAS B"}).json()["rows"][0]
    assert client.post("/api/ppu-pn/riwayat", headers=akun_skpd, json={"id": first["id"]}).status_code == 404
    assert client.post("/api/ppu-pn/riwayat", headers=ppu, json={"id": first["id"]}).json()["rows"] == [{"bulan": "Oktober", "bulan_menunggak": 1, "saldo": 8000}]
    assert client.get("/api/ppu-pn/peserta").status_code == 405   # nama peserta hanya lewat POST
    # Upload banyak bulan: satu backup, dan satu bulan yang salah membatalkan semuanya.
    many = lambda sheets: client.post("/api/admin/import", headers=admin, json={"tahun": 2026, "jenis": "tagihan", "sheets": sheets})
    rows_in = lambda bulan: next(m["tagihan_rows"] for m in client.get("/api/admin/summary", headers=admin).json()["per_bulan"] if m["bulan"] == bulan)
    before = len(backups())
    bad = many([{"bulan": "April", "rows": [bu(nominal=10)]}, {"bulan": "Mei", "rows": [bu(nominal="x")]}])
    assert bad.status_code == 422 and bad.json()["detail"][0].startswith("Mei: Baris 1"), bad.json()
    assert rows_in("April") == 0 and len(backups()) == before
    assert many([{"bulan": "April", "rows": [bu(nominal=10)]}, {"bulan": "Mei", "rows": [bu(nominal=20)]}]).json() == {
        "per_bulan": [{"bulan": "April", "written": 1, "deleted": 0}, {"bulan": "Mei", "written": 1, "deleted": 0}]}
    assert rows_in("April") == rows_in("Mei") == 1 and len(backups()) == before + 1
    assert many([{"bulan": "April", "rows": []}]).status_code == 422 and many([]).status_code == 422

    # Workspace: ubah, tambah, hapus; nilai salah ditolak tanpa mengubah apa pun.
    put = lambda body: client.put("/api/admin/records", headers=admin, json=body)
    records = lambda jenis, bulan: client.get("/api/admin/records", headers=admin, params={"jenis": jenis, "bulan": bulan}).json()["rows"]
    assert put({"tahun": 2026, "jenis": "tagihan", "bulan": "Maret", "upserts": [bu(kode="00000002", nominal=500, nama="PT DUA")], "deletes": ["00000001"]}).json() == {"written": 1, "deleted": 1}
    assert [(r["kode_bu"], r["nama_bu"], r["nominal"]) for r in records("tagihan", "Maret")] == [("00000002", "PT DUA", 500)]
    assert put({"tahun": 2026, "jenis": "tagihan", "bulan": "Maret", "upserts": [bu(kode="00000002", nominal="abc")]}).status_code == 422
    assert records("tagihan", "Maret")[0]["nominal"] == 500
    assert put({"tahun": 2026, "jenis": "karyawan", "bulan": "Februari", "upserts": [{**person, "jumlah_bayar": 100}], "deletes": []}).json() == {"written": 1, "deleted": 0}
    assert records("karyawan", "Februari")[0]["jumlah_bayar"] == 100
    assert put({"tahun": 2026, "jenis": "karyawan", "bulan": "Juni", "upserts": [], "deletes": []}).json() == {"written": 0, "deleted": 0}

    # Waktu riwayat dalam WIB, apa pun zona waktu server.
    stamp = datetime.strptime(client.get("/api/admin/history?jenis=tagihan", headers=admin).json()["rows"][0]["created_at"], "%Y-%m-%d %H:%M:%S")
    assert abs(stamp - datetime.now(timezone(timedelta(hours=7))).replace(tzinfo=None)) < timedelta(minutes=2), stamp

    # Teks cari/filter maksimal 100 karakter; byte NUL ditolak 422 di satu tempat (bukan 500).
    assert client.post("/api/karyawan/search", headers=pegawai, json={"bulan": "Januari", "q": "a" * 101}).status_code == 422
    assert client.post("/api/karyawan/search", headers=pegawai, json={"bulan": "Januari", "q": "a" * 100}).status_code == 200
    assert client.post("/api/ppu-pn/peserta", headers=ppu, json={"bulan": "Oktober", "satker": "x" * 101}).status_code == 422
    assert client.get("/api/admin/users", headers=root, params={"q": "a" * 101}).status_code == 422
    for method, path, kwargs in (("GET", "/api/admin/users", {"params": {"q": "a\x00b"}}), ("GET", "/api/admin/users%00", {}),
                                 ("POST", "/api/karyawan/search", {"json": {"bulan": "Januari", "q": "a\x00b"}}),
                                 ("POST", "/api/ppu-pn/peserta", {"json": {"bulan": "Oktober", "skpd": "\x00"}})):
        response = client.request(method, path, headers=pegawai if "karyawan" in path else ppu if "ppu" in path else root, **kwargs)
        assert response.status_code == 422 and "NUL" in response.json()["detail"], (path, response.text)

    # Perpanjang sesi: token baru untuk akun yang sama.
    fresh = client.post("/api/auth/refresh", headers=pegawai).json()["token"]
    assert client.get("/api/karyawan/meta", headers=pegawai).status_code == 401   # token lama dicabut
    assert client.post("/api/auth/refresh", headers=pegawai).status_code == 401   # token lama tidak bisa di-refresh lagi
    pegawai = {"Authorization": f"Bearer {fresh}"}
    assert client.get("/api/karyawan/meta", headers=pegawai).status_code == 200

    # Template per bulan: satu sheet, baris contoh CONTOH; template yang diupload kembali tanpa diubah tidak menyimpan apa pun.
    for jenis, sheet_name, filename in (("tagihan", "Maret", "Template Tagihan Maret 2026.xlsx"), ("karyawan", "Maret", "Template Karyawan Maret 2026.xlsx"),
                                        ("ppu_pn", "Gabungan", "PPU PN sd Maret 2026.xlsx")):
        template = client.get(f"/api/admin/template?jenis={jenis}&bulan=Maret&tahun=2026", headers=admin)
        assert template.status_code == 200 and filename in template.headers["content-disposition"], jenis
        book = load_workbook(BytesIO(template.content))
        assert book.sheetnames == [sheet_name] and "CONTOH" in [c.value for c in book.active[2]], jenis
    assert client.get("/api/admin/template?jenis=tagihan&bulan=Maret", headers=pegawai).status_code == 403
    blank = client.get("/api/admin/template?jenis=karyawan&bulan=Maret", headers=admin).content
    assert client.post("/api/admin/upload", headers=admin, params={"jenis": "karyawan", "bulan": "Maret"}, files={"file": ("k.xlsx", BytesIO(blank), "x")}).status_code == 422
    tagihan_blank = client.get("/api/admin/template?jenis=tagihan&bulan=Maret", headers=admin).content
    contoh = client.post("/api/admin/upload", headers=admin, params={"jenis": "tagihan"}, files={"file": ("Tagihan.xlsx", BytesIO(tagihan_blank), "x")}).json()["sheets"][0]
    assert contoh["rows"] == [], contoh["rows"]   # baris CONTOH dibuang server sejak pratinjau
    assert client.post("/api/admin/import", headers=admin, json={"tahun": 2026, "jenis": "tagihan", "sheets": [{"bulan": "Maret", "rows": [
        {field: row[index] for field, index in contoh["mapping"].items()} for row in contoh["rows"]]}]}).status_code == 422
    ppu_blank = client.get("/api/admin/template?jenis=ppu_pn&bulan=Maret", headers=admin).content
    assert client.post("/api/admin/ppu-pn/upload?bulan=Maret&tahun=2026", headers=admin, files={"file": ("PPU PN sd Maret 2026.xlsx", BytesIO(ppu_blank), "x")}).status_code == 422
    # Karyawan: kolom wajib hilang ditolak dengan nama kolomnya.
    missing = client.post("/api/admin/upload", headers=admin, params={"jenis": "karyawan", "bulan": "Maret"},
                          files={"file": xlsx({"Maret": [["Kode BU", "Nama BU"]]}, "k.xlsx")})
    assert missing.status_code == 422 and "Noka Peserta" in missing.json()["detail"], missing.text

    # Baca Excel Tagihan/Pembayaran: kolom dan bulan dikenali dari header, format rekap dikenali.
    # Tahun data upload wajib dari form, tidak pernah dari tanggal server.
    assert client.post("/api/admin/import", headers=admin, json={"jenis": "tagihan", "sheets": [{"bulan": "Maret", "rows": [bu()]}]}).status_code == 422
    assert client.post("/api/admin/ppu-pn/upload?bulan=Maret", headers=admin, files={"file": ppu_file(rows)}).status_code == 422
    upload = lambda file, **params: client.post("/api/admin/upload", headers=admin, params=params, files={"file": file})
    sheet = upload(xlsx({"Maret": [["NO", "KODE BU", "NAMA BU", "Periode", "Peserta", "Nominal"], [1, 1, "PT A", "Maret", 3, 1000]]}, "Tagihan.xlsx"), jenis="tagihan").json()["sheets"][0]
    assert (sheet["bulan"], sheet["jenis"], sheet["mapping"]) == ("Maret", "tagihan", {"kode_bu": 1, "nama_bu": 2, "periode": 3, "peserta": 4, "nominal": 5}), sheet
    rekap = upload(xlsx({"Sheet1": [["Kode BU", "Nama BU", "Total Tagihan Januari", "Total Bayar Januari"], ["00000001", "PT A", 100, 50]]}, "rekap.xlsx"), jenis="tagihan").json()["sheets"][0]
    assert (rekap["bulan"], rekap["jenis"], rekap["mapping"]["tagihan"], rekap["mapping"]["bayar"]) == ("Januari", "rekap", 2, 3), rekap
    assert upload(("data.csv", BytesIO(b"a,b"), "text/csv"), jenis="tagihan").status_code == 422
    broken = upload(("rusak.xlsx", BytesIO(b"bukan excel"), "application/octet-stream"), jenis="tagihan")
    assert broken.status_code == 422 and "tidak dapat dibaca" in broken.json()["detail"]
    assert upload(xlsx({"Maret": [["x"]]}, "Karyawan.xlsx"), jenis="karyawan").status_code == 422   # tanpa bulan
    # Error: API menjawab pesan Indonesia yang menjelaskan langkah berikutnya; browser mendapat halaman PANTAU, bukan teks JSON.
    missing = client.get("/api/tidak-ada")
    assert missing.status_code == 404 and missing.json()["detail"].startswith("Alamat atau data"), missing.text
    page = client.get("/halaman-salah")
    assert page.status_code == 404 and page.headers["content-type"].startswith("text/html")
    assert "Halaman tidak ditemukan" in page.text and "Kode 404" in page.text and "<!--title-->" not in page.text
    assert client.get("/assets/tidak-ada.js").status_code == 404
    assert "sudah berubah" in client.get("/api/ppu-pn/peserta").json()["detail"]   # 405: halaman versi lama
    # 422 validasi: daftar {loc, msg} berpesan Indonesia per kolom; isi kiriman (input/ctx) tidak dipantulkan.
    invalid = client.post("/api/karyawan/search", headers=pegawai, json={"bulan": "Januari", "size": 7777})
    assert invalid.status_code == 422 and invalid.json()["detail"] == [{"loc": ["body", "size"], "msg": "Maksimal 100."}], invalid.text
    shapes = {
        ("size", "abc"): "Harus berupa angka.", ("q", "a" * 101): "Terlalu panjang, maksimal 100 karakter.", ("page", 0): "Minimal 1.",
    }
    for (field, value), message in shapes.items():
        got = client.post("/api/karyawan/search", headers=pegawai, json={"bulan": "Januari", field: value})
        assert got.status_code == 422 and got.json()["detail"] == [{"loc": ["body", field], "msg": message}], (field, got.text)
    nobody = client.post("/api/auth/login", json={"password": "RAHASIA-SALAH-TIPE"})
    assert nobody.status_code == 422 and nobody.json()["detail"] == [{"loc": ["body", "username"], "msg": "Wajib diisi."}], nobody.text
    assert "RAHASIA" not in client.post("/api/auth/login", json={"username": ["RAHASIA-LIST"], "password": "x"}).text
    assert client.post("/api/auth/login", content=b"{bukan json", headers={"content-type": "application/json"}).json()["detail"][0]["msg"] == "Isi permintaan tidak valid."
    huge = client.post("/api/karyawan/search", headers=pegawai, json={"bulan": "Januari", "q": "x", "page": 10 ** 40})
    assert huge.status_code == 200   # halaman di luar jangkauan dikembalikan ke halaman terakhir
    assert client.get(f"/api/aktivitas?jenis=lapangan&tahun={10 ** 30}", headers=pegawai).status_code in (403, 422)
    assert client.post("/api/karyawan/search", headers=pegawai, json={"bulan": "Bulan13"}).json()["detail"] == "Bulan tidak dikenal."
    # Pesan 422 buatan service tidak memantulkan nilai kiriman (kolom urut, bulan, tahun, status, jenis, hak, username).
    for method, path, kwargs in (
        ("POST", "/api/karyawan/search", {"headers": pegawai, "json": {"bulan": "Januari", "sort": "ZZBOCOR1"}}),
        ("POST", "/api/karyawan/search", {"headers": pegawai, "json": {"bulan": "ZZBOCOR2"}}),
        ("POST", "/api/ppu-pn/peserta", {"headers": ppu, "json": {"bulan": "Oktober", "sort": "ZZBOCOR3"}}),
        ("GET", "/api/aktivitas", {"headers": root, "params": {"jenis": "lapangan", "sort": "ZZBOCOR4"}}),
        ("GET", "/api/bu/l2", {"headers": root, "params": {"status": "ZZBOCOR5"}}),
        ("GET", "/api/bu/l2", {"headers": root, "params": {"jenis": "ZZBOCOR6"}}),
        ("GET", "/api/bu/l2", {"headers": root, "params": {"dari": "ZZBOCOR7"}}),
        ("GET", "/api/bu/l3", {"headers": root, "params": {"tahun": 1234567}}),
        ("POST", "/api/admin/users", {"headers": root, "json": {"username": "ZZBOCOR8", "hak": {"zzbocor9": {"lihat": True}}}}),
        ("POST", "/api/admin/users", {"headers": root, "json": {"username": "=ZZBOCOR10"}}),
        ("POST", "/api/admin/users/bulk", {"headers": root, "json": {"jenis": "bu", "items": [{"kode_bu": "ZZBOCOR11"}]}}),
        ("POST", "/api/admin/users/bulk", {"headers": root, "json": {"jenis": "skpd", "items": [{"username": "+ZZBOCOR12", "skpd": "A"}]}}),
    ):
        response = client.request(method, path, **kwargs)
        assert response.status_code == 422 and "ZZBOCOR" not in response.text and "1234567" not in response.text, (path, response.status_code, response.text)
    # Header Authorization: dua spasi atau tanpa skema = 401 di endpoint nyata.
    assert client.get("/api/karyawan/meta", headers={"Authorization": pegawai["Authorization"].replace("Bearer ", "Bearer  ")}).status_code == 401
    assert client.get("/api/karyawan/meta", headers={"Authorization": pegawai["Authorization"].removeprefix("Bearer ")}).status_code == 401
    assert client.get("/shared/error.html").text.count("PANTAU sedang tidak tersedia") == 1   # halaman nginx saat backend mati
    import backend.routers.monitoring as monitoring_router
    import backend.services.records as records_service
    original_summary, original_page = records_service.month_summary, monitoring_router.render_page

    def locked(*_):
        raise psycopg.OperationalError("database tidak tersedia")
    try:
        with TestClient(app, raise_server_exceptions=False) as quiet:
            records_service.month_summary = lambda *_: 1 / 0
            crash = quiet.get("/api/admin/summary", headers=admin)
            assert crash.status_code == 500 and crash.json()["detail"].startswith("Terjadi kesalahan di server"), crash.text
            records_service.month_summary = locked
            busy = quiet.get("/api/admin/summary", headers=admin)
            assert busy.status_code == 503 and busy.headers["retry-after"] == "5" and "tidak bisa dihubungi" in busy.json()["detail"]
            monitoring_router.render_page = lambda path: 1 / 0
            broken_page = quiet.get("/")
            assert broken_page.status_code == 500 and "Terjadi kesalahan di server" in broken_page.text
    finally:
        records_service.month_summary, monitoring_router.render_page = original_summary, original_page
print("ok")
