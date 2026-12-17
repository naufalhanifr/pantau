"""GET /api/aktivitas/monitoring: jumlah per jenis dan per bulan, hasil pemeriksaan, Rencana vs realisasi, bulan kosong = 0, hak. Jalankan: .venv/bin/python -m tests.test_monitoring_aktivitas. Data karangan."""
from tests import pg  # noqa: F401  (database uji, sebelum backend)

import os

os.environ.setdefault("PANTAU_SECRET_KEY", "kunci-uji")

from fastapi.testclient import TestClient

from backend.auth import hash_password
from backend.db import connect, init_db
from backend.main import app

init_db()
with connect() as conn:
    for username, jenis, hak, kode in (("root", "superadmin", [], None), ("akt", "pegawai", ["aktivitas:lihat"], None), ("l2", "pegawai", ["bu_l2:lihat", "bu_l3:lihat"], None),
                                       ("akun-bu", "bu", [], "00000001")):
        conn.execute("INSERT INTO users (username, jenis, hak, kode_bu, password_hash, must_change_password) VALUES (%s, %s, %s, %s, %s, FALSE)",
                     (username, jenis, hak, kode, hash_password("sandi-uji-1")))
    rencana = {}
    for key, tahun, bulan in (("r1", 2026, "Februari"), ("r2", 2026, "Februari"), ("r3", 2026, "Maret"), ("r4", 2026, "Juli"), ("r5", 2025, "Maret")):
        rencana[key] = conn.execute("INSERT INTO rencana (tahun, bulan, kode_bu, nama_bu, kategori) VALUES (%s, %s, %s, 'X', 'l2') RETURNING id",
                                    (tahun, bulan, f"0000020{key[1]}")).fetchone()["id"]
    # (jenis, tanggal, hasil, rencana): BU yang sama boleh muncul berkali-kali, dihitung per aktivitas.
    for jenis, tanggal, hasil, rid in (
            ("lapangan", "2026-01-10", "Ditemukan", None), ("lapangan", "2026-01-20", "Tidak ditemukan", None), ("lapangan", "2026-03-05", None, None), ("lapangan", "2026-03-06", "Ditemukan", "r3"),
            ("lapangan", "2025-12-31", "Ditemukan", None), ("lapangan", "2027-01-01", "Ditemukan", None),
            ("kantor", "2026-02-03", "Hadir", "r1"), ("kantor", "2026-03-04", "Tidak hadir", None), ("kantor", "2026-03-04", None, None),
            ("skk", "2026-03-09", "Hadir", None), ("skk", "2026-06-01", None, None),
            ("lapse", "2026-03-15", None, None), ("lapse", "2026-03-16", None, None), ("lapse", "2026-12-31", None, "r4")):
        conn.execute("INSERT INTO aktivitas (jenis, kode_bu, nama_bu, tanggal, hasil, rencana_id) VALUES (%s, '00000101', 'PT SATU', %s, %s, %s)", (jenis, tanggal, hasil, rencana.get(rid)))

with TestClient(app) as client:
    def login(username):
        token = client.post("/api/auth/login", json={"username": username, "password": "sandi-uji-1"}).json()["token"]
        return {"Authorization": f"Bearer {token}"}

    akt = login("akt")
    get = lambda query="", headers=akt: client.get(f"/api/aktivitas/monitoring?tahun=2026&{query}", headers=headers)
    body = lambda query="": get(query).json()
    month = lambda data, name: next(m for m in data["per_bulan"] if m["bulan"] == name)

    # Bawaan: dari/sampai = bulan pertama dan terakhir yang punya aktivitas atau rencana; months = bulan yang punya data (untuk filter).
    full = body()
    assert full["months"] == ["Januari", "Februari", "Maret", "Juni", "Juli", "Desember"] and (full["dari"], full["sampai"]) == ("Januari", "Desember")
    assert full["per_jenis"] == {"lapangan": 4, "kantor": 3, "skk": 2, "lapse": 3}   # per aktivitas: satu BU, banyak aktivitas; tahun lain tidak ikut
    # Per bulan: setiap bulan di rentang ada, bulan tanpa aktivitas = 0, jumlahnya sama dengan per_jenis.
    assert [m["bulan"] for m in full["per_bulan"]] == ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"]
    assert month(full, "Januari") == {"bulan": "Januari", "lapangan": 2, "kantor": 0, "skk": 0, "lapse": 0}
    assert month(full, "Maret") == {"bulan": "Maret", "lapangan": 2, "kantor": 2, "skk": 1, "lapse": 2}
    assert month(full, "April") == month(full, "Agustus") | {"bulan": "April"} == {"bulan": "April", "lapangan": 0, "kantor": 0, "skk": 0, "lapse": 0}
    assert month(full, "Desember")["lapse"] == 1 and month(full, "Juni")["skk"] == 1
    assert {j: sum(m[j] for m in full["per_bulan"]) for j in ("lapangan", "kantor", "skk", "lapse")} == full["per_jenis"]
    # Hasil per aktivitas: Lapangan Ditemukan/Tidak ditemukan/Belum (kunci ya/tidak), Kantor Hadir/Tidak hadir/Belum; belum = sisanya.
    assert full["hasil"] == {"lapangan": {"ya": 2, "tidak": 1, "belum": 1}, "kantor": {"hadir": 1, "tidak_hadir": 1, "belum": 1}}
    # Rencana vs realisasi: Bulan Rencana di rentang; sudah = punya minimal satu aktivitas. Tahun lain tidak ikut.
    assert full["rencana"] == {"total": 4, "sudah": 3, "belum": 1}
    # Rentang: hanya aktivitas dan rencana dalam rentang, termasuk batas awal dan akhir bulan.
    feb_mar = body("dari=Februari&sampai=Maret")
    assert (feb_mar["dari"], feb_mar["sampai"], feb_mar["months"]) == ("Februari", "Maret", full["months"])
    assert feb_mar["per_jenis"] == {"lapangan": 2, "kantor": 3, "skk": 1, "lapse": 2} and [m["bulan"] for m in feb_mar["per_bulan"]] == ["Februari", "Maret"]
    assert feb_mar["hasil"] == {"lapangan": {"ya": 1, "tidak": 0, "belum": 1}, "kantor": {"hadir": 1, "tidak_hadir": 1, "belum": 1}}
    assert feb_mar["rencana"] == {"total": 3, "sudah": 2, "belum": 1}
    one = body("dari=Januari&sampai=Januari")
    assert one["per_jenis"] == {"lapangan": 2, "kantor": 0, "skk": 0, "lapse": 0} and one["hasil"]["kantor"] == {"hadir": 0, "tidak_hadir": 0, "belum": 0} and one["rencana"] == {"total": 0, "sudah": 0, "belum": 0}
    assert body("dari=Mei&sampai=Mei")["per_jenis"] == {"lapangan": 0, "kantor": 0, "skk": 0, "lapse": 0} and body("sampai=Februari")["dari"] == "Januari" and body("dari=Desember")["per_jenis"]["lapse"] == 1
    # Penyaring Lapse BU L2/L3 tidak berlaku: BU ber-Lapse (aktivitas Lapse) tetap dihitung di semua jenis dan bulan setelah Lapse.
    with connect() as conn:
        conn.execute("INSERT INTO bu_l2 (tahun, bulan, kode_bu, nama_bu, status) VALUES (2026, 'Januari', '00000101', 'PT SATU', 'Belum Bayar')")
    assert body()["per_jenis"] == full["per_jenis"]
    # Tahun tanpa data: rentang Januari-Desember, semua nol.
    empty = client.get("/api/aktivitas/monitoring?tahun=2024", headers=akt).json()
    assert empty["months"] == [] and (empty["dari"], empty["sampai"]) == ("Januari", "Desember") and empty["per_jenis"] == {"lapangan": 0, "kantor": 0, "skk": 0, "lapse": 0}
    assert len(empty["per_bulan"]) == 12 and empty["rencana"] == {"total": 0, "sudah": 0, "belum": 0} and empty["hasil"]["lapangan"] == {"ya": 0, "tidak": 0, "belum": 0}
    # Validasi.
    assert get("dari=Maret&sampai=Januari").status_code == 422 and get("dari=Foo").status_code == 422 and get("sampai=Foo").status_code == 422
    assert client.get("/api/aktivitas/monitoring?tahun=1999", headers=akt).status_code == 422
    # Hak: hanya Lihat menu Aktivitas (pegawai/superadmin); BU L2/L3 saja, akun luar, dan tanpa token ditolak.
    assert get(headers=login("root")).status_code == 200 and get(headers=login("l2")).status_code == 403 and get(headers=login("akun-bu")).status_code == 403
    assert client.get("/api/aktivitas/monitoring?tahun=2026").status_code == 401

print("ok")
