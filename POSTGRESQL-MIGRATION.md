# Migrasi PANTAU ke PostgreSQL (lingkungan lokal WSL)

## Status dan batasan

Paket ini mengubah backend PANTAU agar memakai PostgreSQL. Database lokal `pantau` yang disiapkan di Docker WSL adalah database baru. Paket ini **tidak memindahkan data produksi Biznet** dan tidak menganggap dump SQLite kecil sebelumnya sebagai data produksi.

Folder `web/` tidak ada di arsip sumber yang diterima, jadi frontend tidak diubah.

## Konfigurasi

Buat file `.env` di root project PANTAU. Jangan commit file ini:

```dotenv
POSTGRES_USER=evora_admin
POSTGRES_PASSWORD=ISI_PASSWORD_POSTGRES_YANG_SAMA_DENGAN_COMPOSE
POSTGRES_HOST=127.0.0.1
POSTGRES_PORT=5432
PANTAU_ADMIN_PASSWORD=ISI_PASSWORD_ADMIN
PANTAU_KARYAWAN_PASSWORD=ISI_PASSWORD_KARYAWAN
PANTAU_PPU_PN_PASSWORD=ISI_PASSWORD_PPU_PN
PANTAU_SECRET_KEY=ISI_SECRET_RANDOM_PANJANG
PANTAU_BACKUP_DIR=/home/naufal/evora/backups/pantau
```

Alternatifnya set `PANTAU_DATABASE_URL` sebagai connection string PostgreSQL. Bila memakai `POSTGRES_PASSWORD`, konfigurasi menyusunnya sebagai libpq conninfo sehingga karakter khusus pada password tidak perlu di-URL-encode.

Database target default adalah `pantau` pada `127.0.0.1:5432` dengan user `evora_admin`.

## Menjalankan di WSL

Dari folder project di WSL:

```bash
sudo apt-get update
sudo apt-get install -y postgresql-client python3-venv
./run.sh
```

`run.sh` membaca `.env`, memasang dependency bila Psycopg belum tersedia, lalu menjalankan FastAPI. Startup aplikasi membuat tabel dan indeks yang belum ada.

## Backup dan restore

Backup manual:

```bash
.venv/bin/python -m backend.services.backup harian
```

Restore custom dump (pastikan database target benar; perintah ini dapat menimpa objek yang ada):

```bash
pg_restore --clean --if-exists --no-owner --dbname="$PANTAU_DATABASE_URL" /path/ke/backup.dump
```

Jika menggunakan konfigurasi `POSTGRES_*` alih-alih `PANTAU_DATABASE_URL`, jalankan `pg_restore` dengan parameter host, port, username, dan database serta masukkan password lewat prompt atau `PGPASSWORD` dari environment yang aman.

## Penting sebelum cutover

- Jangan menjalankan `deploy.sh`: deploy remote lama sengaja dinonaktifkan karena masih menunjuk VPS Biznet yang sudah tidak menjadi target kerja lokal.
- Jangan menghapus volume Docker Desktop lama sebelum yakin tidak ada data yang dibutuhkan.
- Jangan menganggap database lokal sudah berisi data produksi. Data produksi masih perlu sumber backup yang valid.
- Frontend dan semua alur upload perlu diuji melalui browser setelah backend dipasang.
