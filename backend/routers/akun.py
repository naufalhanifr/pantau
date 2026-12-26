from typing import Literal

import psycopg
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from ..auth import (
    can_admin, current_user, hak_codes, hak_dict, issue_token, login_user, need, new_password, revoke_token, rights, session_user,
    allow_admin, check_lock, hash_password, record_failure, refresh_token, release, verify_password,
)
from ..db import audit, connect, data_version, this_year
from . import QText, year
from ..services.normalize import normalize_kode, normalize_name
from ..users import password_problem, username_problem

auth = APIRouter(prefix="/api/auth")
users = APIRouter(prefix="/api/admin/users", dependencies=[Depends(allow_admin("user"))])

# Tabel berkolom tahun; tahun yang punya data ditawarkan di filter Tahun.
YEAR_TABLES = ("tagihan", "pembayaran", "karyawan", "ppu_pn", "bu_l2", "bu_l3")
USER_COLUMNS = "id, username, nama, jenis, kode_bu, skpd, satker, pic_nama, pic_wa, hak, batas_hak, aktif, must_change_password, created_at"


# DISTINCT tahun dari 6 tabel (karyawan ±195 rb baris) ±130 ms CPU DB, dipanggil tiap buka halaman (/me). Tahun hanya berubah
# lewat upload/workspace yang menulis import_log, jadi di-cache per versi data seperti /api/data.
_years: dict[tuple[int, int], set[int]] = {}


def available_years(conn) -> list[int]:
    key = data_version(conn)
    found = _years.get(key)
    if found is None:
        found = {row["tahun"] for row in conn.execute(" UNION ".join(f"SELECT DISTINCT tahun FROM {t}" for t in YEAR_TABLES))}
        _years.clear()
        _years[key] = found
    return sorted(found | {this_year()}, reverse=True)


def profile(conn, user: dict) -> dict:
    return {
        "id": user["id"], "username": user["username"], "nama": user["nama"], "jenis": user["jenis"],
        "scope": {key: user[key] for key in ("kode_bu", "skpd", "satker")},
        "hak": hak_dict(rights(user)),
        "batas_hak": None if user["batas_hak"] is None else hak_dict(user["batas_hak"]),
        "must_change_password": user["must_change_password"],
        "years": available_years(conn),
    }


def public_user(row: dict) -> dict:
    return {**row, "hak": hak_dict(rights(row)), "batas_hak": None if row["batas_hak"] is None else hak_dict(row["batas_hak"])}


class LoginBody(BaseModel):
    username: str
    password: str
    web: Literal["pantau", "admin"] = "pantau"


class PasswordBody(BaseModel):
    old: str
    new: str


@auth.post("/login")
def login(body: LoginBody, request: Request):
    user = login_user(request, body.username, body.password)
    if body.web == "admin" and not can_admin(user):
        raise HTTPException(status_code=403, detail="Akun ini tidak punya akses ke admin PANTAU.")
    with connect() as conn:
        return {"token": issue_token(user), "must_change_password": user["must_change_password"], "user": profile(conn, user)}


@auth.post("/refresh")
def refresh(user: dict = Depends(current_user), authorization: str = Header(default="")):
    # Token lama dicabut sebelum token baru dibuat: dari refresh serentak dengan token yang sama hanya satu yang berhasil.
    if not revoke_token(authorization):
        raise HTTPException(status_code=401, detail="Sesi berakhir. Silakan masuk kembali.")
    return {"token": refresh_token(user, authorization)}


@auth.post("/logout")
def logout(_: dict = Depends(session_user), authorization: str = Header(default="")):
    revoke_token(authorization)
    return {"ok": True}


@auth.get("/me")
def me(user: dict = Depends(session_user)):
    with connect() as conn:
        return profile(conn, user)


@auth.post("/password")
def change_password(body: PasswordBody, request: Request, user: dict = Depends(session_user)):
    # Salah kata sandi lama ikut kuota dan kunci login per IP: token curian tidak bisa dipakai menebak kata sandi.
    slot = check_lock(request, user["username"])
    if not verify_password(body.old, user["password_hash"]):
        record_failure(slot, user["username"])
        raise HTTPException(status_code=422, detail="Kata sandi lama tidak sesuai.")
    release(slot)
    if problem := password_problem(body.new):
        raise HTTPException(status_code=422, detail=problem)
    if body.new == body.old:
        raise HTTPException(status_code=422, detail="Kata sandi baru harus berbeda dari yang lama.")
    new_hash = hash_password(body.new)
    with connect() as conn:
        version = conn.execute("UPDATE users SET password_hash = %s, must_change_password = FALSE, token_version = token_version + 1 "
                               "WHERE id = %s RETURNING token_version", (new_hash, user["id"])).fetchone()["token_version"]
        audit(conn, user, "ganti_sandi", "user", user["id"], None, {"username": user["username"]})
    # Token lama mati bersama kata sandi lamanya (cap sandi + versi di token); sesi ini langsung dapat token baru.
    return {"ok": True, "token": issue_token({**user, "password_hash": new_hash, "token_version": version})}


# Kelola User (admin-pantau).

class UserBody(BaseModel):
    username: str
    nama: str = ""
    hak: dict[str, dict[str, bool]] = Field(default_factory=dict)
    batas_hak: dict[str, dict[str, bool]] | None = None


class BulkItem(BaseModel):
    username: str = ""
    kode_bu: str | int = ""
    skpd: str = ""
    satker: str = ""
    nama: str = ""
    pic_nama: str = ""
    pic_wa: str = ""


class BulkBody(BaseModel):
    jenis: Literal["bu", "skpd", "satker"]
    items: list[BulkItem] = Field(min_length=1)


class UpdateBody(BaseModel):
    nama: str | None = None
    pic_nama: str | None = None
    pic_wa: str | None = None
    hak: dict[str, dict[str, bool]] | None = None
    batas_hak: dict[str, dict[str, bool]] | None = None
    aktif: bool | None = None


def _grantable(actor: dict, codes: list[str]) -> None:
    """Pengelola user selain superadmin hanya memberi hak di dalam batas_hak-nya (None = tanpa batas)."""
    if actor["jenis"] != "superadmin" and actor["batas_hak"] is not None:
        if set(codes) - set(actor["batas_hak"]):
            raise HTTPException(status_code=403, detail="Ada hak di luar batas Anda.")


def _insert(conn, rows: list[dict]) -> None:
    try:
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO users (username, nama, jenis, kode_bu, skpd, satker, pic_nama, pic_wa, hak, batas_hak, password_hash) "
                "VALUES (%(username)s, %(nama)s, %(jenis)s, %(kode_bu)s, %(skpd)s, %(satker)s, %(pic_nama)s, %(pic_wa)s, "
                "%(hak)s, %(batas_hak)s, %(password_hash)s)",
                rows,
            )
    except psycopg.errors.UniqueViolation:
        raise HTTPException(status_code=422, detail="Username sudah dipakai.")


@users.get("")
def list_users(jenis: QText = "", q: QText = ""):
    with connect() as conn:
        rows = conn.execute(
            f"SELECT {USER_COLUMNS} FROM users WHERE (%(jenis)s = '' OR jenis = %(jenis)s) "
            "AND (%(q)s = '' OR username ILIKE %(like)s OR nama ILIKE %(like)s) ORDER BY jenis, LOWER(username)",
            {"jenis": jenis, "q": q.strip(), "like": f"%{q.strip()}%"},
        ).fetchall()
    return {"rows": [public_user(row) for row in rows]}


@users.get("/kandidat")
def candidates(jenis: Literal["bu", "skpd", "satker"], tahun: int = Depends(year), user: dict = Depends(current_user)):
    need(user, "user", "tambah")
    sql = {
        "bu": "SELECT DISTINCT t.kode_bu, COALESCE(t.nama_bu, p.nama_bu) AS nama_bu FROM tagihan t JOIN perusahaan p USING (kode_bu) "
              "WHERE t.tahun = %s AND NOT EXISTS (SELECT 1 FROM users u WHERE u.jenis = 'bu' AND u.kode_bu = t.kode_bu) ORDER BY t.kode_bu",
        "skpd": "SELECT DISTINCT skpd FROM ppu_pn p WHERE tahun = %s "
                "AND NOT EXISTS (SELECT 1 FROM users u WHERE u.jenis = 'skpd' AND u.skpd = p.skpd) ORDER BY skpd",
        "satker": "SELECT DISTINCT skpd, satker FROM ppu_pn p WHERE tahun = %s "
                  "AND NOT EXISTS (SELECT 1 FROM users u WHERE u.jenis = 'satker' AND u.skpd = p.skpd AND u.satker = p.satker) ORDER BY skpd, satker",
    }[jenis]
    with connect() as conn:
        return {"rows": conn.execute(sql, (tahun,)).fetchall()}


@users.post("")
def create_user(body: UserBody, actor: dict = Depends(current_user)):
    need(actor, "user", "tambah")
    username = body.username.strip()
    if problem := username_problem(username):
        raise HTTPException(status_code=422, detail=problem)
    codes = hak_codes(body.hak)
    _grantable(actor, codes)
    if body.batas_hak is not None and actor["jenis"] != "superadmin":
        raise HTTPException(status_code=403, detail="Batas hak hanya bisa diatur superadmin.")
    # Akun buatan pengelola mewarisi batasnya; tanpa ini akun baru tanpa batas bisa memberi dirinya semua hak.
    batas = actor["batas_hak"] if actor["jenis"] != "superadmin" else None if body.batas_hak is None else hak_codes(body.batas_hak)
    password = new_password()
    row = {
        "username": username, "nama": normalize_name(body.nama), "jenis": "pegawai", "kode_bu": None, "skpd": None, "satker": None,
        "pic_nama": None, "pic_wa": None, "hak": codes, "batas_hak": batas,
        "password_hash": hash_password(password),
    }
    with connect() as conn:
        _insert(conn, [row])
        user = conn.execute(f"SELECT {USER_COLUMNS} FROM users WHERE LOWER(username) = LOWER(%s)", (username,)).fetchone()
        audit(conn, actor, "tambah", "user", user["id"], None, {"username": username, "jenis": "pegawai", "hak": codes, "batas_hak": batas})
    return {"user": public_user(user), "password": password}


@users.post("/bulk")
def create_external(body: BulkBody, actor: dict = Depends(current_user)):
    """Akun BU/SKPD/Satker sekaligus. Satu item salah = semua ditolak; kata sandi awal hanya tampil di respons ini."""
    need(actor, "user", "tambah")
    rows, errors, seen = [], [], set()
    for position, item in enumerate(body.items, start=1):
        kode = normalize_kode(item.kode_bu) if body.jenis == "bu" else None
        username = kode if body.jenis == "bu" else item.username.strip()
        skpd = normalize_name(item.skpd) if body.jenis != "bu" else None
        satker = normalize_name(item.satker) if body.jenis == "satker" else None
        problem = (
            (body.jenis == "bu" and not (kode.isdigit() and len(kode) == 8) and "Kode BU harus 8 digit angka.")
            or (body.jenis != "bu" and not skpd and "SKPD kosong.")
            or (body.jenis == "satker" and not satker and "Satker kosong.")
            or username_problem(username)
            or (username.lower() in seen and "Username duplikat di daftar ini.")
        )
        if problem:
            errors.append(f"Baris {position}: {problem}")
            continue
        seen.add(username.lower())
        password = new_password()
        rows.append({
            "username": username, "nama": normalize_name(item.nama) or (satker or skpd or ""), "jenis": body.jenis,
            "kode_bu": kode, "skpd": skpd, "satker": satker, "pic_nama": normalize_name(item.pic_nama) or None,
            "pic_wa": item.pic_wa.strip() or None, "hak": [], "batas_hak": None, "password_hash": hash_password(password), "password": password,
        })
    if errors:
        raise HTTPException(status_code=422, detail=errors[:50])
    with connect() as conn:
        taken = {row["username"].lower() for row in conn.execute(
            "SELECT username FROM users WHERE LOWER(username) = ANY(%s)", ([row["username"].lower() for row in rows],))}
        if taken:   # tidak ada baris yang ditolak sebelumnya, jadi urutan rows = nomor baris
            raise HTTPException(status_code=422, detail=[f"Baris {position}: Username sudah dipakai." for position, row in enumerate(rows, start=1)
                                                         if row["username"].lower() in taken][:50])
        _insert(conn, rows)
        audit(conn, actor, "tambah", "user", None, None, {"jenis": body.jenis, "jumlah": len(rows), "username": [row["username"] for row in rows[:50]]})
    return {"akun": [{"username": row["username"], "nama": row["nama"], "password": row["password"]} for row in rows]}


def _target(conn, user_id: int, actor: dict) -> dict:
    target = conn.execute("SELECT * FROM users WHERE id = %s", (user_id,)).fetchone()
    if not target:
        raise HTTPException(status_code=404, detail="Akun tidak ditemukan.")
    if target["jenis"] == "superadmin" and actor["jenis"] != "superadmin":
        raise HTTPException(status_code=403, detail="Akun superadmin hanya bisa diubah superadmin.")
    # Pengelola dengan batas tidak boleh mengubah atau mereset akun pegawai yang haknya di luar batasnya (itu jalan pintas mengambil hak).
    if target["jenis"] == "pegawai":
        _grantable(actor, sorted(rights(target)))
    return target


@users.put("/{user_id}")
def update_user(user_id: int, body: UpdateBody, actor: dict = Depends(current_user)):
    need(actor, "user", "ubah")
    changes = body.model_dump(exclude_none=True)
    with connect() as conn:
        target = _target(conn, user_id, actor)
        if "hak" in changes:
            if target["jenis"] != "pegawai":
                raise HTTPException(status_code=422, detail="Hak hanya bisa diatur untuk akun pegawai.")
            changes["hak"] = hak_codes(changes["hak"])
            _grantable(actor, changes["hak"])
        if "batas_hak" in body.model_fields_set:
            if actor["jenis"] != "superadmin":
                raise HTTPException(status_code=403, detail="Batas hak hanya bisa diatur superadmin.")
            changes["batas_hak"] = None if body.batas_hak is None else hak_codes(body.batas_hak)
        # Superadmin hanya bisa dinonaktifkan superadmin lain yang aktif, jadi superadmin aktif terakhir selalu tersisa.
        if changes.get("aktif") is False and user_id == actor["id"]:
            raise HTTPException(status_code=422, detail="Akun sendiri tidak bisa dinonaktifkan.")
        for key in ("nama", "pic_nama"):
            if key in changes:
                changes[key] = normalize_name(changes[key])
        if changes:
            assignments = ", ".join(f"{key} = %({key})s" for key in changes)   # kunci dari UpdateBody, bukan input bebas
            if changes.get("aktif") is False:   # menonaktifkan mematikan semua token lama, juga bila akun diaktifkan lagi
                assignments += ", token_version = token_version + 1"
            conn.execute(f"UPDATE users SET {assignments} WHERE id = %(id)s", {**changes, "id": user_id})
            audit(conn, actor, "ubah", "user", user_id, None, {"username": target["username"], **changes})
        return {"user": public_user(conn.execute(f"SELECT {USER_COLUMNS} FROM users WHERE id = %s", (user_id,)).fetchone())}


@users.post("/{user_id}/reset")
def reset_password(user_id: int, actor: dict = Depends(current_user)):
    """Kata sandi baru hanya dikirim admin ke nomor WhatsApp PIC yang terdaftar (PRD C)."""
    need(actor, "user", "ubah")
    password = new_password()
    with connect() as conn:
        target = _target(conn, user_id, actor)
        conn.execute("UPDATE users SET password_hash = %s, must_change_password = TRUE, token_version = token_version + 1 WHERE id = %s",
                     (hash_password(password), user_id))
        audit(conn, actor, "reset_sandi", "user", user_id, None, {"username": target["username"]})
    return {"password": password}
