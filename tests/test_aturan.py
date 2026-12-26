"""Aturan berisiko: token, kunci login per IP, hak, parsing nominal, status bayar. Jalankan: .venv/bin/python -m tests.test_aturan"""
from tests import pg  # noqa: F401  (database uji, sebelum backend)

import base64
import os
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import psycopg
from fastapi import HTTPException

from backend import auth, config
from backend.auth import ALL_HAK, allow, current_user, hak_codes, hak_dict, hash_password, issue_token, login_user, need, session_user, verify_password
from backend.config import LOGIN_LOCK_SECONDS, SESSION_IDLE_SECONDS
from backend.db import connect, init_db
from backend.services.karyawan import _insert, employee_page, pay_summary
from backend.services.normalize import amount_error, parse_amount, parse_number


def status(call) -> int | None:
    try:
        call()
    except HTTPException as exc:
        return exc.status_code
    return None


init_db()
conn = connect()
conn.autocommit = True
# Query liar dihentikan server: batas per statement dari config (default 30 dtk).
assert conn.execute("SHOW statement_timeout").fetchone()["statement_timeout"] == f"{config.STATEMENT_TIMEOUT_SECONDS}s"


def make_user(username, jenis="pegawai", hak=(), password="rahasia-uji", **extra):
    return conn.execute(
        "INSERT INTO users (username, jenis, hak, password_hash, must_change_password, kode_bu, skpd, satker) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING *",
        (username, jenis, list(hak), hash_password(password), extra.get("must_change", False), extra.get("kode_bu"), extra.get("skpd"), extra.get("satker")),
    ).fetchone()


# Hash kata sandi: scrypt bergaram, bukan teks asli.
stored = hash_password("abc")
assert stored != hash_password("abc") and verify_password("abc", stored) and not verify_password("abd", stored) and not verify_password("abc", "rusak")

pegawai = make_user("pegawai@contoh.id", hak=["ppu_bu:lihat"])
bu = make_user("00000001", "bu", kode_bu="00000001")
baru = make_user("baru", must_change=True)
nonaktif = make_user("nonaktif")
conn.execute("UPDATE users SET aktif = FALSE WHERE id = %s", (nonaktif["id"],))

# Token hanya berlaku sampai kedaluwarsa, untuk akun aktif, dan tidak bisa dipalsukan.
assert session_user(f"Bearer {issue_token(pegawai)}")["username"] == "pegawai@contoh.id"
assert status(lambda: session_user(f"Bearer {issue_token(pegawai, ttl=-1)}")) == 401
assert status(lambda: session_user(f"Bearer {issue_token(nonaktif)}")) == 401
# Header Authorization hanya "Bearer <token>" persis satu spasi: dua spasi, spasi di ujung, tanpa skema, atau skema lain ditolak.
token = issue_token(pegawai)
for header in (token, f"Bearer  {token}", f"Bearer {token} ", f" Bearer {token}", f"bearer {token}", f"Basic {token}", f"Bearer\t{token}", "Bearer ", "Bearer", ""):
    assert status(lambda: session_user(header)) == 401, header
assert status(lambda: session_user("Bearer bukan-token")) == 401
forged = base64.urlsafe_b64encode(f"u{pegawai['id']}:9999999999:abc:1:xx:é".encode()).decode()   # signature non-ASCII: 401, bukan 500
assert status(lambda: session_user(f"Bearer {forged}")) == 401
# Ganti atau reset kata sandi mematikan token lama akun itu (cap sandi di token).
lama = issue_token(pegawai)
conn.execute("UPDATE users SET password_hash = %s WHERE id = %s", (hash_password("sandi-lain-1"), pegawai["id"]))
assert status(lambda: session_user(f"Bearer {lama}")) == 401
conn.execute("UPDATE users SET password_hash = %s WHERE id = %s", (pegawai["password_hash"], pegawai["id"]))
# Sesi berakhir hanya bila menganggur: tidak ada batas umur sejak login. Token dari login 13 jam lalu yang masih berlaku tetap sah dan bisa di-refresh
# (token baru berlaku penuh 30 menit dari sekarang); yang sudah kedaluwarsa = 401 berapa pun umur loginnya.
tua = issue_token(pegawai, born=int(time.time()) - 13 * 3600)
assert session_user(f"Bearer {tua}")["username"] == "pegawai@contoh.id"
diperpanjang = auth.refresh_token(pegawai, f"Bearer {tua}")
assert abs(int(auth._parse(f"Bearer {diperpanjang}")[1]) - (time.time() + SESSION_IDLE_SECONDS)) < 5 and int(auth._parse(f"Bearer {diperpanjang}")[3]) == int(auth._parse(f"Bearer {tua}")[3])
assert session_user(f"Bearer {diperpanjang}")["username"] == "pegawai@contoh.id"
for _ in range(3):   # diperpanjang berkali-kali sampai 40 jam sejak login tetap sah selama aktif
    tua = auth.refresh_token(pegawai, f"Bearer {issue_token(pegawai, born=int(time.time()) - 40 * 3600)}")
    assert session_user(f"Bearer {tua}")["id"] == pegawai["id"]
assert status(lambda: session_user(f"Bearer {issue_token(pegawai, ttl=-1, born=int(time.time()) - 13 * 3600)}")) == 401
assert status(lambda: session_user(f"Bearer {issue_token(pegawai, ttl=-(31 * 60))}")) == 401   # menganggur lebih dari 30 menit
# Wajib ganti kata sandi: hanya sesi (me/password/logout) yang jalan.
assert status(lambda: current_user(session_user(f"Bearer {issue_token(baru)}"))) == 403

# Hak: pegawai sesuai daftarnya, akun luar tetap segmennya, superadmin semua.
assert status(lambda: allow("ppu_bu")(pegawai)) is None and status(lambda: allow("ppu_pn")(pegawai)) == 403
assert status(lambda: allow("ppu_bu")(bu)) is None and status(lambda: allow("bu_l2")(bu)) == 403
bu_bebas = {**bu, "hak": sorted(ALL_HAK)}   # hak tersimpan di akun luar diabaikan
assert status(lambda: need(bu_bebas, "user", "tambah")) == 403
assert status(lambda: need({**pegawai, "jenis": "superadmin"}, "surat", "hapus")) is None
assert hak_codes(hak_dict({"ppu_bu:lihat", "surat:ubah"})) == ["ppu_bu:lihat", "surat:ubah"]
assert status(lambda: hak_codes({"lain": {"lihat": True}})) == 422

# Kunci utama per pasangan (username tanpa beda huruf, IP): 10x salah mengunci pasangan itu, kata sandi benar pun ditolak.
request = SimpleNamespace(client=SimpleNamespace(host="10.0.0.1"))
other_ip = SimpleNamespace(client=SimpleNamespace(host="10.0.0.2"))
for _ in range(10):
    assert status(lambda: login_user(request, "pegawai@contoh.id", "salah")) == 401
assert status(lambda: login_user(request, "pegawai@contoh.id", "rahasia-uji")) == 429
assert status(lambda: login_user(request, "PEGAWAI@contoh.id", "rahasia-uji")) == 429   # tanpa beda huruf
# Orang luar tidak bisa mengunci akun orang lain: dari IP lain akun yang sama tetap bisa masuk.
assert login_user(other_ip, "PEGAWAI@contoh.id", "rahasia-uji")["id"] == pegawai["id"]
# Akun A terkunci tidak mengunci akun B dari IP yang sama.
assert login_user(request, "00000001", "rahasia-uji")["id"] == bu["id"]
# Username yang tidak ada diperlakukan sama: 10 gagal lalu 429, jadi 429 tidak membocorkan ada/tidaknya akun.
for _ in range(10):
    assert status(lambda: login_user(request, "Tidak-Ada", "salah")) == 401
assert status(lambda: login_user(request, "tidak-ada", "salah")) == 429
# Login sukses mereset hitungan gagal pasangan itu: 9 gagal, sukses, lalu 9 gagal lagi masih 401 (bukan 429).
auth._failed_logins.clear()
for _ in range(9):
    assert status(lambda: login_user(request, "pegawai@contoh.id", "salah")) == 401
assert login_user(request, "pegawai@contoh.id", "rahasia-uji")["id"] == pegawai["id"]
for _ in range(9):
    assert status(lambda: login_user(request, "pegawai@contoh.id", "salah")) == 401
assert login_user(request, "pegawai@contoh.id", "rahasia-uji")["id"] == pegawai["id"]
# Sukses hanya mereset pasangannya: gagal dari IP lain untuk akun yang sama tetap terhitung.
auth._failed_logins.clear()
for _ in range(3):
    assert status(lambda: login_user(request, "pegawai@contoh.id", "salah")) == 401
    assert status(lambda: login_user(other_ip, "pegawai@contoh.id", "salah")) == 401
assert login_user(request, "pegawai@contoh.id", "rahasia-uji")["id"] == pegawai["id"]
assert not auth._failed_logins.get(("pair", "10.0.0.1|pegawai@contoh.id")) and len(auth._failed_logins[("pair", "10.0.0.2|pegawai@contoh.id")]) == 3
assert len(auth._failed_logins[("user", "pegawai@contoh.id")]) == 6   # hitungan global akun tidak ikut direset
# Per IP: batas longgar (50) menahan tebakan ke banyak akun; akun lain dari IP lain tidak terpengaruh.
auth._failed_logins.clear()
for index in range(50):
    assert status(lambda: login_user(request, f"akun-{index}", "salah")) == 401
assert status(lambda: login_user(request, "akun-baru", "salah")) == 429
assert status(lambda: login_user(request, "pegawai@contoh.id", "rahasia-uji")) == 429   # IP terkunci walau akunnya sendiri tidak
assert status(lambda: login_user(other_ip, "pegawai@contoh.id", "rahasia-uji")) is None
auth._failed_logins.clear()
assert status(lambda: login_user(other_ip, "pegawai@contoh.id", "rahasia-uji")) is None
assert status(lambda: login_user(other_ip, "nonaktif", "rahasia-uji")) == 403
# Global per username: 100 gagal dari banyak IP (tiap IP hanya sekali) mengunci akun itu dari IP mana pun; akun lain tidak ikut.
auth._failed_logins.clear()
for index in range(100):
    spread = SimpleNamespace(client=SimpleNamespace(host=f"10.9.{index // 50}.{index % 50}"))
    assert status(lambda: login_user(spread, "pegawai@contoh.id", "salah")) == 401
assert status(lambda: login_user(other_ip, "pegawai@contoh.id", "rahasia-uji")) == 429
assert status(lambda: login_user(other_ip, "PEGAWAI@contoh.id", "salah")) == 429
assert login_user(other_ip, "00000001", "rahasia-uji")["id"] == bu["id"]
auth._failed_logins.clear()

# Akun luar tanpa lingkup ditolak (bukan melihat semua data); database juga menolak akun luar baru tanpa lingkup.
assert status(lambda: current_user({**bu, "kode_bu": ""})) == 403
assert status(lambda: current_user({**bu, "jenis": "satker", "skpd": "DINAS A", "satker": None})) == 403
assert current_user(bu)["id"] == bu["id"] and current_user(pegawai)["id"] == pegawai["id"]
for jenis, scope in (("bu", {}), ("skpd", {}), ("satker", {"skpd": "DINAS A"})):
    try:
        make_user(f"tanpa-lingkup-{jenis}", jenis, **scope)
        raise AssertionError(jenis)
    except psycopg.errors.CheckViolation:
        pass

# Hitungan gagal yang sudah kedaluwarsa dibuang, jadi IP yang berhenti mencoba tidak menumpuk di memori.
# Kunci login bisa diatur lewat env (staging); default 10x / 15 menit; nilai bukan bilangan bulat positif ditolak saat start.
assert (config.LOGIN_MAX_FAILURES, config.LOGIN_IP_MAX_FAILURES, config.LOGIN_USER_MAX_FAILURES, config.LOGIN_LOCK_SECONDS) == (10, 50, 100, 900)
os.environ.update(PANTAU_LOGIN_MAX_FAILURES=" 3 ", PANTAU_LOGIN_LOCK_SECONDS="")
assert config.positive_int("PANTAU_LOGIN_MAX_FAILURES", 10) == 3 and config.positive_int("PANTAU_LOGIN_LOCK_SECONDS", 900) == 900
for wrong in ("0", "-5", "1.5", "abc"):
    os.environ["PANTAU_LOGIN_MAX_FAILURES"] = wrong
    try:
        config.positive_int("PANTAU_LOGIN_MAX_FAILURES", 10)
        raise AssertionError(wrong)
    except ValueError:
        pass
del os.environ["PANTAU_LOGIN_MAX_FAILURES"], os.environ["PANTAU_LOGIN_LOCK_SECONDS"]
auth._failed_logins[("ip", "10.0.0.9")] = [time.time() - LOGIN_LOCK_SECONDS - 1]
auth._failed_logins[("user", "lama")] = [time.time() - LOGIN_LOCK_SECONDS - 1]
login_user(other_ip, "pegawai@contoh.id", "rahasia-uji")
assert ("ip", "10.0.0.9") not in auth._failed_logins and ("user", "lama") not in auth._failed_logins

# Login salah serentak: slot dipesan sebelum scrypt, jadi dari 30 percobaan paralel hanya 10 yang sampai ke 401, sisanya 429.
# Login benar melepas slotnya (tidak dihitung gagal).
auth._failed_logins.clear()
burst = SimpleNamespace(client=SimpleNamespace(host="10.2.0.1"))
with ThreadPoolExecutor(30) as pool:
    codes = list(pool.map(lambda _: status(lambda: login_user(burst, "pegawai@contoh.id", "salah")), range(30)))
assert (codes.count(401), codes.count(429)) == (10, 20), codes
auth._failed_logins.clear()
for _ in range(12):
    login_user(burst, "pegawai@contoh.id", "rahasia-uji")
assert not any(auth._failed_logins.values())
# Token yang sama dicabut serentak (refresh paralel): hanya satu pemanggil yang berhasil mencabut.
token = f"Bearer {issue_token(pegawai)}"
with ThreadPoolExecutor(10) as pool:
    assert sorted(pool.map(lambda _: auth.revoke_token(token), range(10))) == [False] * 9 + [True]
auth._failed_logins.clear()

# Pemisah yang muncul terakhir adalah desimal.
assert parse_amount("Rp 1.234.567") == parse_amount("1,234,567") == 1234567
# Setengah dibulatkan ke atas, sama dengan Math.round di web admin.
assert parse_amount("1.234,50") == parse_amount("1,234.50") == parse_amount(1234.5) == 1235
assert parse_amount(2.5) == 3 and parse_amount("NaN") == parse_amount("abc") == 0
# Nilai yang harus ditolak saat upload: bukan angka, negatif, atau di luar batas MAX_AMOUNT. Sel kosong boleh.
assert parse_number("abc") is None and parse_number("") == 0 and parse_number(None) == 0
assert amount_error("lima juta", "Nominal") and amount_error(-1, "Nominal") and amount_error("99999999999999999999", "Nominal") and amount_error("Infinity", "Nominal")
assert amount_error("Rp 1.234.567", "Nominal") is None and amount_error(None, "Nominal") is None

# Status bayar: lunas jika bayar >= sisa tagihan, nyicil jika kurang, belum jika tidak ada pembayaran.
person = ("Januari", "Januari", "00000001", "PT A", "1", "A", None, "A", "PST", 1, 100)
_insert(conn, 2026, [
    (*person[:6], "1", *person[7:], "2026-01-05", 100),
    (*person[:6], "2", *person[7:], None, 50),        # bayar tanpa tanggal tetap dihitung
    (*person[:6], "3", *person[7:], None, 0),         # sel kosong di grid admin = 0 = belum bayar
])
rows = employee_page(conn, 2026, "Januari", "", "", "", 1, 10)["rows"]
assert {r["noka_keluarga"]: r["status_bayar"] for r in rows} == {"1": "lunas", "2": "nyicil", "3": "belum"}, rows
assert pay_summary(conn, 2026, "Januari") == {"lunas": 1, "nyicil": 1, "belum": 1}

# Pembayaran terakhir = bulan tagih terbaru, walau tanpa tanggal (bukan pembayaran Januari yang bertanggal).
_insert(conn, 2026, [("Februari", "Februari", *person[2:6], "1", *person[7:], None, 70)])
row = employee_page(conn, 2026, "Februari", "", "", "", 1, 10)["rows"][0]
assert (row["tanggal_bayar"], row["jumlah_bayar"]) == (None, 70), row

# Simpan ulang baris yang sudah ada (workspace) tidak memindahkan urutannya ke akhir.
_insert(conn, 2026, [(*person[:6], "1", *person[7:9], 5, 100, "2026-01-05", 100)])
assert [r["noka_keluarga"] for r in conn.execute("SELECT noka_keluarga FROM karyawan WHERE bulan = 'Januari' ORDER BY urutan")] == ["1", "2", "3"]
assert conn.execute("SELECT bulan_menunggak FROM karyawan WHERE bulan = 'Januari' AND noka_keluarga = '1'").fetchone()["bulan_menunggak"] == 5

# Tahun disimpan terpisah: bulan yang sama di tahun lain tidak bercampur. Akun BU hanya melihat BU-nya.
_insert(conn, 2025, [(*person[:6], "1", *person[7:], None, 0)])
assert employee_page(conn, 2025, "Januari", "", "", "", 1, 10)["total"] == 1
assert employee_page(conn, 2026, "Januari", "", "", "", 1, 10)["total"] == 3
assert employee_page(conn, 2026, "Januari", "", "", "", 1, 10, kode_bu="00000002")["total"] == 0
assert pay_summary(conn, 2026, "Januari", "00000002") == {"lunas": 0, "nyicil": 0, "belum": 0}
print("ok")
