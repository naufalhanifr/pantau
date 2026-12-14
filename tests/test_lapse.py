"""BU yang sudah di-Lapse tidak tampil di daftar/monitoring/pilihan BU L2 dan L3 mulai bulan Lapse (dihitung dari aktivitas; Excel admin tidak disaring).
Jalankan: .venv/bin/python -m tests.test_lapse. Data karangan."""
from tests import pg  # noqa: F401  (database uji, sebelum backend)

import os

os.environ.setdefault("PANTAU_SECRET_KEY", "kunci-uji")

from fastapi.testclient import TestClient

from backend.auth import hash_password
from backend.config import MONTHS
from backend.db import connect, init_db
from backend.main import app

init_db()
with connect() as conn:
    conn.execute("INSERT INTO users (username, jenis, hak, password_hash, must_change_password) VALUES ('root', 'superadmin', '{}', %s, FALSE)", (hash_password("sandi-uji-1"),))
    for tahun, kode, nama, months in ((2026, "00000011", "PT LAPSE MARET", ("Januari", "Februari", "Maret", "April")),
                                      (2026, "00000012", "PT BIASA", ("Januari", "Februari", "Maret", "April")),
                                      (2027, "00000017", "PT LAPSE JUNI", ("Mei", "Juni", "Juli"))):
        for bulan in months:
            conn.execute("INSERT INTO bu_l2 (tahun, bulan, kode_bu, nama_bu, total_piutang, jumlah_bayar, sisa_piutang, status) VALUES (%s, %s, %s, %s, 110, 10, 100, 'Belum Bayar')",
                         (tahun, bulan, kode, nama))
    for tahun, kode, nama in ((2026, "00000013", "PT L3 LAPSE JUNI"), (2026, "00000014", "PT L3 BIASA"), (2027, "00000018", "PT L3 LAPSE FEB"), (2025, "00000019", "PT L3 LAPSE LALU")):
        conn.execute("INSERT INTO bu_l3 (tahun, kode_bu, nama_bu, nilai_piutang, sisa_piutang) VALUES (%s, %s, %s, 500, 500)", (tahun, kode, nama))
    for jenis, kode, tanggal in (("lapse", "00000011", "2026-03-15"), ("lapse", "00000013", "2026-06-10"), ("lapse", "00000017", "2027-06-01"),
                                 ("lapse", "00000018", "2027-02-01"), ("lapse", "00000019", "2025-02-01"), ("skk", "00000012", "2026-03-02")):
        conn.execute("INSERT INTO aktivitas (jenis, kode_bu, nama_bu, tanggal) VALUES (%s, %s, 'X', %s)", (jenis, kode, tanggal))

with TestClient(app) as client:
    token = client.post("/api/auth/login", json={"username": "root", "password": "sandi-uji-1"}).json()["token"]
    root = {"Authorization": f"Bearer {token}"}
    get = lambda path: client.get(path, headers=root).json()
    l2 = lambda dari, sampai, tahun=2026: sorted(((r["kode_bu"], r["bulan"]) for r in get(f"/api/bu/l2?tahun={tahun}&dari={dari}&sampai={sampai}")["rows"]),
                                                 key=lambda r: (r[0], MONTHS.index(r[1])))
    l3 = lambda sampai, tahun=2026: sorted(r["kode_bu"] for r in get(f"/api/bu/l3?tahun={tahun}&dari=Januari&sampai={sampai}")["rows"])
    mon = lambda dari, sampai: get(f"/api/bu/monitoring?tahun=2026&dari={dari}&sampai={sampai}")

    # L2 per bulan: bulan sebelum Lapse (Maret) tetap tampil, mulai Maret hilang; BU lain tidak terpengaruh.
    assert l2("Januari", "Februari") == [("00000011", "Januari"), ("00000011", "Februari"), ("00000012", "Januari"), ("00000012", "Februari")]
    assert l2("Maret", "April") == [("00000012", "Maret"), ("00000012", "April")]
    assert [r for r in l2("Januari", "April") if r[0] == "00000011"] == [("00000011", "Januari"), ("00000011", "Februari")]
    assert l2("Mei", "Juli", 2027) == [("00000017", "Mei")]   # tahun lain: Lapse Juni 2027 hanya menyembunyikan Juni dan sesudahnya
    # L3 per tahun: tersembunyi bila ada Lapse sebelum akhir rentang (Lapse 10 Juni 2026); Lapse tahun lalu menyembunyikan seluruh tahun berikutnya.
    assert l3("Mei") == ["00000013", "00000014"] and l3("Juni") == ["00000014"] and l3("Desember") == ["00000014"]
    assert l3("Desember", 2025) == [] and l3("Januari", 2027) == ["00000018"] and l3("Februari", 2027) == []
    # Monitoring tab L2/L3: kartu, tren, top, total aktivitas; tab SKK dan Lapse tidak disaring.
    full = mon("Januari", "April")["l2"]
    assert (full["jumlah_bu"], full["total_tunggakan"]) == (2, 600) and [(t["bulan"], t["jumlah_bu"], t["tunggakan"], t["pembayaran"]) for t in full["trend"]] == [
        ("Januari", 2, 200, 20), ("Februari", 2, 200, 20), ("Maret", 1, 100, 10), ("April", 1, 100, 10)], full
    assert {t["kode_bu"]: t["tunggakan"] for t in full["top"]} == {"00000011": 200, "00000012": 400}
    late = mon("Maret", "April")
    assert (late["l2"]["jumlah_bu"], late["l2"]["total_tunggakan"], late["l2"]["total_aktivitas"]) == (1, 200, 1) and [t["kode_bu"] for t in late["l2"]["top"]] == ["00000012"]
    assert (late["lapse"]["jumlah_bu"], late["skk"]["jumlah_bu"]) == (1, 1) and [t["kode_bu"] for t in late["lapse"]["top"]] == ["00000011"]   # tab Lapse tetap memuat BU itu
    assert (mon("Januari", "Mei")["l3"]["jumlah_bu"], mon("Januari", "Juni")["l3"]["jumlah_bu"], mon("Januari", "Juni")["l3"]["total_tunggakan"]) == (2, 1, 500)
    assert [t["kode_bu"] for t in mon("Januari", "Juni")["l3"]["top"]] == ["00000014"]
    # Riwayat aktivitas BU tidak disaring; BU tetap bisa dipilih untuk aktivitas lain lewat daftar tanpa kategori.
    assert [a["jenis"] for a in get("/api/bu/aktivitas?kode_bu=00000011&tahun=2026")["rows"]] == ["lapse"]
    assert get("/api/aktivitas/bu?tahun=2026&q=lapse")["rows"] != []
    # Pilihan BU di form aktivitas (Bulan Tagih dan dropdown BU).
    assert get("/api/aktivitas/bulan?tahun=2027&kategori=l2")["rows"] == ["Mei"]
    form = lambda kategori, bulan="", tahun=2027: [r["kode_bu"] for r in get(f"/api/aktivitas/bu?tahun={tahun}&kategori={kategori}&bulan={bulan}")["rows"]]
    assert form("l2", "Mei") == ["00000017"] and form("l2", "Juni") == [] and form("l2", "Juli") == []
    assert [r["kode_bu"] for r in get("/api/aktivitas/bu?tahun=2026&kategori=l2&bulan=Maret")["rows"]] == ["00000012"]
    assert form("l3", tahun=2025) == [] and form("l3", tahun=2026) == ["00000014"]   # L3 tanpa rentang: Lapse sampai bulan berjalan
    # Rencana: kandidat dan Tambah memakai aturan yang sama; rencana yang sudah ada tidak dihapus.
    cand = lambda kategori, bulan, dari="Januari", sampai="Desember", tahun=2027: [(r["kode_bu"], r["bulan_tagih"]) for r in get(
        f"/api/rencana/kandidat?tahun={tahun}&bulan={bulan}&kategori={kategori}&dari={dari}&sampai={sampai}")["rows"]]
    assert cand("l2", "Agustus") == [("00000017", ["Mei"])] and cand("l2", "Agustus", "Juni", "Juli") == []
    assert cand("l3", "Januari") == [("00000018", [])] and cand("l3", "Februari") == []
    add = lambda kode, bulan, kategori="l3", tahun=2027, bulan_tagih=(): client.post("/api/rencana", headers=root, json={
        "tahun": tahun, "bulan": bulan, "kategori": kategori, "items": [{"kode_bu": kode, "bulan_tagih": list(bulan_tagih)}]})
    assert add("00000018", "Februari").status_code == 422 and add("00000017", "Agustus", "l2", bulan_tagih=["Juni"]).status_code == 422
    assert add("00000017", "Agustus", "l2", bulan_tagih=["Mei"]).json() == {"ditambah": 1, "dilewati": 0} and add("00000018", "Januari").json() == {"ditambah": 1, "dilewati": 0}
    with connect() as conn:
        conn.execute("INSERT INTO rencana (tahun, bulan, kode_bu, nama_bu, kategori) VALUES (2027, 'Maret', '00000018', 'PT L3 LAPSE FEB', 'l3')")   # sudah ada sebelum Lapse
    assert {r["kode_bu"] for r in get("/api/rencana?tahun=2027&bulan=Maret")["rows"]} == {"00000018"}

    # BU yang sudah ber-Lapse: rencana yang SUDAH ada tetap bisa diubah dan diperiksa (BU/bulan tidak berubah); BU/bulan ber-Lapse hanya ditolak untuk yang baru.
    with connect() as conn:
        late_id = conn.execute("SELECT id FROM rencana WHERE tahun = 2027 AND bulan = 'Maret' AND kode_bu = '00000018'").fetchone()["id"]
        june_id = conn.execute("INSERT INTO rencana (tahun, bulan, kode_bu, nama_bu, kategori, bulan_tagih) VALUES (2027, 'September', '00000017', 'PT LAPSE JUNI', 'l2', '{Juni}') RETURNING id").fetchone()["id"]
        mei_id = conn.execute("SELECT id FROM rencana WHERE tahun = 2027 AND bulan = 'Agustus' AND kode_bu = '00000017'").fetchone()["id"]
    put = lambda row_id, **body: client.put(f"/api/rencana/{row_id}", headers=root, json=body)
    base = {"kategori": "l3", "bulan": "Maret", "kode_bu": "00000018"}
    assert put(late_id, **base, jenis="lapangan").status_code == 200   # draft
    assert put(late_id, **base, jenis="lapangan", tanggal="2027-03-10").json()["aktivitas_dibuat"] == 1   # Simpan membuat aktivitas
    periksa = lambda ids, mode, **extra: client.post("/api/rencana/periksa", headers=root, json={"ids": ids, "mode": mode, "jenis": "lapangan", **extra})
    assert periksa([june_id], "draft").status_code == 200 and periksa([june_id], "simpan", tanggal="2027-09-10").json()["aktivitas_dibuat"] == 1
    assert put(june_id, kategori="l2", bulan="September", kode_bu="00000017", bulan_tagih=["Juni"], jenis="lapangan", tanggal="2027-09-12").json()["aktivitas_diubah"] == 1   # bulan tagih ber-Lapse, tetapi sudah ada; mengubah aktivitasnya
    # BU atau bulan tagih diganti ke yang ber-Lapse: ditolak. Bulan tagih yang masih sebelum Lapse (Mei) boleh.
    assert put(mei_id, kategori="l2", bulan="Agustus", kode_bu="00000017", bulan_tagih=["Juni"]).status_code == 422
    assert put(mei_id, kategori="l3", bulan="Agustus", kode_bu="00000018").status_code == 422
    assert put(mei_id, kategori="l2", bulan="Agustus", kode_bu="00000017", bulan_tagih=["Mei"], jenis="kantor").status_code == 200
    # Aktivitas BU ber-Lapse: tambah, ubah (termasuk Lapse itu sendiri), dan hapus tidak tertolak oleh penyaring daftar.
    lapse_id = get("/api/aktivitas?jenis=lapse&bulan=Februari&tahun=2027")["rows"][0]["id"]
    edit = client.put(f"/api/aktivitas/{lapse_id}", headers=root, json={"kode_bu": "00000018", "tanggal": "2027-02-01", "catatan": "revisi"})
    assert edit.status_code == 200 and edit.json()["row"]["catatan"] == "revisi", edit.text
    made = client.post("/api/aktivitas", headers=root, json={"jenis": "lapangan", "kode_bu": "00000018", "tanggal": "2027-05-05"})
    assert made.status_code == 200, made.text
    assert client.delete(f"/api/aktivitas/{made.json()['row']['id']}", headers=root).status_code == 200
    assert client.delete(f"/api/aktivitas/{lapse_id}", headers=root).status_code == 200   # menghapus Lapse: BU tampil lagi
    assert form("l3", tahun=2027) == ["00000018"]
    with connect() as conn:   # kembalikan Lapse untuk pengujian berikutnya (BU 00000018 tidak dipakai lagi di bawah)
        conn.execute("DELETE FROM rencana WHERE kode_bu = '00000018'")

    # Lapse dihapus: BU tampil lagi di semua daftar (tidak ada flag yang tertinggal).
    with connect() as conn:
        conn.execute("DELETE FROM aktivitas WHERE jenis = 'lapse' AND kode_bu IN ('00000011', '00000013', '00000017')")
    assert l2("Maret", "April") == [(k, b) for k in ("00000011", "00000012") for b in ("Maret", "April")] and l3("Desember") == ["00000013", "00000014"]
    assert mon("Maret", "April")["l2"]["jumlah_bu"] == 2 and get("/api/aktivitas/bulan?tahun=2027&kategori=l2")["rows"] == ["Mei", "Juni", "Juli"]
    assert form("l2", "Juni") == ["00000017"]
    # Excel admin tidak disaring: ringkasan per bulan tetap menghitung semua baris.
    assert get("/api/admin/summary?tahun=2026")["per_bulan"][2]["bu_l2_rows"] == 2
    # Indeks untuk NOT EXISTS per BU.
    with connect() as conn:
        assert conn.execute("SELECT 1 FROM pg_indexes WHERE indexname = 'idx_aktivitas_jenis_bu'").fetchone()

print("ok")
