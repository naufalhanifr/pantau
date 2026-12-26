"""Audit perubahan data dan akun, hak workspace PPU BU per aksi, username berawalan rumus, dan token yang mati (versi + pencabutan di database).
Jalankan: .venv/bin/python -m tests.test_audit. Data karangan; butuh pg_dump (backup sebelum simpan)."""
from tests import pg  # noqa: F401  (database uji, sebelum backend)

import os
import tempfile
from pathlib import Path

os.environ.update(PANTAU_BACKUP_DIR=str(Path(tempfile.mkdtemp()) / "backup"), PANTAU_SECRET_KEY="kunci-uji")

from fastapi.testclient import TestClient

from backend.auth import hash_password
from backend.db import connect, init_db
from backend.main import app


def make_user(username, jenis="pegawai", hak=()):
    with connect() as conn:
        conn.execute("INSERT INTO users (username, jenis, hak, password_hash, must_change_password) VALUES (%s, %s, %s, %s, FALSE)",
                     (username, jenis, list(hak), hash_password("sandi-uji-1")))


def db(sql, *args):
    with connect() as conn:
        return conn.execute(sql, args).fetchall()


init_db()
make_user("root", "superadmin")
make_user("tambah", hak=["ppu_bu:tambah"])
make_user("ubah", hak=["ppu_bu:ubah"])
make_user("hapus", hak=["ppu_bu:hapus"])
make_user("tu", hak=["ppu_bu:tambah", "ppu_bu:ubah"])

with TestClient(app) as client:
    def login(username):
        response = client.post("/api/auth/login", json={"username": username, "password": "sandi-uji-1"})
        return {"Authorization": f"Bearer {response.json()['token']}"}

    users = {name: login(name) for name in ("root", "tambah", "ubah", "hapus", "tu")}
    root = users["root"]
    audits = lambda aksi, objek: db("SELECT username, data FROM audit_log WHERE aksi = %s AND objek = %s ORDER BY id DESC", aksi, objek)

    # ------------------------------------------------------------------ L2: hak workspace PPU BU per aksi (baru = tambah, berubah = ubah, dihapus = hapus)
    save = lambda who, upserts=(), deletes=(), jenis="tagihan": client.put("/api/admin/records", headers=users[who], json={
        "tahun": 2026, "jenis": jenis, "bulan": "Januari", "upserts": list(upserts), "deletes": list(deletes)})
    row = lambda kode, nama="PT SATU", peserta=1, nominal=100: {"kode_bu": kode, "nama_bu": nama, "peserta": peserta, "nominal": nominal}
    assert save("ubah", [row("00000001")]).status_code == 403          # baris baru butuh Tambah, bukan Ubah
    assert save("hapus", [row("00000001")]).status_code == 403
    assert save("tambah", [row("00000001")]).status_code == 200        # Tambah cukup untuk baris baru
    assert save("tambah", [row("00000001")]).status_code == 200        # tidak berubah: tidak butuh hak apa pun selain akses menu
    assert save("tambah", [row("00000001", nominal=200)]).status_code == 403          # berubah butuh Ubah
    assert save("tambah", [row("00000001", nama="PT SATU BARU")]).status_code == 403   # ganti nama master perusahaan butuh Ubah
    assert db("SELECT nama_bu FROM perusahaan WHERE kode_bu = '00000001'")[0]["nama_bu"] == "PT SATU"
    assert save("ubah", [row("00000001", nominal=200)]).status_code == 200
    assert save("ubah", [row("00000001", nama="PT SATU BARU", nominal=200)]).status_code == 200
    assert db("SELECT nama_bu FROM perusahaan WHERE kode_bu = '00000001'")[0]["nama_bu"] == "PT SATU BARU"
    assert save("ubah", [row("00000002", nama="PT DUA")]).status_code == 403   # baru + ubah tidak boleh lewat Ubah saja
    assert save("tu", [row("00000002", nama="PT DUA"), row("00000001", nama="PT SATU BARU", nominal=300)]).status_code == 200
    assert save("tu", deletes=["00000002"]).status_code == 403
    assert save("tambah", deletes=["00000002"]).status_code == 403
    assert save("hapus", deletes=["00000002"]).status_code == 200
    assert save("hapus", deletes=["00000099"]).status_code == 200   # kode yang tidak ada: tidak ada yang dihapus, tidak butuh hak lain
    assert save("hapus", [row("00000001", nama="PT SATU BARU", nominal=300)]).status_code == 200   # tidak berubah
    # Karyawan: kunci noka keluarga; baru/berubah/dihapus sama.
    person = lambda noka="1001", nama="BUDI", **extra: {"kode_bu": "00000001", "nama_bu": "PT SATU BARU", "noka_peserta": noka, "nama_peserta": nama, "noka_keluarga": noka,
                                                         "nama_keluarga": nama, "status": "Peserta", "bulan_menunggak": 1, "nominal_tagihan": 100, **extra}
    assert save("ubah", [person()], jenis="karyawan").status_code == 403
    assert save("tambah", [person()], jenis="karyawan").status_code == 200
    assert save("tambah", [person()], jenis="karyawan").status_code == 200
    assert save("tambah", [person(nama="BUDI X")], jenis="karyawan").status_code == 403
    assert save("tambah", [person(tanggal_bayar="05/01/2026", jumlah_bayar=100)], jenis="karyawan").status_code == 403   # pembayaran berubah
    assert save("ubah", [person(tanggal_bayar="05/01/2026", jumlah_bayar=100)], jenis="karyawan").status_code == 200
    assert save("tambah", deletes=["1001"], jenis="karyawan").status_code == 403
    assert save("hapus", deletes=["1001"], jenis="karyawan").status_code == 200

    # ------------------------------------------------------------------ M1: audit_log + import_log.username
    saved = audits("workspace", "tagihan")
    assert saved and saved[0]["username"] == "hapus" and saved[0]["data"]["tahun"] == 2026 and saved[0]["data"]["bulan"] == "Januari" and saved[0]["data"]["sumber"] == "Workspace admin"
    assert {"written", "deleted", "baru_baris", "diubah_baris", "hapus_baris"} <= set(saved[0]["data"])
    assert {r["username"] for r in db("SELECT username FROM import_log WHERE action = 'workspace'")} == {"tambah", "ubah", "tu", "hapus"}
    history = client.get("/api/admin/history?jenis=tagihan&tahun=2026", headers=root).json()["rows"]
    assert history and all(r["username"] for r in history)

    imp = lambda who="root", replace=True: client.post("/api/admin/import", headers=users[who], json={
        "tahun": 2026, "jenis": "tagihan", "replace": replace, "sheets": [{"bulan": "Februari", "source": "tagihan-uji.xlsx", "rows": [row("00000003", "PT TIGA")]}]})
    assert imp().status_code == 200
    found = audits("ganti", "tagihan")
    assert found[0]["username"] == "root" and found[0]["data"]["per_bulan"][0] == {"bulan": "Februari", "written": 1, "deleted": 0, "sumber": "tagihan-uji.xlsx"}
    assert db("SELECT username FROM import_log WHERE action = 'upload' AND source = 'tagihan-uji.xlsx'")[0]["username"] == "root"
    assert imp(replace=False).status_code == 200 and audits("tambah", "tagihan")

    # Kelola User: dicatat tanpa kata sandi atau token.
    created = client.post("/api/admin/users", headers=root, json={"username": "baru", "nama": "Baru", "hak": {"ppu_bu": {"lihat": True}}}).json()
    secret = created["password"]
    uid = created["user"]["id"]
    client.put(f"/api/admin/users/{uid}", headers=root, json={"hak": {"ppu_bu": {"lihat": True, "ubah": True}}})
    client.put(f"/api/admin/users/{uid}", headers=root, json={"aktif": False})
    client.put(f"/api/admin/users/{uid}", headers=root, json={"aktif": True})
    reset = client.post(f"/api/admin/users/{uid}/reset", headers=root).json()["password"]
    bulk = client.post("/api/admin/users/bulk", headers=root, json={"jenis": "bu", "items": [{"kode_bu": "00000031"}, {"kode_bu": "00000032"}]})
    assert bulk.status_code == 200
    changes = audits("ubah", "user")
    assert [c["data"].get("aktif") for c in changes[:2]] == [True, False] and changes[2]["data"]["hak"] == ["ppu_bu:lihat", "ppu_bu:ubah"]
    assert audits("tambah", "user")[0]["data"] == {"jenis": "bu", "jumlah": 2, "username": ["00000031", "00000032"]} and audits("tambah", "user")[1]["data"]["username"] == "baru"
    assert audits("reset_sandi", "user")[0]["data"] == {"username": "baru"}
    everything = " ".join(str(r) for r in db("SELECT data FROM audit_log")) + " ".join(str(r) for r in db("SELECT detail FROM import_log"))
    assert secret not in everything and reset not in everything and "scrypt" not in everything and "Bearer" not in everything
    assert all(r["username"] == "root" for r in db("SELECT username FROM audit_log WHERE objek = 'user'"))

    # ------------------------------------------------------------------ L3: username berawalan rumus ditolak
    for bad in ("=cmd", "+1", "-1", "@x", "a b", "a\tb", "a\rb"):
        assert client.post("/api/admin/users", headers=root, json={"username": bad, "hak": {}}).status_code == 422, bad
    assert client.post("/api/admin/users", headers=root, json={"username": "a-b@contoh.id", "hak": {}}).status_code == 200
    assert client.post("/api/admin/users/bulk", headers=root, json={"jenis": "skpd", "items": [{"username": "=SUM(1)", "skpd": "DINAS"}]}).status_code == 422

    # ------------------------------------------------------------------ L5: token_version dan pencabutan di database
    me = lambda headers: client.get("/api/auth/me", headers=headers).status_code
    victim = login("tu")
    assert me(victim) == 200
    victim_id = db("SELECT id FROM users WHERE username = 'tu'")[0]["id"]
    assert client.put(f"/api/admin/users/{victim_id}", headers=root, json={"aktif": False}).status_code == 200
    assert me(victim) == 401
    assert client.put(f"/api/admin/users/{victim_id}", headers=root, json={"aktif": True}).status_code == 200
    assert me(victim) == 401   # diaktifkan lagi: token lama tetap mati
    fresh = login("tu")
    assert me(fresh) == 200
    assert client.post(f"/api/admin/users/{victim_id}/reset", headers=root).status_code == 200 and me(fresh) == 401
    assert db("SELECT token_version FROM users WHERE username = 'tu'")[0]["token_version"] == 2   # nonaktif, reset
    with connect() as conn:   # reset menuntut ganti sandi: pulihkan untuk login berikutnya
        conn.execute("UPDATE users SET password_hash = %s, must_change_password = FALSE WHERE username = 'tu'", (hash_password("sandi-uji-1"),))
    own = login("tu")
    changed = client.post("/api/auth/password", headers=own, json={"old": "sandi-uji-1", "new": "sandi-uji-2"})
    assert changed.status_code == 200 and me(own) == 401 and me({"Authorization": f"Bearer {changed.json()['token']}"}) == 200
    assert db("SELECT token_version FROM users WHERE username = 'tu'")[0]["token_version"] == 3
    assert audits("ganti_sandi", "user")[0]["username"] == "tu"

    # Logout/refresh: token tercatat di database (bertahan setelah restart), baris kedaluwarsa dibersihkan.
    token = login("root")
    assert client.post("/api/auth/logout", headers=token).status_code == 200
    assert me(token) == 401 and len(db("SELECT 1 FROM revoked_tokens")) == 1
    token = login("root")
    refreshed = client.post("/api/auth/refresh", headers=token)
    assert refreshed.status_code == 200 and me(token) == 401 and client.post("/api/auth/refresh", headers=token).status_code == 401
    with connect() as conn:
        conn.execute("UPDATE revoked_tokens SET expires = 1")
    client.post("/api/auth/logout", headers={"Authorization": f"Bearer {refreshed.json()['token']}"})
    assert len(db("SELECT 1 FROM revoked_tokens")) == 1   # yang kedaluwarsa hilang, yang baru ada

    # L-kecil: database bermasalah saat login tidak menghabiskan kuota percobaan IP.
    import psycopg
    from backend import auth

    original = auth.connect
    auth.connect = lambda: (_ for _ in ()).throw(psycopg.OperationalError("db mati"))
    try:
        for _ in range(12):
            try:
                client.post("/api/auth/login", json={"username": "root", "password": "sandi-uji-1"})
            except psycopg.OperationalError:
                pass
    finally:
        auth.connect = original
    assert not any(auth._failed_logins.values())
    assert client.post("/api/auth/login", json={"username": "root", "password": "sandi-uji-1"}).status_code == 200

    # L8: backup "sebelum-ganti" tidak dibuat lagi dalam jeda; jenis lain tidak dibatasi; setelah jeda dibuat baru.
    from backend.services import backup
    from backend.services.backup import BACKUP_DIR, backup_db

    dumps = lambda kind: sorted(BACKUP_DIR.glob(f"pantau-{kind}-*.dump"))
    before = len(dumps("sebelum-ganti"))
    backup.BACKUP_MIN_GAP_SECONDS = 600
    first = backup_db("sebelum-ganti")
    assert backup_db("sebelum-ganti") == first == backup_db("sebelum-ganti") and len(dumps("sebelum-ganti")) == before   # yang terakhir (dari impor di atas) dipakai ulang
    assert backup_db("harian") != backup_db("harian") and len(dumps("harian")) == 2
    os.utime(first, (1, 1))   # backup terakhir dianggap lama
    assert backup_db("sebelum-ganti") != first and len(dumps("sebelum-ganti")) == before + 1
    backup.BACKUP_MIN_GAP_SECONDS = 0
    assert backup_db("sebelum-ganti") != backup_db("sebelum-ganti")
print("ok")
