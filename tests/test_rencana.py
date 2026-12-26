"""Rencana Pemeriksaan lewat HTTP: tambah massal, unique, draft vs simpan, validasi kantor, transaksi massal, kunci BU, hapus. Jalankan: .venv/bin/python -m tests.test_rencana
Data karangan."""
from tests import pg  # noqa: F401  (database uji, sebelum backend)

import os

os.environ.setdefault("PANTAU_SECRET_KEY", "kunci-uji")

from fastapi.testclient import TestClient

from backend.auth import hash_password
from backend.db import connect, init_db
from backend.main import app


def make_user(username, jenis="pegawai", hak=()):
    with connect() as conn:
        conn.execute("INSERT INTO users (username, jenis, hak, password_hash, must_change_password) VALUES (%s, %s, %s, %s, FALSE)",
                     (username, jenis, list(hak), hash_password("sandi-uji-1")))


init_db()
make_user("root", "superadmin")
make_user("lihat", hak=["aktivitas:lihat"])
make_user("tambah", hak=["aktivitas:lihat", "aktivitas:tambah"])
make_user("ubah", hak=["aktivitas:lihat", "aktivitas:ubah"])
make_user("hapus", hak=["aktivitas:lihat", "aktivitas:hapus"])
make_user("l2-saja", hak=["bu_l2:lihat"])
with connect() as conn:
    l2 = [("Januari", "00000001", "PT SATU"), ("Maret", "00000001", "PT SATU BARU"), ("Januari", "00000002", "PT DUA"), ("Mei", "00000002", "PT DUA"),
          ("Juni", "00000005", "PT LIMA")]
    for bulan, kode, nama in l2:
        conn.execute("INSERT INTO bu_l2 (tahun, bulan, kode_bu, nama_bu, status) VALUES (2026, %s, %s, %s, 'Belum Bayar')", (bulan, kode, nama))
    conn.execute("INSERT INTO bu_l2 (tahun, bulan, kode_bu, nama_bu, status) VALUES (2025, 'Januari', '00000008', 'PT TAHUN LALU', 'Belum Bayar')")
    conn.execute("INSERT INTO bu_l3 (tahun, kode_bu, nama_bu, status_kepatuhan) VALUES (2026, '00000001', 'PT SATU', 'Lunas'), (2026, '00000003', 'PT TIGA', NULL)")
    conn.execute("INSERT INTO perusahaan VALUES ('00000009', 'PT TAGIHAN'), ('00000006', 'PT ENAM')")
    conn.execute("INSERT INTO tagihan (tahun, kode_bu, bulan, periode, peserta, nominal) VALUES (2026, '00000009', 'Maret', 'Maret', 3, 3000), "
                 "(2026, '00000009', 'Mei', 'Mei', 4, 4000), (2026, '00000006', 'Maret', 'Maret', 1, 100)")

with TestClient(app) as client:
    def login(username):
        token = client.post("/api/auth/login", json={"username": username, "password": "sandi-uji-1"}).json()["token"]
        return {"Authorization": f"Bearer {token}"}

    root, lihat, tambah, ubah, hapus, l2_saja = (login(u) for u in ("root", "lihat", "tambah", "ubah", "hapus", "l2-saja"))
    get = lambda path, headers=root: client.get(path, headers=headers)
    count = lambda sql, *args: connect().execute(sql, args).fetchone()["n"]

    # Kandidat: semua BU unik di rentang bulan tagih, dengan bulan tagihnya; L3 abaikan rentang; sumber PPU BU = tagihan.
    cand = lambda kategori, dari="Januari", sampai="Desember", bulan="Februari": get(
        f"/api/rencana/kandidat?tahun=2026&bulan={bulan}&kategori={kategori}&dari={dari}&sampai={sampai}")
    rows = cand("l2", "Januari", "Maret").json()["rows"]
    assert rows == [{"kode_bu": "00000002", "nama_bu": "PT DUA", "bulan_tagih": ["Januari"], "sudah": False},
                    {"kode_bu": "00000001", "nama_bu": "PT SATU BARU", "bulan_tagih": ["Januari", "Maret"], "sudah": False}], rows   # nama bulan terakhir
    assert [r["kode_bu"] for r in cand("l2").json()["rows"]] == ["00000002", "00000005", "00000001"]
    assert cand("l3", "Mei", "Mei").json()["rows"] == [{"kode_bu": "00000001", "nama_bu": "PT SATU", "bulan_tagih": [], "sudah": False},
                                                       {"kode_bu": "00000003", "nama_bu": "PT TIGA", "bulan_tagih": [], "sudah": False}]
    assert [(r["kode_bu"], r["bulan_tagih"]) for r in cand("ppu_bu", "Maret", "Mei").json()["rows"]] == [("00000006", ["Maret"]), ("00000009", ["Maret", "Mei"])]
    assert cand("l2", "Maret", "Januari").status_code == 422 and cand("l4").status_code == 422 and cand("l2", dari="Foo").status_code == 422

    # Tambah massal: BU yang sudah ada dilewati; satu BU boleh di bulan rencana lain; BU/bulan tagih yang tidak ada ditolak semua.
    add = lambda items, kategori="l2", bulan="Februari", headers=root, tahun=2026: client.post(
        "/api/rencana", headers=headers, json={"tahun": tahun, "bulan": bulan, "kategori": kategori, "items": items})
    items = [{"kode_bu": "00000001", "bulan_tagih": ["Maret", "Januari", "Maret"]}, {"kode_bu": 2, "bulan_tagih": ["Januari"]}]
    assert add(items).json() == {"ditambah": 2, "dilewati": 0}
    assert add(items + [{"kode_bu": "00000005", "bulan_tagih": ["Juni"]}]).json() == {"ditambah": 1, "dilewati": 2}
    assert add([{"kode_bu": "00000001", "bulan_tagih": ["Januari"]}, {"kode_bu": "00000001", "bulan_tagih": ["Maret"]}], bulan="April").json() == {"ditambah": 1, "dilewati": 0}
    for wrong in ([{"kode_bu": "99999999", "bulan_tagih": ["Januari"]}], [{"kode_bu": "00000001", "bulan_tagih": ["Mei"]}], [{"kode_bu": "00000001"}],
                  [{"kode_bu": "00000008", "bulan_tagih": ["Januari"]}], [{"kode_bu": "00000001", "bulan_tagih": ["Foo"]}]):
        before = count("SELECT COUNT(*) AS n FROM rencana")
        assert add(wrong, bulan="Agustus").status_code == 422 and count("SELECT COUNT(*) AS n FROM rencana") == before, wrong
    mixed = add([{"kode_bu": "00000001", "bulan_tagih": ["Januari"]}, {"kode_bu": "99999999", "bulan_tagih": ["Januari"]}], bulan="Agustus")
    assert mixed.status_code == 422 and len(mixed.json()["detail"]) == 1 and count("SELECT COUNT(*) AS n FROM rencana WHERE bulan = 'Agustus'") == 0   # satu salah, batal semua
    assert add([{"kode_bu": "00000003"}, {"kode_bu": "00000001", "bulan_tagih": ["Mei"]}], "l3", "Februari").json() == {"ditambah": 1, "dilewati": 1}   # L3: bulan tagih diabaikan; BU 1 sudah di rencana Februari
    assert add([{"kode_bu": "00000009", "bulan_tagih": ["Maret", "Mei"]}], "ppu_bu").json() == {"ditambah": 1, "dilewati": 0}
    assert add([{"kode_bu": "00000009", "bulan_tagih": ["Januari"]}], "ppu_bu", "Maret").status_code == 422
    assert add(items, bulan="Foo").status_code == 422 and add([], ).status_code == 422 and add(items, tahun=1999).status_code == 422
    assert add(items, headers=lihat).status_code == 403 and add(items, headers=ubah).status_code == 403 and add(items, headers=l2_saja).status_code == 403
    cand_feb = {r["kode_bu"]: r["sudah"] for r in cand("l2").json()["rows"]}
    assert cand_feb == {"00000002": True, "00000005": True, "00000001": True}
    assert not any(r["sudah"] for r in cand("l2", bulan="Maret").json()["rows"])
    assert count("SELECT COUNT(*) AS n FROM audit_log WHERE objek = 'rencana' AND aksi = 'tambah'") == 6

    # Daftar per bulan: filter cari, kategori, status; bulan tagih urut kalender.
    lst = lambda **q: get("/api/rencana?tahun=2026&" + "&".join(f"{k}={v}" for k, v in {"bulan": "Februari", **q}.items()))
    rows = lst().json()["rows"]
    assert {r["kode_bu"] for r in rows} == {"00000001", "00000002", "00000005", "00000003", "00000009"}, rows
    assert len(rows) == 5
    assert {(r["kode_bu"], r["kategori"]): (r["bulan_tagih"], r["status"]) for r in rows}[("00000001", "l2")] == (["Januari", "Maret"], "belum")
    assert [r["kode_bu"] for r in lst(q="dua").json()["rows"]] == ["00000002"] and [r["kode_bu"] for r in lst(q="00000009").json()["rows"]] == ["00000009"]
    assert [r["kode_bu"] for r in lst(kategori="l3").json()["rows"]] == ["00000003"] and lst(kategori="l4").status_code == 422
    assert lst(status="draft").json()["rows"] == [] and len(lst(status="belum").json()["rows"]) == 5 and lst(status="x").status_code == 422
    assert get("/api/rencana?tahun=2026&bulan=Foo").status_code == 422 and get("/api/rencana?tahun=2026").status_code == 422
    assert get("/api/rencana?tahun=2026&bulan=Februari", l2_saja).status_code == 403 and lst(q="x" * 101).status_code == 422
    ids = {r["kode_bu"]: r["id"] for r in rows}
    satu, dua, lima, tiga, tagihan = (ids[k] for k in ("00000001", "00000002", "00000005", "00000003", "00000009"))

    # Periksa: draft menyimpan Jenis/Tanggal/Jam di rencana (status Draft); aktivitas belum ada.
    period = lambda body, headers=root: client.post("/api/rencana/periksa", headers=headers, json=body)
    r = period({"ids": [satu, dua], "jenis": "lapangan", "mode": "draft"})
    assert r.status_code == 200 and r.json()["aktivitas_dibuat"] == 0 and {x["status"] for x in r.json()["rows"]} == {"draft"}
    assert count("SELECT COUNT(*) AS n FROM aktivitas") == 0
    r = period({"ids": [satu], "jenis": "kantor", "mode": "draft", "tanggal": "2026-02-05", "jam_mulai": "09:00"})
    assert r.status_code == 200 and (r.json()["rows"][0]["tanggal"], r.json()["rows"][0]["jam_mulai"]) == ("2026-02-05", "09:00")   # draft boleh sebagian
    for wrong in ({"jam_mulai": "09:15"}, {"jam_mulai": "10:00", "jam_selesai": "09:30"}, {"jenis": "lapangan", "jam_mulai": "09:00"}, {"tanggal": "1900-01-01"}):
        assert period({"ids": [satu], "jenis": "kantor", "mode": "draft", **wrong}).status_code == 422, wrong
    assert period({"ids": [satu], "mode": "draft"}).status_code == 422 and period({"ids": [], "jenis": "skk", "mode": "draft"}).status_code == 422
    assert [x["status"] for x in lst(status="draft").json()["rows"]] == ["draft", "draft"]

    # Simpan: validasi seperti form aktivitas (tanggal wajib; kantor wajib jam, selesai > mulai); satu salah = batal semua.
    for wrong in ({"jenis": "lapangan"}, {"jenis": "kantor", "tanggal": "2026-02-05"}, {"jenis": "kantor", "tanggal": "2026-02-05", "jam_mulai": "10:00", "jam_selesai": "10:00"},
                  {"jenis": "lapangan", "tanggal": "2026-02-05", "jam_mulai": "09:00"}, {"jenis": "skk", "tanggal": "2101-01-01"}):
        bad = period({"ids": [satu, dua], "mode": "simpan", **wrong})
        assert bad.status_code == 422 and count("SELECT COUNT(*) AS n FROM aktivitas") == 0, wrong
    with connect() as conn:   # BU sudah hilang dari semua daftar: pesan per baris, rencana lain ikut batal
        ghost = conn.execute("INSERT INTO rencana (tahun, bulan, kode_bu, nama_bu, kategori) VALUES (2026, 'Februari', '00000777', 'PT HANTU', 'l2') RETURNING id").fetchone()["id"]
    bad = period({"ids": [satu, ghost, 987654], "jenis": "lapangan", "tanggal": "2026-02-05", "mode": "simpan"})
    assert bad.status_code == 422 and len(bad.json()["detail"]) == 2 and "00000777" in " ".join(bad.json()["detail"]) and "987654" in " ".join(bad.json()["detail"]), bad.json()
    assert count("SELECT COUNT(*) AS n FROM aktivitas") == 0 and count("SELECT COUNT(*) AS n FROM rencana WHERE jenis IS NOT NULL") == 2   # draft tetap
    ok = period({"ids": [satu, dua, satu], "jenis": "lapangan", "tanggal": "2026-03-05", "mode": "simpan"})
    assert ok.status_code == 200 and ok.json()["aktivitas_dibuat"] == 2, ok.text
    done = {x["kode_bu"]: x for x in ok.json()["rows"]}
    assert done["00000001"]["status"] == "dijadwalkan" and done["00000001"]["jenis"] is None and done["00000001"]["tanggal"] is None   # draft dikosongkan
    assert [(a["jenis"], a["tanggal"]) for a in done["00000001"]["aktivitas"]] == [("lapangan", "2026-03-05")]
    link = connect().execute("SELECT kode_bu, nama_bu, hasil, catatan, rencana_id, jenis FROM aktivitas ORDER BY id").fetchall()
    assert [(a["kode_bu"], a["hasil"], a["catatan"], a["rencana_id"], a["jenis"]) for a in link] == [("00000001", None, "", satu, "lapangan"), ("00000002", None, "", dua, "lapangan")]
    month = get("/api/aktivitas?jenis=lapangan&tahun=2026&bulan=Maret").json()["rows"]
    assert {r["kode_bu"] for r in month} == {"00000001", "00000002"}   # tanggal di luar Bulan Rencana boleh; muncul di sub menu jenisnya
    # Satu rencana boleh punya beberapa aktivitas, jenis sama pun; Kantor butuh jam.
    again = period({"ids": [satu, lima], "jenis": "kantor", "tanggal": "2026-04-07", "jam_mulai": "13:00", "jam_selesai": "15:00", "mode": "simpan"}).json()
    assert [(a["jenis"], a["tanggal"]) for a in {x["kode_bu"]: x for x in again["rows"]}["00000001"]["aktivitas"]] == [("lapangan", "2026-03-05"), ("kantor", "2026-04-07")]
    # Jenis, tanggal, dan jam yang sama dengan aktivitas rencana itu = duplikat (klik ganda): 409, tidak ada yang tersimpan; tanggal lain boleh.
    duplicate = period({"ids": [satu, lima], "jenis": "lapangan", "tanggal": "2026-03-05", "mode": "simpan"})
    assert duplicate.status_code == 409 and "00000001" in duplicate.json()["detail"][0] and count("SELECT COUNT(*) AS n FROM aktivitas WHERE rencana_id = %s", lima) == 1
    assert period({"ids": [satu], "jenis": "lapangan", "tanggal": "2026-03-06", "mode": "simpan"}).json()["aktivitas_dibuat"] == 1
    assert count("SELECT COUNT(*) AS n FROM aktivitas WHERE rencana_id = %s", satu) == 3
    assert [x["status"] for x in lst(status="dijadwalkan").json()["rows"]] == ["dijadwalkan"] * 3 and len(lst(status="draft").json()["rows"]) == 0
    # Hak: simpan butuh Tambah, draft butuh Ubah, tanpa keduanya ditolak.
    assert period({"ids": [tiga], "jenis": "skk", "tanggal": "2026-05-05", "mode": "simpan"}, ubah).status_code == 403
    assert period({"ids": [tiga], "jenis": "skk", "mode": "draft"}, tambah).status_code == 403
    assert period({"ids": [tiga], "jenis": "skk", "mode": "draft"}, lihat).status_code == 403 and period({"ids": [tiga], "jenis": "skk", "mode": "draft"}, hapus).status_code == 403
    assert period({"ids": [tiga], "jenis": "skk", "tanggal": "2026-05-05", "mode": "simpan"}, tambah).json()["aktivitas_dibuat"] == 1
    assert period({"ids": [tiga], "jenis": "skk", "mode": "draft"}, ubah).status_code == 200

    # Ubah: BU dikunci bila sudah ada aktivitas; UNIQUE tetap berlaku; Simpan dengan Tanggal membuat aktivitas.
    put = lambda row_id, headers=root, **body: client.put(f"/api/rencana/{row_id}", headers=headers, json={
        "bulan": "Februari", "kategori": "l2", "bulan_tagih": ["Januari"], "kode_bu": "00000002", **body})
    assert put(dua, kode_bu="00000005", bulan_tagih=["Juni"]).status_code == 422   # dua punya aktivitas
    assert put(dua, bulan="April", bulan_tagih=["Januari", "Mei"], kategori="l2").json()["row"]["bulan_tagih"] == ["Januari", "Mei"]   # Bulan Rencana/Bulan Tagih boleh
    assert get("/api/rencana?tahun=2026&bulan=April").json()["rows"][0]["kode_bu"] in ("00000001", "00000002")
    assert put(dua, bulan="April", kode_bu="00000001", bulan_tagih=["Januari"]).status_code == 422 and put(dua, bulan="Februari", kode_bu="00000002").status_code == 200
    # BU boleh diganti bila belum ada aktivitas; nama ikut sumber; unique pada BU baru.
    swapped = put(tagihan, kode_bu="00000002", bulan_tagih=["Januari"])
    assert swapped.status_code == 422 and "sudah ada" in " ".join(swapped.json()["detail"]), swapped.text
    row = put(tagihan, kategori="ppu_bu", kode_bu="00000006", bulan_tagih=["Maret"]).json()["row"]
    assert (row["kode_bu"], row["nama_bu"], row["kategori"], row["bulan_tagih"]) == ("00000006", "PT ENAM", "ppu_bu", ["Maret"])
    same = dict(kategori="ppu_bu", kode_bu="00000006", bulan_tagih=["Maret"])
    for wrong in ({"kode_bu": "99999999"}, {"kategori": "l3"}, {"bulan": "Foo"}, {"bulan_tagih": ["Mei"]}, {"jenis": "lapangan", "jam_mulai": "09:00"},
                  {"jenis": "kantor", "tanggal": "2026-06-01"}, {"jenis": "lapangan", "tanggal": "2026-06-01", "mode": "draft", "jam_selesai": "10:00"}, {"tanggal": "2026-06-01"}):
        assert put(tagihan, **{**same, **wrong}).status_code == 422, wrong
    assert count("SELECT COUNT(*) AS n FROM aktivitas WHERE rencana_id = %s", tagihan) == 0
    # lima sudah punya satu aktivitas Kantor (dari Periksa): isian Jenis/Tanggal/Jam di Ubah mengubah aktivitas itu, bukan membuat yang baru.
    before_lima = count("SELECT COUNT(*) AS n FROM aktivitas WHERE rencana_id = %s", lima)
    assert before_lima == 1
    d = put(lima, bulan_tagih=["Juni"], kode_bu="00000005", jenis="kantor", tanggal="2026-06-01", jam_mulai="09:00", mode="draft")
    assert d.status_code == 422 and "Jam" in " ".join(d.json()["detail"])   # Kantor: jam selesai wajib
    assert put(lima, headers=tambah, kode_bu="00000005", bulan_tagih=["Juni"]).status_code == 403 and put(lima, headers=lihat).status_code == 403
    made = put(lima, bulan_tagih=["Juni"], kode_bu="00000005", jenis="kantor", tanggal="2026-06-01", jam_mulai="09:00", jam_selesai="10:30", headers=ubah).json()   # hak Ubah cukup
    assert (made["aktivitas_dibuat"], made["aktivitas_diubah"], made["row"]["status"], made["row"]["tanggal"]) == (0, 1, "dijadwalkan", None)
    assert count("SELECT COUNT(*) AS n FROM aktivitas WHERE rencana_id = %s", lima) == before_lima
    assert put(987654).status_code == 404

    # Lihat: rincian sesuai kategori (L2 hanya bulan tagih rencana) + riwayat SEMUA aktivitas BU (juga yang dibuat langsung), terbaru di atas.
    client.post("/api/aktivitas", headers=root, json={"jenis": "lapse", "kode_bu": "00000001", "tanggal": "2026-12-01"})
    v = get(f"/api/rencana/{satu}").json()
    assert v["row"]["kode_bu"] == "00000001" and v["rincian"]["kategori"] == "l2" and [x["bulan"] for x in v["rincian"]["rows"]] == ["Januari", "Maret"]
    assert [(a["jenis"], a["tanggal"], a["rencana_id"]) for a in v["aktivitas"]] == [("lapse", "2026-12-01", None), ("kantor", "2026-04-07", satu),
                                                                                    ("lapangan", "2026-03-06", satu), ("lapangan", "2026-03-05", satu)]
    assert get(f"/api/rencana/{tiga}").json()["rincian"]["rows"][0]["status_kepatuhan"] is None
    assert get(f"/api/rencana/{tagihan}").json()["rincian"] == {"kategori": "ppu_bu", "rows": get(f"/api/rencana/{tagihan}").json()["rincian"]["rows"]}
    assert {r["kode_bu"] for r in get(f"/api/rencana/{tagihan}").json()["rincian"]["rows"]} == {"00000006"}
    assert get("/api/rencana/987654").status_code == 404 and get(f"/api/rencana/{satu}", l2_saja).status_code == 403 and get(f"/api/rencana/{satu}", lihat).status_code == 200

    # Hapus: aktivitas tetap, hubungannya hilang; hanya hak Hapus.
    assert client.delete(f"/api/rencana/{satu}", headers=ubah).status_code == 403 and client.delete(f"/api/rencana/{satu}", headers=lihat).status_code == 403
    assert client.delete(f"/api/rencana/{satu}", headers=hapus).json() == {"ok": True}
    assert count("SELECT COUNT(*) AS n FROM aktivitas WHERE kode_bu = '00000001' AND rencana_id IS NULL") == 4 and count("SELECT COUNT(*) AS n FROM rencana WHERE id = %s", satu) == 0
    assert client.delete(f"/api/rencana/{satu}", headers=root).status_code == 404 and get(f"/api/rencana/{satu}").status_code == 404
    log = connect().execute("SELECT aksi, objek FROM audit_log WHERE objek IN ('rencana', 'aktivitas') AND objek_id IN (%s, %s) ORDER BY id", (satu, dua)).fetchall()
    assert ("hapus", "rencana") in [(x["aksi"], x["objek"]) for x in log] and ("ubah", "rencana") in [(x["aksi"], x["objek"]) for x in log]
    assert get("/api/aktivitas/log").json()["rows"][0]["objek"] in ("rencana", "aktivitas")
    # Rencana tanpa aktivitas dihapus dan bisa dibuat lagi (unique hilang bersama baris).
    assert add([{"kode_bu": "00000001", "bulan_tagih": ["Januari"]}]).json() == {"ditambah": 1, "dilewati": 0}

    # Sisa Piutang per baris daftar (satu query): L2 = jumlah bulan tagih rencana, L3 = BU itu tahun itu, PPU BU = tagihan - bayar (sama dengan rincian Lihat);
    # null bila tidak ada data; BU yang kemudian ber-Lapse tetap dihitung (baris sudah ada).
    with connect() as conn:
        for bulan, sisa in (("Januari", 100), ("Februari", 200), ("Maret", 400)):
            conn.execute("INSERT INTO bu_l2 (tahun, bulan, kode_bu, nama_bu, total_piutang, sisa_piutang, status) VALUES (2026, %s, '00000071', 'PT SISA', %s, %s, 'Belum Bayar')", (bulan, sisa, sisa))
        conn.execute("INSERT INTO bu_l3 (tahun, kode_bu, nama_bu, nilai_piutang, sisa_piutang) VALUES (2026, '00000073', 'PT SISA L3', 900, 700), (2026, '00000075', 'PT L3 NOL', 0, 0)")
        conn.execute("INSERT INTO perusahaan VALUES ('00000074', 'PT SISA PPU'), ('00000076', 'PT KOSONG')")
        conn.execute("INSERT INTO tagihan (tahun, kode_bu, bulan, periode, peserta, nominal) VALUES (2026, '00000074', 'Maret', 'Maret', 1, 3000), (2026, '00000074', 'Mei', 'Mei', 1, 4000)")
        conn.execute("INSERT INTO pembayaran (tahun, kode_bu, bulan, periode, peserta, nominal) VALUES (2026, '00000074', 'Maret', 'Maret', 1, 1000), (2026, '00000074', 'Juni', 'Juni', 1, 500)")
    made = lambda kategori, kode, months: client.post("/api/rencana", headers=root, json={"tahun": 2026, "bulan": "Oktober", "kategori": kategori, "items": [{"kode_bu": kode, "bulan_tagih": months}]}).status_code
    assert [made("l2", "00000071", ["Januari", "Maret"]), made("l3", "00000073", []), made("l3", "00000075", []), made("ppu_bu", "00000074", ["Maret"])] == [200] * 4
    with connect() as conn:   # null: bulan tagih kosong, bulan tagih tanpa data, BU L3 tanpa baris, PPU BU tanpa tagihan/pembayaran
        for kode, kategori, months in (("00000081", "l2", "{}"), ("00000071", "l2", "{Desember}"), ("00000082", "l3", "{}"), ("00000076", "ppu_bu", "{Maret}")):
            conn.execute("INSERT INTO rencana (tahun, bulan, kode_bu, nama_bu, kategori, bulan_tagih) VALUES (2026, 'November', %s, 'X', %s, %s)" if kode == "00000071" else
                         "INSERT INTO rencana (tahun, bulan, kode_bu, nama_bu, kategori, bulan_tagih) VALUES (2026, 'Oktober', %s, 'X', %s, %s)", (kode, kategori, months))
        conn.execute("INSERT INTO aktivitas (jenis, kode_bu, nama_bu, tanggal) VALUES ('lapse', '00000071', 'X', '2026-02-10'), ('lapse', '00000073', 'X', '2026-01-10')")
    sisa = {r["kode_bu"]: r for r in get("/api/rencana?tahun=2026&bulan=Oktober").json()["rows"]}
    assert {k: r["sisa_piutang"] for k, r in sisa.items()} == {"00000071": 500, "00000073": 700, "00000075": 0, "00000074": 5500, "00000081": None, "00000082": None, "00000076": None}, sisa
    assert get("/api/rencana?tahun=2026&bulan=November").json()["rows"][0]["sisa_piutang"] is None
    detail = get(f"/api/rencana/{sisa['00000074']['id']}").json()
    assert detail["row"]["sisa_piutang"] == sum(r["tagihan"] - r["bayar"] for r in detail["rincian"]["rows"]) == 5500   # daftar dan detail sama
    assert get(f"/api/rencana/{sisa['00000071']['id']}").json()["row"]["sisa_piutang"] == 500 == sum(r["sisa_piutang"] for r in get(f"/api/rencana/{sisa['00000071']['id']}").json()["rincian"]["rows"])

    # Tindak lanjut dan Ubah setelah Periksa (rencana BU 00000071, Oktober).
    rid = sisa["00000071"]["id"]
    lima_activity = connect().execute("SELECT id FROM aktivitas WHERE rencana_id = %s", (lima,)).fetchone()["id"]
    acts = lambda: connect().execute("SELECT id, jenis, tanggal, jam_mulai, jam_selesai, hasil, catatan FROM aktivitas WHERE rencana_id = %s ORDER BY id", (rid,)).fetchall()
    assert get(f"/api/rencana/{rid}").json()["row"]["aktivitas_terakhir"] is None and sisa["00000071"]["aktivitas_terakhir"] is None
    assert period({"ids": [rid], "jenis": "kantor", "tanggal": "2026-10-05", "jam_mulai": "09:00", "jam_selesai": "10:00", "mode": "simpan"}).json()["aktivitas_dibuat"] == 1
    first, = acts()
    # Tindak lanjut: Periksa lagi (jenis lain) selalu membuat aktivitas BARU; yang lama tidak disentuh.
    assert period({"ids": [rid], "jenis": "lapangan", "tanggal": "2026-10-20", "mode": "simpan"}).json()["aktivitas_dibuat"] == 1
    old, new = acts()
    assert old == first and new["jenis"] == "lapangan" and new["id"] != first["id"]
    row = get(f"/api/rencana/{rid}").json()["row"]
    assert row["aktivitas_terakhir"] == {"id": new["id"], "jenis": "lapangan", "tanggal": "2026-10-20", "jam_mulai": None, "jam_selesai": None}, row
    assert [r for r in get("/api/rencana?tahun=2026&bulan=Oktober").json()["rows"] if r["id"] == rid][0]["aktivitas_terakhir"] == row["aktivitas_terakhir"]
    assert (row["jenis"], row["tanggal"]) == (None, None)
    # Ubah: tanggal/jam mengubah aktivitas terakhir (aktivitas_id eksplisit atau bawaan), tanpa aktivitas baru; Jenis tidak bisa diganti.
    base = dict(bulan="Oktober", kategori="l2", bulan_tagih=["Januari", "Maret"], kode_bu="00000071")
    edit = put(rid, **base, aktivitas_id=new["id"], jenis="lapangan", tanggal="2026-10-25")
    assert edit.status_code == 200 and (edit.json()["aktivitas_dibuat"], edit.json()["aktivitas_diubah"]) == (0, 1), edit.text
    assert edit.json()["row"]["aktivitas_terakhir"]["tanggal"] == "2026-10-25" and len(acts()) == 2 and acts()[0] == first   # aktivitas lama tidak berubah
    assert str(acts()[1]["tanggal"]) == "2026-10-25" and acts()[1]["hasil"] is None and acts()[1]["catatan"] == ""
    assert edit.json()["row"]["jenis"] is None and edit.json()["row"]["tanggal"] is None   # isian draft tetap kosong
    assert put(rid, **base, jenis="lapangan", tanggal="2026-10-26").json()["aktivitas_diubah"] == 1 and str(acts()[1]["tanggal"]) == "2026-10-26"   # tanpa aktivitas_id: yang terakhir
    older = put(rid, **base, aktivitas_id=first["id"], jenis="kantor", tanggal="2026-10-06", jam_mulai="13:00", jam_selesai="14:30")   # aktivitas lain milik rencana ini
    assert older.status_code == 200 and (str(acts()[0]["tanggal"]), acts()[0]["jam_mulai"]) == ("2026-10-06", "13:00") and len(acts()) == 2
    for wrong in ({"aktivitas_id": new["id"], "jenis": "kantor", "tanggal": "2026-10-25", "jam_mulai": "09:00", "jam_selesai": "10:00"},   # jenis tidak boleh diganti
                  {"aktivitas_id": new["id"], "jenis": "lapangan"},   # tanggal wajib
                  {"aktivitas_id": new["id"], "jenis": "lapangan", "tanggal": "2026-10-25", "jam_mulai": "09:00"},   # jam hanya Kantor
                  {"aktivitas_id": first["id"], "tanggal": "2026-10-06", "jam_mulai": "13:00"},   # Kantor: jam selesai wajib
                  {"aktivitas_id": first["id"], "tanggal": "2026-10-06", "jam_mulai": "14:00", "jam_selesai": "13:00"},
                  {"aktivitas_id": new["id"], "tanggal": "1999-01-01"},
                  {"aktivitas_id": lima_activity, "tanggal": "2026-10-25"},   # milik rencana lain
                  {"aktivitas_id": 987654, "tanggal": "2026-10-25"}):
        bad = put(rid, **base, **wrong)
        assert bad.status_code == 422, (wrong, bad.text)
    assert "Jenis tidak bisa diubah" in " ".join(put(rid, **base, aktivitas_id=new["id"], jenis="kantor", tanggal="2026-10-25", jam_mulai="09:00", jam_selesai="10:00").json()["detail"])
    assert len(acts()) == 2 and str(acts()[1]["tanggal"]) == "2026-10-26" and count("SELECT COUNT(*) AS n FROM aktivitas WHERE rencana_id = %s", lima) == 1   # semua penolakan tanpa perubahan
    # Rencana tanpa aktivitas: aktivitas_id yang tidak dikenal ditolak, bukan membuat aktivitas.
    assert put(sisa["00000081"]["id"], bulan="Oktober", kategori="l2", bulan_tagih=[], kode_bu="00000081", aktivitas_id=new["id"], tanggal="2026-10-25").status_code == 422
    # Tercatat sebagai ubah aktivitas; BU terkunci, Bulan Tagih tetap bisa diubah bersamaan.
    assert count("SELECT COUNT(*) AS n FROM audit_log WHERE objek = 'aktivitas' AND aksi = 'ubah' AND objek_id = %s", new["id"]) == 2
    assert put(rid, **{**base, "kode_bu": "00000005"}, aktivitas_id=new["id"], tanggal="2026-10-26").status_code == 422
    moved = put(rid, **{**base, "bulan_tagih": ["Januari"]}, aktivitas_id=new["id"], tanggal="2026-10-27").json()
    assert moved["row"]["bulan_tagih"] == ["Januari"] and moved["aktivitas_diubah"] == 1
    # Tanpa isian Jenis/Tanggal/Jam dan tanpa aktivitas_id: hanya data rencana yang berubah, aktivitas tidak disentuh.
    plain = put(rid, **{**base, "bulan_tagih": ["Januari"]}).json()
    assert (plain["aktivitas_dibuat"], plain["aktivitas_diubah"]) == (0, 0) and str(acts()[1]["tanggal"]) == "2026-10-27"

    # Periksa idempoten: 12 permintaan serentak dengan isian sama membuat tepat satu aktivitas, sisanya 409.
    from concurrent.futures import ThreadPoolExecutor
    assert add([{"kode_bu": "00000006", "bulan_tagih": ["Maret"]}], "ppu_bu", "November").json()["ditambah"] == 1
    race = connect().execute("SELECT id FROM rencana WHERE kode_bu = '00000006' AND bulan = 'November'").fetchone()["id"]
    body = {"ids": [race], "jenis": "kantor", "tanggal": "2026-11-10", "jam_mulai": "09:00", "jam_selesai": "10:00", "mode": "simpan"}
    with ThreadPoolExecutor(12) as pool:
        codes = sorted(r.status_code for r in pool.map(lambda _: client.post("/api/rencana/periksa", headers=root, json=body), range(12)))
    assert codes == [200] + [409] * 11, codes
    assert count("SELECT COUNT(*) AS n FROM aktivitas WHERE rencana_id = %s", race) == 1
    # Ubah rencana yang aktivitasnya bersurat aktif: tanggal/jam terkunci, seperti Ubah di menu Aktivitas.
    with connect() as conn:
        act = conn.execute("SELECT id FROM aktivitas WHERE rencana_id = %s", (race,)).fetchone()["id"]
        conn.execute("INSERT INTO surat (jenis, aktivitas_id, kode_bu, nama_bu, tanggal_pemeriksaan, nomor_urut, periode, tanggal_surat, dibuat_oleh) "
                     "VALUES ('riktor', %s, '00000006', 'PT ENAM', '2026-11-10', 1, '1126', '2026-11-01', 'root')", (act,))
    edit = lambda **extra: client.put(f"/api/rencana/{race}", headers=root, json={"bulan": "November", "kategori": "ppu_bu", "bulan_tagih": ["Maret"], "kode_bu": "00000006", **extra})
    locked = edit(tanggal="2026-11-11", jam_mulai="09:00", jam_selesai="10:00")
    assert locked.status_code == 422 and "batalkan dulu surat 1/V-03/1126" in locked.json()["detail"][0], locked.text
    assert edit().status_code == 200   # tanpa isian aktivitas: data rencana saja

print("ok")
