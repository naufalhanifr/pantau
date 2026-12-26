import os
import secrets
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "Data"
WEB_DIR = ROOT_DIR / "web"

# PostgreSQL lokal berjalan di Docker Engine WSL; password dibaca dari .env dan tidak disimpan di source.
DATABASE_URL = os.environ.get("PANTAU_DATABASE_URL") or " ".join((
    f"host={os.environ.get('POSTGRES_HOST', '127.0.0.1')}",
    f"port={os.environ.get('POSTGRES_PORT', '5432')}",
    "dbname=pantau",
    f"user={os.environ.get('POSTGRES_USER', 'evora_admin')}",
    f"password={os.environ.get('POSTGRES_PASSWORD', '')}",
))

# Tanpa env, kunci acak per proses: token tidak bisa dipalsukan, tapi semua sesi berakhir saat server restart.
SECRET_KEY = os.environ.get("PANTAU_SECRET_KEY") or secrets.token_hex(32)
# Di luar Data/: `deploy.sh --with-data` memakai rsync --delete di Data/ dan akan menghapus backup server.
BACKUP_DIR = Path(os.environ.get("PANTAU_BACKUP_DIR", ROOT_DIR / "backups"))
# Backup "sebelum-ganti" tidak dibuat lagi bila yang terakhir lebih muda dari ini (detik): simpan bolak-balik tidak bisa menghabiskan rotasi
# dan menggeser backup lama yang berguna. 0 = selalu buat (dipakai tes).
BACKUP_MIN_GAP_SECONDS = int(os.environ.get("PANTAU_BACKUP_MIN_GAP_SECONDS", 10 * 60))
# Hanya untuk migrasi database lama (sebelum kolom tahun): baris lamanya diberi tahun ini.
PANTAU_YEAR = int(os.environ.get("PANTAU_YEAR", 2026))
# Sesi berakhir setelah 30 menit tanpa aktivitas; browser memperpanjang token selama pengguna aktif.
SESSION_IDLE_SECONDS = 30 * 60
# Batas ukuran berkas upload (Excel, .docx) dan ukuran isinya setelah di-unzip (zip bomb).
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_UNZIPPED_BYTES = 200 * 1024 * 1024
# Batas salah kata sandi per alamat IP dalam satu jendela waktu. Tidak terlalu ketat karena staf kantor berbagi satu IP
# publik. Tidak ada kunci per akun: orang luar bisa sengaja mengunci akun admin dengan salah sandi berulang.
# Bisa diubah lewat env (staging/pentest); prod memakai default.


def positive_int(name: str, default: int) -> int:
    """Env bilangan bulat positif; kosong = default; nilai lain menghentikan start (salah konfigurasi tidak diam-diam diabaikan)."""
    value = os.environ.get(name, "").strip()
    if not value:
        return default
    if not value.isdigit() or int(value) < 1:
        raise ValueError(f"{name} harus bilangan bulat positif, bukan {value!r}.")
    return int(value)


# Per pasangan (username tanpa beda huruf, termasuk yang tidak ada; IP); lebih longgar: per IP (tebakan ke banyak akun) dan per username
# dari semua IP (tebakan terdistribusi).
LOGIN_MAX_FAILURES = positive_int("PANTAU_LOGIN_MAX_FAILURES", 10)
LOGIN_IP_MAX_FAILURES = positive_int("PANTAU_LOGIN_IP_MAX_FAILURES", 50)
LOGIN_USER_MAX_FAILURES = positive_int("PANTAU_LOGIN_USER_MAX_FAILURES", 100)
LOGIN_LOCK_SECONDS = positive_int("PANTAU_LOGIN_LOCK_SECONDS", 15 * 60)
# Per statement: impor terbesar (karyawan setahun, 195 rb baris) total 6-7 dtk, statement terlamanya jauh di bawah ini.
STATEMENT_TIMEOUT_SECONDS = positive_int("PANTAU_STATEMENT_TIMEOUT_SECONDS", 30)

MONTHS = [
    "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember",
]
