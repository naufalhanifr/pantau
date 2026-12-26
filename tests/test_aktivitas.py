"""Daftar Aktivitas semua bulan, filter hasil, aktivitas_terakhir_id, dan ubah massal (PUT /api/aktivitas/bulk). Jalankan: .venv/bin/python -m tests.test_aktivitas. Data karangan."""
from tests import pg  # noqa: F401  (database uji, sebelum backend)

import os

os.environ.setdefault("PANTAU_SECRET_KEY", "kunci-uji")

from fastapi.testclient import TestClient

from backend.auth import hash_password
from backend.db import connect, init_db
from backend.main import app

init_db()
ids = {}
with connect() as conn:
    for username, jenis, hak in (("root", "superadmin", []), ("ubah", "pegawai", ["aktivitas:lihat", "aktivitas:ubah"]), ("lihat", "pegawai", ["aktivitas:lihat"])):
        conn.execute("INSERT INTO users (username, jenis, hak, password_hash, must_change_password) VALUES (%s, %s, %s, %s, FALSE)",
                     (username, jenis, hak, hash_password("sandi-uji-1")))
    conn.execute("INSERT INTO bu_l2 (tahun, bulan, kode_bu, nama_bu, status) VALUES (2026, 'Januari', '00000101', 'PT AAA', 'Belum Bayar')")
    for key, jenis, kode, tanggal, hasil, mulai, selesai in (
            ("a1", "lapangan", "00000101", "2026-01-05", "Ditemukan", None, None), ("a2", "lapangan", "00000101", "2026-03-10", "Tidak ditemukan", None, None),
            ("a3", "lapangan", "00000101", "2026-03-10", None, None, None), ("b1", "lapangan", "00000102", "2026-02-02", "Ditemukan", None, None),
            ("c1", "lapangan", "00000103", "2026-06-01", None, None, None), ("z1", "lapangan", "00000101", "2025-12-01", "Ditemukan", None, None),
            ("d1", "kantor", "00000104", "2026-02-03", "Hadir", "09:00", "10:00"), ("d2", "kantor", "00000104", "2026-04-04", "Tidak hadir", "10:30", "11:30"),
            ("s1", "skk", "00000101", "2026-05-05", "Hadir", None, None), ("l1", "lapse", "00000105", "2026-05-06", None, None, None)):
        ids[key] = conn.execute("INSERT INTO aktivitas (jenis, kode_bu, nama_bu, tanggal, hasil, jam_mulai, jam_selesai, catatan) VALUES (%s, %s, %s, %s, %s, %s, %s, 'catatan') RETURNING id",
                                (jenis, kode, f"PT {kode[-3:]}", tanggal, hasil, mulai, selesai)).fetchone()["id"]

with TestClient(app) as client:
    def login(username):
        token = client.post("/api/auth/login", json={"username": username, "password": "sandi-uji-1"}).json()["token"]
        return {"Authorization": f"Bearer {token}"}

    root, ubah, lihat = login("root"), login("ubah"), login("lihat")
    lst = lambda jenis, **q: client.get(f"/api/aktivitas?jenis={jenis}&tahun=2026&" + "&".join(f"{k}={v}" for k, v in q.items()), headers=root)
    by_bu = lambda response: {r["kode_bu"]: r for r in response.json()["rows"]}
    row = lambda kode, jenis="lapangan", **q: by_bu(lst(jenis, **q))[kode]
    db = lambda sql, *args: connect().execute(sql, args).fetchall()

    # Setiap kunci urutan di setiap jenis, naik dan turun, semua bulan dan satu bulan: tidak boleh 500.
    from backend.services.aktivitas import SORT
    for jenis in ("lapangan", "kantor", "skk", "lapse"):
        for key in SORT:
            for direction in ("asc", "desc"):
                for bulan in ("", "Maret"):
                    assert lst(jenis, sort=key, dir=direction, bulan=bulan).status_code == 200, (jenis, key, direction, bulan)
    # Semua bulan: bulan kosong atau tanpa bulan = seluruh tahun; baris per BU, terakhir = terbaru (tanggal lalu id) di tahun itu; tahun lain tidak ikut.
    for query in ({}, {"bulan": ""}):
        everything = by_bu(lst("lapangan", **query))
        assert set(everything) == {"00000101", "00000102", "00000103"}, query
    a = row("00000101")
    assert (a["jumlah"], a["tanggal_terakhir"], a["hasil_terakhir"], a["aktivitas_terakhir_id"]) == (3, "2026-03-10", None, ids["a3"]), a
    assert (row("00000102")["hasil_terakhir"], row("00000102")["aktivitas_terakhir_id"]) == ("Ditemukan", ids["b1"])
    maret = row("00000101", bulan="Maret")
    assert (maret["jumlah"], maret["aktivitas_terakhir_id"]) == (2, ids["a3"]) and set(by_bu(lst("lapangan", bulan="Februari"))) == {"00000102"}
    assert row("00000104", "kantor")["aktivitas_terakhir_id"] == ids["d2"] and lst("lapangan", bulan="Foo").status_code == 422
    assert set(by_bu(lst("lapangan", kategori="L2"))) == {"00000101"} and set(by_bu(lst("lapangan", q="103"))) == {"00000103"}   # kategori dan q tanpa bulan
    assert lst("lapangan", sort="hasil", dir="asc").json()["rows"][0]["kode_bu"] == "00000102" and lst("lapangan", sort="tanggal", dir="desc").json()["rows"][0]["kode_bu"] == "00000103"
    paged = lst("lapangan", size=2, page=2, sort="kode_bu", dir="asc").json()
    assert (paged["total"], paged["page"], [r["kode_bu"] for r in paged["rows"]]) == (3, 2, ["00000103"])
    # SKK dan Lapse tanpa bulan: satu baris per kegiatan di seluruh tahun, bentuk tetap.
    assert [r["id"] for r in lst("skk").json()["rows"]] == [ids["s1"]] and lst("lapse").json()["total"] == 1 and "aktivitas_terakhir_id" not in lst("skk").json()["rows"][0]

    # Filter hasil (hasil_terakhir): ya|tidak|hadir|tidak_hadir|belum (belum = kosong), bisa digabung dengan bulan/kategori/q.
    codes = lambda jenis, **q: sorted(by_bu(lst(jenis, **q)))
    assert codes("lapangan", hasil="ya") == ["00000102"] and codes("lapangan", hasil="tidak") == [] and codes("lapangan", hasil="belum") == ["00000101", "00000103"]
    assert codes("lapangan", hasil="belum", bulan="Januari") == [] and codes("lapangan", hasil="ya", bulan="Januari") == ["00000101"]   # hasil terakhir DI bulan itu
    assert codes("lapangan", hasil="belum", q="101") == ["00000101"] and codes("lapangan", hasil="belum", kategori="L2") == ["00000101"]
    assert codes("kantor", hasil="tidak_hadir") == ["00000104"] and codes("kantor", hasil="hadir") == [] and codes("kantor", hasil="hadir", bulan="Februari") == ["00000104"]
    assert lst("lapangan", hasil="belum", size=1).json()["total"] == 2 and codes("skk", hasil="hadir") == ["00000101"] and lst("lapangan", hasil="x").status_code == 422

    # Ubah massal: hanya isian yang dikirim, satu transaksi, validasi per aktivitas seperti Ubah satu aktivitas, sejenis, hak Ubah, audit per aktivitas.
    bulk = lambda headers=root, **body: client.put("/api/aktivitas/bulk", headers=headers, json=body)
    snapshot = lambda: db("SELECT * FROM aktivitas ORDER BY id")
    done = bulk(ids=[ids["a1"], ids["b1"], ids["a1"]], hasil="Tidak ditemukan", tanggal="2026-04-01")
    assert done.status_code == 200 and done.json() == {"diubah": 2, "ids": [ids["a1"], ids["b1"]]}, done.text
    changed = {r["id"]: r for r in db("SELECT * FROM aktivitas WHERE id = ANY(%s)", [ids["a1"], ids["b1"]])}
    assert all((str(r["tanggal"]), r["hasil"], r["catatan"]) == ("2026-04-01", "Tidak ditemukan", "catatan") for r in changed.values()) and changed[ids["a1"]]["kode_bu"] == "00000101"
    assert [r["hasil"] for r in db("SELECT hasil FROM aktivitas WHERE id = %s", ids["a2"])] == ["Tidak ditemukan"] and str(db("SELECT tanggal FROM aktivitas WHERE id = %s", ids["a2"])[0]["tanggal"]) == "2026-03-10"
    assert len(db("SELECT 1 FROM audit_log WHERE objek = 'aktivitas' AND aksi = 'ubah' AND objek_id = ANY(%s)", [ids["a1"], ids["b1"]])) == 2
    only_hasil = bulk(ids=[ids["a1"]], hasil=None)   # hasil null = dikosongkan; isian lain tidak disentuh
    assert only_hasil.status_code == 200 and db("SELECT hasil, tanggal FROM aktivitas WHERE id = %s", ids["a1"])[0] == {"hasil": None, "tanggal": __import__("datetime").date(2026, 4, 1)}
    assert bulk(ids=[ids["d1"], ids["d2"]], jam_mulai="08:00", jam_selesai="09:30", hasil="Hadir").status_code == 200
    assert [(r["jam_mulai"], r["jam_selesai"], r["hasil"]) for r in db("SELECT jam_mulai, jam_selesai, hasil FROM aktivitas WHERE jenis = 'kantor' ORDER BY id")] == [("08:00", "09:30", "Hadir")] * 2
    assert bulk(ids=[ids["l1"]], tanggal="2026-05-07").status_code == 200 and bulk(ids=[ids["s1"]], hasil="Tidak hadir").status_code == 200
    # Penolakan: tidak ada yang tersimpan, 422 dengan pesan per aktivitas.
    with connect() as conn:
        conn.execute("UPDATE aktivitas SET jam_mulai = '10:30', jam_selesai = '11:30' WHERE id = %s", (ids["d2"],))
    before = snapshot()
    partial = bulk(ids=[ids["d1"], ids["d2"]], jam_selesai="10:00")   # d1 sah (08:00 < 10:00), d2 tidak (10:30 >= 10:00)
    assert partial.status_code == 422 and [e for e in partial.json()["detail"] if str(ids["d2"]) in e] and not [e for e in partial.json()["detail"] if f"Aktivitas {ids['d1']}:" in e]
    assert snapshot() == before
    for wrong in ({"ids": [ids["a1"]], "hasil": "Hadir"}, {"ids": [ids["a1"], ids["d1"]], "tanggal": "2026-04-02"}, {"ids": [ids["a1"], 987654], "tanggal": "2026-04-02"},
                  {"ids": [ids["a1"]], "tanggal": "1999-01-01"}, {"ids": [ids["a1"]], "tanggal": "2101-01-01"}, {"ids": [ids["a1"]], "tanggal": None}, {"ids": [ids["a1"]]},
                  {"ids": [ids["a1"]], "jam_mulai": "09:00"}, {"ids": [ids["d1"]], "jam_mulai": "09:15"}, {"ids": [ids["d1"]], "jam_mulai": None}, {"ids": [ids["l1"]], "hasil": "Ya"}, {"ids": [ids["a1"]], "hasil": "Ya"}, {"ids": [ids["a1"]], "hasil": "Tidak"},
                  {"ids": [], "tanggal": "2026-04-02"}, {"ids": list(range(1, 502)), "tanggal": "2026-04-02"}):
        assert bulk(**wrong).status_code == 422, wrong
        assert snapshot() == before, wrong
    assert bulk(ids=[ids["a1"]], tanggal="2026-04-02", headers=lihat).status_code == 403 and bulk(ids=[ids["a1"]], tanggal="2026-04-02", headers=ubah).status_code == 200
    assert client.put("/api/aktivitas/bulk", json={"ids": [1], "tanggal": "2026-04-02"}).status_code == 401
    assert client.put(f"/api/aktivitas/{ids['a1']}", headers=root, json={"kode_bu": "00000101", "tanggal": "2026-04-03"}).status_code == 200   # ubah satu tetap ada (bukan /bulk)
    # Daftar ikut berubah: a1 kini tanggal terbaru BU A, jadi baris BU memakai id dan tanggalnya.
    assert (row("00000101")["aktivitas_terakhir_id"], row("00000101")["tanggal_terakhir"]) == (ids["a1"], "2026-04-03")

    # Aktivitas bersurat aktif: BU, tanggal, dan jam terkunci (Ubah satu dan massal); hasil/catatan tetap boleh; surat dibatalkan = terbuka lagi.
    made = client.post("/api/aktivitas", headers=root, json={"jenis": "kantor", "kode_bu": "00000101", "tanggal": "2026-07-01", "jam_mulai": "09:00", "jam_selesai": "10:00"}).json()["row"]
    other = client.post("/api/aktivitas", headers=root, json={"jenis": "kantor", "kode_bu": "00000101", "tanggal": "2026-07-02", "jam_mulai": "09:00", "jam_selesai": "10:00"}).json()["row"]
    with connect() as conn:
        conn.execute("INSERT INTO bu_l2 (tahun, bulan, kode_bu, nama_bu, status) VALUES (2026, 'Januari', '00000102', 'PT BBB', 'Belum Bayar')")
        letter = conn.execute("INSERT INTO surat (jenis, aktivitas_id, kode_bu, nama_bu, tanggal_pemeriksaan, nomor_urut, periode, tanggal_surat, dibuat_oleh) "
                              "VALUES ('riktor', %s, '00000101', 'PT AAA', '2026-07-01', 7, '0726', '2026-06-30', 'root') RETURNING id", (made["id"],)).fetchone()["id"]
    put = lambda body, row_id=made["id"], who=root: client.put(f"/api/aktivitas/{row_id}", headers=who, json={"kode_bu": "00000101", "tanggal": "2026-07-01", "jam_mulai": "09:00", "jam_selesai": "10:00", **body})
    for change in ({"tanggal": "2026-07-03"}, {"jam_mulai": "09:30"}, {"jam_selesai": "11:00"}, {"kode_bu": "00000102"}):
        refused = put(change)
        assert refused.status_code == 422 and "batalkan dulu surat 7/V-03/0726" in refused.json()["detail"][0], change
    assert put({"catatan": "baru", "hasil": "Hadir"}).status_code == 200   # isian lain boleh
    for body in ({"tanggal": "2026-07-09"}, {"jam_mulai": "10:00", "jam_selesai": "11:00"}):
        assert bulk(ids=[made["id"], other["id"]], **body).status_code == 422
    assert db("SELECT tanggal FROM aktivitas WHERE id = %s", other["id"])[0]["tanggal"].isoformat() == "2026-07-02"   # satu ditolak = tidak ada yang berubah
    assert bulk(ids=[made["id"], other["id"]], hasil="Tidak hadir").status_code == 200
    assert bulk(ids=[other["id"]], tanggal="2026-07-09").status_code == 200   # aktivitas tanpa surat bebas
    assert put({"tanggal": "2026-07-01"}).status_code == 200   # isi sama: bukan perubahan
    with connect() as conn:
        conn.execute("UPDATE surat SET dibatalkan_at = now(), dibatalkan_oleh = 'root' WHERE id = %s", (letter,))
    assert put({"tanggal": "2026-07-03"}).status_code == 200

print("ok")
