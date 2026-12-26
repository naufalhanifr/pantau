import base64
import hashlib
import hmac
import logging
import secrets
import threading
import time

from fastapi import Depends, Header, HTTPException, Request

from .config import (
    LOGIN_IP_MAX_FAILURES, LOGIN_LOCK_SECONDS, LOGIN_MAX_FAILURES, LOGIN_USER_MAX_FAILURES, SECRET_KEY, SESSION_IDLE_SECONDS,
)
from .db import connect


log = logging.getLogger("pantau.auth")

# Hak akses: menu x aksi, disimpan di users.hak sebagai teks "menu:aksi".
MENUS = ("ppu_bu", "ppu_pn", "bu_l2", "bu_l3", "aktivitas", "surat", "user")
AKSI = ("lihat", "tambah", "ubah", "hapus")
ALL_HAK = frozenset(f"{menu}:{aksi}" for menu in MENUS for aksi in AKSI)
# Akun luar hanya melihat segmennya sendiri; hak mereka tetap, tidak bisa diberi lewat Kelola User.
EXTERNAL_HAK = {"bu": frozenset({"ppu_bu:lihat"}), "skpd": frozenset({"ppu_pn:lihat"}), "satker": frozenset({"ppu_pn:lihat"})}
CHANGE_FIRST = "Ganti kata sandi sebelum melanjutkan."


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
        actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1)
    except ValueError:
        return False
    return hmac.compare_digest(actual.hex(), digest)


def new_password() -> str:
    return secrets.token_urlsafe(9)   # 12 karakter acak


def rights(user: dict) -> frozenset[str]:
    if user["jenis"] == "superadmin":
        return ALL_HAK
    return EXTERNAL_HAK.get(user["jenis"]) or frozenset(user["hak"] or ())


def hak_dict(codes) -> dict:
    return {menu: {aksi: f"{menu}:{aksi}" in codes for aksi in AKSI} for menu in MENUS}


def hak_codes(value: dict) -> list[str]:
    """{menu: {aksi: bool}} dari API -> daftar "menu:aksi"; menu/aksi tak dikenal ditolak."""
    codes = [f"{menu}:{aksi}" for menu, actions in value.items() for aksi, on in (actions or {}).items() if on]
    unknown = [code for code in codes if code not in ALL_HAK]
    if unknown:
        raise HTTPException(status_code=422, detail="Ada hak yang tidak dikenal.")
    return sorted(codes)


# Menu yang punya halaman di admin-pantau (Aktivitas tidak: ditulis dari pantau).
ADMIN_MENUS = ("ppu_bu", "ppu_pn", "bu_l2", "bu_l3", "surat", "user")


def can_admin(user: dict) -> bool:
    """admin-pantau hanya untuk akun yang punya hak Tambah/Ubah/Hapus di salah satu menu ADMIN_MENUS."""
    return any(f"{menu}:{aksi}" in rights(user) for menu in ADMIN_MENUS for aksi in ("tambah", "ubah", "hapus"))


def need(user: dict, menu: str, *aksi: str) -> None:
    """403 bila user tidak punya SEMUA aksi yang disebut di menu itu."""
    if not all(f"{menu}:{a}" in rights(user) for a in aksi):
        raise HTTPException(status_code=403, detail="Anda tidak punya hak untuk tindakan ini.")


# shortcut: hitungan gagal login disimpan di memori satu proses (tidak bertahan saat restart), jadi multi-worker butuh penyimpanan
# bersama. IP asli dibaca uvicorn dari X-Forwarded-For yang dikirim nginx.
_failed_logins: dict[tuple[str, str], list[float]] = {}
# Endpoint sync berjalan paralel di threadpool: tanpa kunci, percobaan serentak saling menimpa hitungan.
_login_lock = threading.Lock()
Slot = tuple[tuple[tuple[str, str], tuple[str, str], tuple[str, str]], float]


def _failures(key: tuple[str, str], now: float) -> list[float]:
    return [t for t in _failed_logins.get(key, []) if now - t < LOGIN_LOCK_SECONDS]


# Hash tiruan: username yang tidak ada tetap memakan waktu scrypt yang sama, jadi waktu respons tidak membocorkan daftar akun.
_DUMMY_HASH = hash_password("tidak-dipakai")


def check_lock(request: Request, name: str) -> Slot:
    """Pesan satu slot percobaan sebelum kata sandi diperiksa (scrypt lambat): percobaan serentak tidak bisa melewati batas.
    429 bila salah satu batas penuh dalam LOGIN_LOCK_SECONDS: pasangan (username, IP) LOGIN_MAX_FAILURES, IP LOGIN_IP_MAX_FAILURES,
    atau username dari semua IP LOGIN_USER_MAX_FAILURES (menahan tebakan terdistribusi). Kunci utama per pasangan, jadi orang luar tidak
    bisa mengunci akun dari IP lain. Username apa adanya (tanpa beda huruf), ada atau tidak ada akunnya: 429 tidak membocorkan daftar akun.
    Slot dilepas release() bila kata sandinya benar."""
    name, ip = name.strip().lower()[:100], request.client.host if request.client else ""
    keys = (("pair", f"{ip}|{name}"), ("ip", ip), ("user", name))
    now = time.time()
    with _login_lock:
        # Kunci yang berhenti mencoba tidak menumpuk di memori.
        for stale in [k for k, times in _failed_logins.items() if not times or now - times[-1] >= LOGIN_LOCK_SECONDS]:
            del _failed_logins[stale]
        for key, limit in zip(keys, (LOGIN_MAX_FAILURES, LOGIN_IP_MAX_FAILURES, LOGIN_USER_MAX_FAILURES)):
            if len(_failures(key, now)) >= limit:
                log.warning("kata sandi ditolak (terkunci %s) user=%r ip=%s", key[0], name, ip)
                raise HTTPException(status_code=429, detail="Terlalu banyak percobaan. Coba lagi dalam 15 menit.")
        for key in keys:
            _failed_logins[key] = [*_failures(key, now), now]
    return keys, now


def release(slot: Slot, reset: bool = False) -> None:
    """Kata sandi benar: slot tidak dihitung sebagai gagal. reset (login sukses) juga menghapus gagal pasangan (username, IP) itu."""
    keys, stamp = slot
    with _login_lock:
        for key in keys:
            if stamp in _failed_logins.get(key, []):
                _failed_logins[key].remove(stamp)
        if reset:
            _failed_logins.pop(keys[0], None)


def record_failure(slot: Slot, name: str) -> None:
    """Kata sandi salah: slot yang dipesan check_lock tetap terhitung."""
    log.warning("kata sandi salah user=%r ip=%s", name, slot[0][1][1])


def login_user(request: Request, username: str, password: str) -> dict:
    name = username.strip().lower()
    slot = check_lock(request, name)
    try:
        with connect() as conn:
            user = conn.execute("SELECT * FROM users WHERE LOWER(username) = %s", (name,)).fetchone()
    except Exception:   # database bermasalah bukan percobaan salah: slot tidak boleh terpakai
        release(slot)
        raise
    if not verify_password(password, user["password_hash"] if user else _DUMMY_HASH) or not user:
        record_failure(slot, name)
        raise HTTPException(status_code=401, detail="Username atau kata sandi tidak sesuai.")
    release(slot, reset=True)
    if not user["aktif"]:
        raise HTTPException(status_code=403, detail="Akun dinonaktifkan. Hubungi admin PANTAU.")
    log.info("login berhasil user=%r ip=%s", user["username"], slot[0][1][1])
    return user


def _sign(payload: str) -> str:
    return hmac.new(SECRET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()


def _fingerprint(user: dict) -> str:
    """Cap hash kata sandi + token_version: ganti/reset sandi dan menonaktifkan akun mematikan semua token lama akun itu, juga setelah
    akun diaktifkan lagi atau layanan restart (keduanya dibaca dari database)."""
    return hashlib.sha256(f"{user['password_hash']}|{user['token_version']}".encode()).hexdigest()[:16]


def _parse(authorization: str) -> list[str]:
    """Header "Bearer <token>" -> [user, kedaluwarsa, nonce, waktu login, cap sandi, tanda tangan]; ValueError bila bentuknya salah."""
    token = authorization.removeprefix("Bearer ")
    if token == authorization or not token or token != token.strip():   # tepat "Bearer <token>", satu spasi
        raise ValueError("header")
    parts = base64.urlsafe_b64decode(token.encode()).decode().split(":")
    if len(parts) != 6:
        raise ValueError("token")
    return parts


def revoke_token(authorization: str) -> bool:
    """Token yang sudah ditandai keluar ditolak walau belum kedaluwarsa. Pemanggil sudah memverifikasi tokennya.
    False = token ini sudah dicabut sebelumnya (dicek dan dicabut di bawah satu kunci: hanya satu pemanggil yang mendapat True)."""
    _, expires, _, _, _, signature = _parse(authorization)
    with connect() as conn:
        conn.execute("DELETE FROM revoked_tokens WHERE expires < %s", (int(time.time()),))
        # Satu INSERT atomik: dari permintaan serentak dengan token yang sama hanya satu yang menyisipkan baris.
        return conn.execute("INSERT INTO revoked_tokens (signature, expires) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                            (signature, int(expires))).rowcount == 1


def issue_token(user: dict, ttl: int = SESSION_IDLE_SECONDS, born: int | None = None) -> str:
    """Sesi berakhir hanya bila menganggur ttl (30 menit) tanpa refresh; tidak ada batas umur sejak login. born = waktu login asli,
    diteruskan refresh sebagai catatan (tidak dipakai menolak token)."""
    now = int(time.time())
    born = born or now
    expires = str(now + ttl)
    # Nonce: dua login di detik yang sama mendapat token berbeda, jadi mencabut yang satu tidak mengeluarkan yang lain.
    raw = f"u{user['id']}:{expires}:{secrets.token_hex(8)}:{born}:{_fingerprint(user)}"
    return base64.urlsafe_b64encode(f"{raw}:{_sign(raw)}".encode()).decode()


def refresh_token(user: dict, authorization: str) -> str:
    return issue_token(user, born=int(_parse(authorization)[3]))


def session_user(authorization: str = Header(default="")) -> dict:
    """Akun pemilik token, dibaca ulang dari database: hak yang diubah dan akun yang dinonaktifkan langsung berlaku."""
    expired = HTTPException(status_code=401, detail="Sesi berakhir. Silakan masuk kembali.")
    try:
        subject, expires, nonce, born, fingerprint, signature = _parse(authorization)
        user_id = int(subject.removeprefix("u"))
    except Exception:
        raise HTTPException(status_code=401, detail="Sesi tidak valid. Silakan masuk kembali.")
    raw = f"{subject}:{expires}:{nonce}:{born}:{fingerprint}"
    # Bandingkan bytes: compare_digest menolak str non-ASCII dengan TypeError (jadi 500, bukan 401).
    if not subject.startswith("u") or not hmac.compare_digest(signature.encode(), _sign(raw).encode()) or int(expires) < time.time():
        raise expired
    with connect() as conn:
        user = conn.execute("SELECT u.*, EXISTS (SELECT 1 FROM revoked_tokens r WHERE r.signature = %s) AS _revoked FROM users u WHERE u.id = %s",
                            (signature, user_id)).fetchone()
    if not user or user.pop("_revoked") or not user["aktif"] or fingerprint != _fingerprint(user):
        raise expired
    return user


# Lingkup data wajib per jenis akun luar; kosong = tolak (bukan melihat semua data).
SCOPE_FIELDS = {"bu": ("kode_bu",), "skpd": ("skpd",), "satker": ("skpd", "satker")}


def current_user(user: dict = Depends(session_user)) -> dict:
    if user["must_change_password"]:
        raise HTTPException(status_code=403, detail=CHANGE_FIRST)
    if not all(user[field] for field in SCOPE_FIELDS.get(user["jenis"], ())):
        raise HTTPException(status_code=403, detail="Akun ini belum punya lingkup data. Hubungi admin PANTAU.")
    return user


def allow(menu: str, *aksi: str):
    """Dependency: user yang punya salah satu aksi di menu itu (default lihat)."""
    def dependency(user: dict = Depends(current_user)) -> dict:
        if not any(f"{menu}:{a}" in rights(user) for a in (aksi or ("lihat",))):
            raise HTTPException(status_code=403, detail="Anda tidak punya akses ke menu ini.")
        return user
    return dependency


# Membuka data menu di admin-pantau: salah satu Tambah/Ubah/Hapus.
def allow_admin(menu: str):
    return allow(menu, "tambah", "ubah", "hapus")
