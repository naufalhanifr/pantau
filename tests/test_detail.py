"""GET /api/bu/detail (modal Detail BU): rincian BU, Rincian Tunggakan per kategori, Riwayat Pemeriksaan, aturan bulan, hak, tanpa penyaring Lapse.
Jalankan: .venv/bin/python -m tests.test_detail. Data karangan."""
from tests import pg  # noqa: F401  (database uji, sebelum backend)

import os

os.environ.setdefault("PANTAU_SECRET_KEY", "kunci-uji")

from fastapi.testclient import TestClient

from backend.auth import hash_password
from backend.db import connect, init_db
from backend.main import app

init_db()
with connect() as conn:
    for username, jenis, hak in (("root", "superadmin", []), ("l2", "pegawai", ["bu_l2:lihat"]), ("l3", "pegawai", ["bu_l3:lihat"]),
                                 ("akt", "pegawai", ["aktivitas:lihat"]), ("ppu", "pegawai", ["ppu_bu:lihat"])):
        conn.execute("INSERT INTO users (username, jenis, hak, password_hash, must_change_password) VALUES (%s, %s, %s, %s, FALSE)",
                     (username, jenis, hak, hash_password("sandi-uji-1")))
    for bulan, jml, total, bayar in (("Januari", 3, 1000, 100), ("Februari", 4, 1000, 0), ("Maret", 5, 2000, 2000), ("April", 6, 500, 0)):
        conn.execute("INSERT INTO bu_l2 (tahun, bulan, kode_bu, nama_bu, jml_bulan_menunggak, total_piutang, jumlah_bayar, sisa_piutang, tanggal_bayar, status) "
                     "VALUES (2026, %s, '00000011', 'PT LAPSE', %s, %s, %s, %s, %s, %s)",
                     (bulan, jml, total, bayar, total - bayar, "2026-03-20" if bayar == total else None, "Lunas" if bayar == total else "Belum Bayar"))
    conn.execute("INSERT INTO bu_l3 (tahun, kode_bu, nama_bu, jml_bulan_menunggak, nilai_piutang, piutang_terbayar, sisa_piutang, status_kepatuhan, tanggal_terakhir_bayar, kondisi_bu) "
                 "VALUES (2026, '00000011', 'PT LAPSE', 12, 900, 300, 600, 'Dalam Pemantauan', '2026-02-02', 'Ditemukan')")
    conn.execute("INSERT INTO perusahaan VALUES ('00000012', 'PT PPU')")
    conn.execute("INSERT INTO tagihan (tahun, kode_bu, bulan, periode, peserta, nominal) VALUES (2026, '00000012', 'Maret', 'Maret', 1, 3000), (2026, '00000012', 'Mei', 'Mei', 1, 4000)")
    conn.execute("INSERT INTO pembayaran (tahun, kode_bu, bulan, periode, peserta, nominal) VALUES (2026, '00000012', 'Maret', 'Maret', 1, 1000), (2026, '00000012', 'Juni', 'Juni', 1, 500)")
    conn.execute("INSERT INTO rencana (tahun, bulan, kode_bu, nama_bu, kategori, bulan_tagih) VALUES (2026, 'Mei', '00000011', 'PT LAPSE', 'l2', '{Januari}')")
    for jenis, tanggal, hasil in (("lapangan", "2026-01-10", "Ditemukan"), ("skk", "2026-02-01", "Hadir"), ("skk", "2026-06-01", None), ("lapse", "2026-03-15", None), ("kantor", "2025-11-05", None)):
        conn.execute("INSERT INTO aktivitas (jenis, kode_bu, nama_bu, tanggal, hasil) VALUES (%s, '00000011', 'PT LAPSE', %s, %s)", (jenis, tanggal, hasil))
    conn.execute("UPDATE aktivitas SET rencana_id = (SELECT id FROM rencana LIMIT 1) WHERE jenis = 'lapangan'")

with TestClient(app) as client:
    def login(username):
        token = client.post("/api/auth/login", json={"username": username, "password": "sandi-uji-1"}).json()["token"]
        return {"Authorization": f"Bearer {token}"}

    users = {u: login(u) for u in ("root", "l2", "l3", "akt", "ppu")}
    get = lambda query, who="root": client.get(f"/api/bu/detail?tahun=2026&{query}", headers=users[who])
    body = lambda query, who="root": get(query, who).json()
    bulan = lambda rows: [r["bulan"] for r in rows]

    # Bulan: bulan_tagih (dari Rencana), rentang dari-sampai (dari BU L2/Monitoring), atau semua bulan yang ada datanya. BU yang sudah ber-Lapse (Maret) tetap terbuka.
    d = body("kode_bu=00000011&kategori=l2&bulan_tagih=Maret,Januari")
    assert d["bu"] == {"kode_bu": "00000011", "nama_bu": "PT LAPSE", "kategori": "l2", "kategori_bu": ["L2", "L3"], "bulan_tagih": ["Januari", "Maret"]}, d["bu"]
    assert bulan(d["tunggakan"]) == ["Januari", "Maret"]
    assert d["tunggakan"][0] == {"bulan": "Januari", "jml_bulan_menunggak": 3, "total_piutang": 1000, "jumlah_bayar": 100, "sisa_piutang": 900, "tanggal_bayar": None, "status": "Belum Bayar"}
    assert (d["tunggakan"][1]["status"], d["tunggakan"][1]["tanggal_bayar"]) == ("Lunas", "2026-03-20")
    assert bulan(body("kode_bu=00000011&dari=Februari&sampai=Maret")["tunggakan"]) == ["Februari", "Maret"]
    assert bulan(body("kode_bu=00000011&dari=Maret")["tunggakan"]) == ["Maret", "April"] and bulan(body("kode_bu=00000011&sampai=Februari")["tunggakan"]) == ["Januari", "Februari"]
    everything = body("kode_bu=00000011")
    assert bulan(everything["tunggakan"]) == ["Januari", "Februari", "Maret", "April"] and everything["bu"]["bulan_tagih"] == bulan(everything["tunggakan"])
    assert bulan(body("kode_bu=00000011&bulan_tagih=Mei,April&dari=Januari&sampai=Februari")["tunggakan"]) == ["April"]   # bulan_tagih menang; bulan tanpa data dilewati
    assert body("kode_bu=00000011&bulan_tagih=Mei")["tunggakan"] == [] and body("kode_bu=11&bulan_tagih=Januari")["bu"]["kode_bu"] == "00000011"   # kode dinormalkan
    # Riwayat Pemeriksaan: SEMUA aktivitas BU itu (semua jenis dan tahun), terbaru dulu, dengan id dan tautan rencana; tidak ikut rentang bulan.
    history = body("kode_bu=00000011&bulan_tagih=Januari")["aktivitas"]
    assert [(a["jenis"], a["tanggal"]) for a in history] == [("skk", "2026-06-01"), ("lapse", "2026-03-15"), ("skk", "2026-02-01"), ("lapangan", "2026-01-10"), ("kantor", "2025-11-05")]
    assert all(a["id"] for a in history) and {a["jenis"]: a["rencana_id"] is not None for a in history}["lapangan"] and history[0]["semester"] == 2 and history[2]["semester"] == 1
    assert history[0]["perlu_diisi"] is True and history[1]["perlu_diisi"] is False and history[0]["surat"] is None and history[3]["hasil"] == "Ditemukan"
    # L3: satu baris tahun itu, bulan diabaikan. PPU BU: per bulan, sisa tagihan = tagihan - pembayaran (bulan hanya bayar = negatif, sama dengan rincian Rencana).
    l3 = body("kode_bu=00000011&kategori=l3&bulan_tagih=Januari", "l3")
    assert l3["tunggakan"] == [{"jml_bulan_menunggak": 12, "nilai_piutang": 900, "piutang_terbayar": 300, "sisa_piutang": 600, "tanggal_terakhir_bayar": "2026-02-02",
                                "status_kepatuhan": "Dalam Pemantauan", "kondisi_bu": "Ditemukan"}] and l3["bu"]["bulan_tagih"] == [] and l3["bu"]["kategori"] == "l3"
    ppu = body("kode_bu=00000012&kategori=ppu_bu", "akt")
    assert ppu["tunggakan"] == [{"bulan": "Maret", "tagihan": 3000, "pembayaran": 1000, "sisa_tagihan": 2000}, {"bulan": "Mei", "tagihan": 4000, "pembayaran": 0, "sisa_tagihan": 4000},
                                {"bulan": "Juni", "tagihan": 0, "pembayaran": 500, "sisa_tagihan": -500}], ppu["tunggakan"]
    assert ppu["bu"]["nama_bu"] == "PT PPU" and ppu["bu"]["bulan_tagih"] == ["Maret", "Mei", "Juni"] and ppu["bu"]["kategori_bu"] == [] and ppu["aktivitas"] == []
    assert bulan(body("kode_bu=00000012&kategori=ppu_bu&bulan_tagih=Mei", "akt")["tunggakan"]) == ["Mei"]
    rencana_id = client.get("/api/rencana?tahun=2026&bulan=Mei", headers=users["root"]).json()["rows"][0]["id"]   # sama dengan rincian lama (kompatibel)
    assert [r["bulan"] for r in client.get(f"/api/rencana/{rencana_id}", headers=users["root"]).json()["rincian"]["rows"]] == ["Januari"] == bulan(body("kode_bu=00000011&bulan_tagih=Januari")["tunggakan"])
    # Hak: tidak lebih lebar dari endpoint lama. L2: bu_l2 atau aktivitas; L3: bu_l3 atau aktivitas; PPU BU: aktivitas.
    status = lambda kategori, who: get(f"kode_bu=00000011&kategori={kategori}", who).status_code
    assert [status(k, "l2") for k in ("l2", "l3", "ppu_bu")] == [200, 403, 403] and [status(k, "l3") for k in ("l2", "l3", "ppu_bu")] == [403, 200, 403]
    assert [status(k, "akt") for k in ("l2", "l3", "ppu_bu")] == [200, 200, 200] and [status(k, "ppu") for k in ("l2", "l3", "ppu_bu")] == [403, 403, 403]
    assert client.get("/api/bu/detail?kode_bu=00000011").status_code == 401
    # Validasi.
    for wrong in ("kode_bu=00000011&bulan_tagih=Foo", "kode_bu=00000011&dari=Foo", "kode_bu=00000011&dari=Maret&sampai=Januari", "kode_bu=00000011&kategori=l4", "kategori=l2", "kode_bu=00000011&bulan_tagih=" + "x" * 101):
        assert get(wrong).status_code == 422, wrong
    assert get("kode_bu=99999999").status_code == 404
    assert body("kode_bu=00000011&tahun=2025")["tunggakan"] == [] and get("kode_bu=00000011&tahun=1999").status_code == 422

print("ok")
