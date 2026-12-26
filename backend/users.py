"""Akun PANTAU. Superadmin pertama dibuat di server:

    python -m backend.users superadmin <username>            kata sandi acak, dicetak sekali
    python -m backend.users superadmin <username> --prompt   ketik kata sandi sendiri (dua kali, tidak tampil)

Kata sandi tidak pernah diterima lewat argumen, env, atau berkas. Akun yang sudah ada diganti kata sandinya.
"""
import getpass
import sys

from .auth import hash_password, new_password

MIN_PASSWORD = 8   # semua akun, termasuk superadmin (keputusan pemilik)


def password_problem(password: str) -> str | None:
    if len(password) < MIN_PASSWORD:
        return f"Kata sandi minimal {MIN_PASSWORD} karakter."
    if not password.strip():
        return "Kata sandi tidak boleh hanya spasi."
    return None


def username_problem(username: str) -> str | None:
    """Username boleh berupa email; spasi dan teks sangat panjang ditolak."""
    if not username or len(username) > 100 or any(c.isspace() for c in username):
        return "Username tidak valid: kosong, lebih dari 100 karakter, atau berspasi."
    if username[0] in "=+-@":   # awalan rumus: Excel/CSV menjalankannya saat daftar akun diekspor
        return "Username tidak boleh diawali = + - atau @."
    return None


def set_superadmin(conn, username: str, password: str, must_change: bool) -> None:
    conn.execute(
        "INSERT INTO users (username, nama, jenis, password_hash, must_change_password) VALUES (%s, %s, 'superadmin', %s, %s) "
        "ON CONFLICT (LOWER(username)) DO UPDATE SET jenis = 'superadmin', password_hash = excluded.password_hash, "
        "must_change_password = excluded.must_change_password, aktif = TRUE",
        (username, username, hash_password(password), must_change),
    )


if __name__ == "__main__":
    from .db import connect, init_db

    args = sys.argv[1:]
    if len(args) not in (2, 3) or args[0] != "superadmin" or (len(args) == 3 and args[2] != "--prompt"):
        sys.exit("Pakai: python -m backend.users superadmin <username> [--prompt]")
    username = args[1].strip()
    if problem := username_problem(username):
        sys.exit(problem)
    if len(args) == 3:
        password = getpass.getpass("Kata sandi: ")
        if getpass.getpass("Ulangi kata sandi: ") != password:
            sys.exit("Kata sandi tidak sama; akun tidak diubah.")
        if problem := password_problem(password):
            sys.exit(problem)
    else:
        password = new_password()
    init_db()
    with connect() as conn:
        set_superadmin(conn, username, password, must_change=len(args) == 2)
    print(f"Superadmin {username} siap." + ("" if len(args) == 3 else f" Kata sandi awal (wajib diganti saat login): {password}"))
