# PANTAU

Pemantauan pembayaran iuran BPJS Kesehatan KC Bekasi.

- **Web monitoring** (`/`): dashboard, daftar badan usaha, Karyawan PPU BU, SKPD dan Karyawan PPU PN.
- **Web admin** (`/admin`): menu terpisah untuk Tagihan, Pembayaran, dan Karyawan (Upload Excel, Workspace, Riwayat Perubahan), serta PPU PN (Upload Excel, Riwayat Perubahan). Setelah disimpan, data langsung masuk ke database PostgreSQL dan tampil di monitoring.

## Menjalankan

```bash
./run.sh    # http://localhost:8000, hanya dari komputer ini; dari perangkat lain di jaringan: HOST=0.0.0.0 ./run.sh
```

Kata sandi dan kunci sesi dibaca dari file `.env` di folder ini (format `NAMA='nilai'`, satu per baris). File ini dan `server.env` ada di `.gitignore` dan tidak ikut `deploy.sh`: jangan di-commit atau dibagikan.

| Variabel | Default | Keterangan |
|---|---|---|
| `PANTAU_SECRET_KEY` | acak tiap start | Kunci tanda tangan token. Tanpa env, semua sesi berakhir saat server restart. Nilai di `.env` dan `server.env` harus berbeda, supaya token lokal tidak berlaku di server |
| `PANTAU_DATABASE_URL` | dari `POSTGRES_*` | Koneksi PostgreSQL (libpq conninfo atau URL). Tanpa ini disusun dari `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, database `pantau`; lihat `POSTGRESQL-MIGRATION.md` |
| `PANTAU_BACKUP_DIR` | `backups/` | Lokasi backup database |
| `PANTAU_YEAR` | `2026` | Hanya untuk migrasi database lama (sebelum kolom tahun): baris lamanya diberi tahun ini |

### Akun

Satu akun per orang (pegawai, superadmin) dan akun luar (BU, SKPD, Satker); tidak ada kata sandi bersama di env. Superadmin pertama dibuat di server:

```bash
.venv/bin/python -m backend.users superadmin <username>            # kata sandi acak dicetak sekali, wajib diganti saat login
.venv/bin/python -m backend.users superadmin <username> --prompt   # ketik kata sandi sendiri (dua kali, tidak tampil)
```

Kata sandi tidak pernah diterima lewat argumen, env, atau berkas. Akun lain dibuat lewat admin-pantau, menu Kelola User.

### Keamanan (data pribadi)

- Seluruh pantau di balik login. Kata sandi disimpan sebagai hash scrypt. Salah 10× dari satu IP: login dan ganti kata sandi dari IP itu dikunci 15 menit (tidak ada kunci per akun, supaya akun admin tidak bisa dikunci orang luar). Login berhasil dan gagal tercatat di log service beserta username dan IP-nya.
- Hak per menu (Lihat/Tambah/Ubah/Hapus) dan lingkup akun luar (BU, SKPD, Satker) dicek server di setiap endpoint, dibaca ulang dari database tiap permintaan.
- Token hanya di memori halaman: tombol Keluar, tutup tab, reload, atau pindah halaman = keluar, dan tokennya dicabut di server. Data di layar dihapus saat keluar.
- Keluar otomatis setelah 30 menit tanpa aktivitas atau saat koneksi terputus. Token dari server juga hanya berlaku 30 menit dan diperpanjang selama pengguna aktif.
- Nama dan No. JKN dikirim lewat body POST, bukan URL, supaya tidak tercatat di log nginx. Respons `/api/*` memakai `Cache-Control: no-store`; semua respons memakai header `Content-Security-Policy`, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`. Pustaka (Chart.js, Tabulator, Font Awesome) di-host sendiri di `web/shared/vendor/`.
- No. JKN peserta PPU PN (`nokapst`) disimpan hanya sebagai kunci riwayat dan tidak pernah dikirim ke browser.
- Jalankan di balik HTTPS. Hitungan gagal login dan token yang dicabut disimpan di memori satu proses: jalankan uvicorn satu worker (seperti `run.sh` dan `pantau.service`).
- `nginx-main.conf`, `nginx-admin.conf`, dan `pantau.service` adalah salinan config produksi (domain `*.evora-studio.com`, TLS dikelola certbot). `deploy.sh` memasang berkas nginx yang berbeda dengan server (`nginx -t`, dikembalikan bila gagal). nginx membatasi `/api/auth/login` dan `/api/auth/password` 10/menit per IP, dan ukuran body 1 MB. Pengecualiannya 50 MB untuk path upload dan simpan spreadsheet admin (`/api/admin/upload`, `import`, `records`, `ppu-pn/upload`, `bu-l2/upload`, `bu-l3/upload`, `surat/template`).
- nginx domain utama wajib meneruskan IP pengunjung: `proxy_set_header Host $host;` dan `proxy_set_header X-Forwarded-For $remote_addr;`. Tanpa itu semua pengunjung terhitung satu IP dan satu orang salah ketik bisa mengunci semua orang.

### Pesan error

Semua error memakai pesan berbahasa Indonesia yang menyebut langkah berikutnya, supaya pengguna tidak melihat kode mentah.

- **Backend** (`ERROR_MESSAGES` di `backend/main.py`): pesan bawaan per kode (404, 405, 422, 429, 500, 503 saat database tidak bisa dihubungi) bila route tidak memberi pesan sendiri. Browser yang membuka alamat yang tidak ada mendapat halaman `web/shared/error.html`, bukan teks JSON.
- **Frontend** (`PANTAU_ERROR_MESSAGES` di `web/shared/common.js`): untuk respons tanpa pesan dari backend, misalnya halaman error nginx (502, 504, 413) atau koneksi putus. Semua permintaan API lewat `pantauFetch`.
- **nginx**: saat backend mati atau terlalu lama (502/504), `nginx-admin.conf` dan `nginx-main.conf` menampilkan `web/shared/error.html`. Halaman ini mandiri tanpa CSS/JS luar, jadi tetap tampil walau backend mati. Path yang tidak ada diteruskan ke aplikasi supaya halaman 404-nya sama.

## Deploy

Produksi: `evorastudio@103.196.152.16` (Ubuntu 24.04), app di `/var/www/pantau`, service `pantau` berjalan sebagai user sistem `pantau` (tanpa sudo; unit dikunci seperti staging: `pantau.service`, `NoNewPrivileges`, `ProtectSystem=strict`), kode milik root dan hanya-baca bagi service, PostgreSQL 16 lokal (role `pantau`, socket peer). Satu-satunya folder tulis service adalah `/var/lib/pantau` (backup, `PANTAU_BACKUP_DIR` di `/etc/pantau.env`). Pemindahan dari `evorastudio` dicatat di `deploy/m2.sh`.

`./deploy.sh` berjalan berurutan dan berhenti di langkah pertama yang gagal (server tetap di versi lama sampai kode dikirim):

1. Periksa server: `/etc/pantau.env` berisi `PANTAU_DATABASE_URL`, `PANTAU_SECRET_KEY`, `PANTAU_YEAR`; `pg_dump` dan `soffice` terpasang; database bisa dibuka dan sudah berisi data PANTAU.
2. Pasang paket Python dari `requirements.txt`.
3. Backup `pg_dump` ke `/var/lib/pantau/backups/pantau-sebelum-deploy-*.dump` (10 terakhir disimpan), karena start pertama versi baru menjalankan migrasi skema.
4. Kirim kode (lewat `sudo rsync`, hasilnya milik root; `.pyc` dikompilasi di server): hanya `backend/`, `web/`, `requirements.txt`, `run.sh`. Folder alat bantu/agent AI, test, dan dokumentasi tidak ikut, dan sisa kiriman lama di server dihapus.
5. Restart service, cek `/api/health`, pasang backup harian (`/etc/cron.d/pantau-backup`), pasang `nginx-main.conf`/`nginx-admin.conf` bila beda dengan server (diff dicetak, `nginx -t`, dikembalikan bila gagal), dan tulis `PERINGATAN` bila belum ada superadmin atau `server.env` masih ada di server.

Perintah di server yang butuh env service memakai `sudo systemd-run --uid=pantau --gid=pantau -p EnvironmentFile=/etc/pantau.env ...`, karena `/etc/pantau.env` hanya bisa dibaca root. Waktu di Riwayat Perubahan selalu WIB, apa pun zona waktu server.

### Pindah dari SQLite (sekali, sebelum deploy pertama versi PostgreSQL)

Produksi lama menyimpan data di `Data/pantau.db` (SQLite). `deploy/sqlite_ke_postgres.py` memindahkan semua tabel ke database PostgreSQL kosong dalam satu transaksi, lalu membandingkan jumlah baris dan total nominal per tabel; bila beda, dibatalkan. Kolom tahun diisi oleh migrasi saat start (`PANTAU_YEAR`).

1. `sudo systemctl stop pantau` (supaya tidak ada upload saat disalin).
2. `sqlite3 Data/pantau.db ".backup /var/www/pantau/backups/pantau-sqlite-terakhir.db"`.
3. `sudo -u postgres createuser evorastudio` (bila belum ada) dan `sudo -u postgres createdb -O evorastudio pantau`.
4. `.venv/bin/pip install "psycopg[binary]==3.3.3"` lalu `.venv/bin/python deploy/sqlite_ke_postgres.py backups/pantau-sqlite-terakhir.db "dbname=pantau"` (skrip disalin manual, tidak ikut `deploy.sh`).
5. Tambah ke `/etc/pantau.env`: `PANTAU_DATABASE_URL=dbname=pantau` (peer auth, tanpa kata sandi) dan `PANTAU_YEAR=2026`.
6. Jalankan `./deploy.sh` dari komputer lokal, lalu pemilik membuat superadmin (perintah ada di `PERINGATAN` deploy).

Kembali ke versi lama: `Data/pantau.db` tidak diubah oleh langkah di atas, jadi cukup pasang lagi kode lama dan hapus `PANTAU_DATABASE_URL` dari `/etc/pantau.env`; data yang masuk setelah pindah tidak ikut kembali.

Checklist lain:

- Sampai deploy berikutnya, backup harian produksi masih SQLite (`/etc/cron.d/pantau-backup` ke `/home/evorastudio/backup-sqlite/`, 14 hari); `deploy.sh` menimpa berkas cron itu dengan backup `pg_dump`.
- nginx domain utama: lihat bagian Keamanan di atas dan `nginx-main.conf`, dan pastikan port 8000 tidak terbuka ke internet.

### Staging (pentest, brute force, uji beban)

`https://staging-pantau.evora-studio.com`: monitoring di `/`, admin di `/admin`. Isinya hanya data palsu dari `deploy/staging_data.py`, dengan volume setara produksi; database atau backup produksi tidak pernah disalin ke staging. Staging berjalan di server produksi, tetapi terpisah:

- **Aplikasi**: user sistem `pantau-staging`, folder `/var/www/pantau-staging`, port 8020, unit `pantau-staging` (`deploy/pantau-staging.service`).
  - Batas: CPU 150%, RAM 2 GB tanpa swap, 256 task, prioritas CPU/IO setengah dari produksi.
  - Folder lain di `/var/www`, `/srv`, `/opt` dan `/home` tidak terlihat dari staging. Kodenya hanya-baca, dan aplikasi tidak bisa keluar ke internet (hanya loopback). Satu-satunya folder yang bisa ditulis adalah backup sebelum upload, di `/var/lib/pantau-staging/backups` (`PANTAU_BACKUP_DIR`, 700).
- **Database**: PostgreSQL 16 di container Docker `pantau-staging-pg` (`127.0.0.1:5433`, volume `pantau-staging-pgdata`), dibatasi 1 CPU, 1 GB RAM dan 200 proses. Database produksi tidak bisa dibuka dari staging (peer auth tanpa role staging, TCP butuh kata sandi produksi).
- **Env**: `/etc/pantau-staging.env` (root 600) berisi `PANTAU_STAGING=1` dan `PANTAU_SECRET_KEY` sendiri.
- **nginx**: `deploy/nginx-staging.conf`, dengan log `/var/log/nginx/pantau-staging.*` dan `X-Robots-Tag: noindex`.
  - Login dan ganti kata sandi dilonggarkan untuk uji brute force: 600/menit per IP.
  - Seluruh domain dibatasi 300 permintaan/detik dan 512 koneksi.
  - Batas aplikasi (10 salah sandi per IP mengunci 15 menit) sama dengan produksi.
- **Masih berbagi dengan produksi**: kernel, disk, jaringan/bandwidth, dan proses nginx. Uji beban berat sebaiknya di luar jam kerja.

Perintah, dari komputer lokal:

| Perintah | Hasil |
|---|---|
| `deploy/staging.sh setup` | Sekali saja: user, folder, env, database, unit, sertifikat dan nginx, lalu `deploy` + `reset` |
| `deploy/staging.sh deploy` | Kirim kode folder ini dan restart. Tanpa backup dan tanpa tes |
| `deploy/staging.sh reset` | Database dibuat ulang, diisi data palsu baru, dan akun uji dibuat dengan kata sandi acak baru di `~/pantau-staging-akun.txt` server (600) |
| `deploy/staging.sh stop` / `start` | Matikan atau nyalakan aplikasi dan database. Saat mati, nginx menampilkan halaman galat |
| `deploy/staging.sh hapus` | Bongkar total: nginx, sertifikat, unit, container + volume, env, folder dan user |

Generator menolak jalan bila `PANTAU_STAGING=1` tidak di-set, tabel penanda `staging_penanda` tidak ada, atau database sudah berisi data.

## Backup

Database disalin otomatis ke `backups/` (tidak ikut `deploy.sh`), dengan izin hanya pemilik:

- **Harian** pukul 01:15 lewat `/etc/cron.d/pantau-backup` yang dipasang `deploy.sh`; 7 terakhir disimpan.
- **Sebelum deploy**, oleh `deploy.sh`; 10 terakhir disimpan.
- **Sebelum upload yang mengganti data**, satu kali per upload walau berisi banyak bulan, lewat admin atau terminal; 10 terakhir disimpan.

Backup berupa `pg_dump` format custom (`*.dump`), jadi `pg_dump` (paket postgresql-client) wajib terpasang: tanpanya upload yang mengganti data ditolak. Memulihkan: `sudo systemctl stop pantau`, `pg_restore --clean --if-exists --no-owner --dbname="$PANTAU_DATABASE_URL" FILE.dump`, `sudo systemctl start pantau`.

## Surat (LibreOffice)

Surat Riktor/Riklap dibuat dari template .docx (diupload di admin-pantau, disimpan di database) lalu diubah ke PDF dengan LibreOffice: server wajib punya `soffice` di PATH (Debian/Ubuntu: `apt install libreoffice-writer-nogui` plus font yang dipakai template, mis. `fonts-liberation` / `fonts-crosextra-carlito`). Tanpa itu endpoint PDF menjawab 503. PDF tidak disimpan; unduh ulang membuat ulang dari template terpasang.

## Tahun

Satu database untuk semua tahun: tabel data punya kolom `tahun`, semua endpoint data menerima `?tahun=` (default tahun berjalan WIB). Tidak ada langkah pergantian tahun. Database lama (sebelum kolom tahun) dimigrasi otomatis saat start; barisnya diberi tahun `PANTAU_YEAR`.

## Struktur

```
backend/                     FastAPI
  main.py                    app, static mount
  config.py  db.py  auth.py  konfigurasi; koneksi, skema, migrasi & catatan riwayat (WIB); hash kata sandi, token, kunci login, hak akses
  users.py                   CLI superadmin pertama
  templating.py              penyusun HTML: <!-- @include file.html -->
  routers/monitoring.py      GET /, /api/data, /api/health
  routers/__init__.py        check_month, year (dipakai semua router)
  routers/akun.py            /api/auth/* (login, refresh, logout, password, me) dan /api/admin/users (Kelola User)
  routers/karyawan.py        GET /api/karyawan/meta; POST /search, /riwayat (hak ppu_bu; akun BU hanya BU-nya)
  routers/ppu_pn.py          GET /api/ppu-pn/satker, /detail; POST /peserta, /riwayat (hak ppu_pn; akun SKPD/Satker hanya miliknya)
  routers/admin.py           GET /admin, /api/admin/* (summary, template, upload, ppu-pn/upload, import, records, history)
  routers/bu.py              /api/bu/* BU L2, BU L3 (daftar, Ubah/Hapus BU), riwayat aktivitas BU, Monitoring Badan Usaha
  routers/aktivitas.py       /api/aktivitas/* daftar per bulan, rincian per BU, pilihan BU, tambah/ubah/hapus, log audit
  routers/surat.py           /api/surat/* (kandidat, buat, riwayat, unduh, batalkan) dan /api/admin/surat/template
  services/excel.py          baca Excel + deteksi kolom/bulan/jenis
  services/records.py        query & simpan tagihan/pembayaran
  services/normalize.py      parsing angka, KODE BU 8 digit, nama bulan
  services/karyawan.py       import Excel Karyawan + query Daftar Karyawan per bulan tagih
  services/ppu_pn.py         import Excel PPU PN + query SKPD/Satker/peserta/riwayat
  services/bu.py             baca/import Excel BU L2 dan L3, daftar, monitoring
  services/aktivitas.py      aktivitas BU: daftar, Semester N SKK, pilihan BU, aturan isian
  services/surat.py          isi template .docx (isian {nama}), nomor <urut>/V-03/<BBTT>, PDF via LibreOffice, zip
  services/backup.py         backup database harian dan sebelum data diganti

web/shared/design-system/    design system PANTAU (Figma "Design System"), dipakai pantau + admin-pantau
  tokens.css                 token --pantau-* (warna, tipografi, radius, ukuran kontrol, bayangan) + font Inter
  components.css             komponen p-*: tombol, field/select/combobox, tabel + pagination, card, metric, tabs, modal, toast, badge
  shell.css                  Sidebar (grup menu bersarang), Top bar 72px (jam WIB, filter Tahun, menu akun), Page head, layar login
web/shared/common.js         helper bersama: format, api()/apiDownload() (Bearer token, 401/403), Session (hak akun), komponen
                             (openModal, confirmDialog, combobox, dataTable, card, toolbar, metricCards), App (router hash, shell, login)
web/shared/icons.svg         sprite ikon DS (<use href="/shared/icons.svg#i-nama">); brand/ logo resmi
web/shared/vendor/           Chart.js 4.6.1, Tabulator 6.3.1, Inter 5.0.16 woff2 + OFL (salinan paket npm, tidak diubah)

web/monitoring/              pantau (/)
  index.html                 memuat CSS DS, common.js, lalu script halaman
  assets/js/app.js           menu + route (#/monitoring, #/ppu-bu/..., #/ppu-pn/...) dan hak tiap route
  assets/js/data.js          muat & agregasi data PPU BU per tahun, PPU PN per bulan, periode terpilih
  assets/js/                 monitoring.js, badan-usaha.js, karyawan.js (PPU BU), ppu-pn.js (SKPD, Satker, Karyawan PPU PN)

web/admin/                   admin-pantau (/admin)
  index.html                 memuat CSS DS + Tabulator, common.js, lalu script halaman
  assets/admin.css           tema spreadsheet (Tabulator), area upload, matriks hak
  assets/js/app.js           menu + route (#/<jenis>/upload|workspace|riwayat, #/users)
  assets/js/                 upload.js (JENIS per jenis data), workspace.js, riwayat.js, users.js (Kelola User), spreadsheet.js

Data/                        file Excel sumber
tests/                       butuh PostgreSQL khusus test (isinya dihapus) di PANTAU_TEST_DATABASE_URL, lihat tests/pg.py:
                             for t in test_aturan test_karyawan_tanggal test_ppu_pn test_migrasi test_http test_bu test_surat; do .venv/bin/python -m tests.$t; done
                             (requirements-dev.txt; test_http dan test_bu juga butuh pg_dump dan pg_restore; test_surat mengecek PDF sungguhan bila soffice ada)
                             GitHub Actions menjalankan semuanya tiap push (.github/workflows/test.yml)
```

## Format Excel yang dikenali

- **Upload per bulan**: di halaman Upload (menu Tagihan atau Pembayaran), tabel 12 bulan menampilkan status data tiap bulan. Tombol Upload/Ganti mengunci bulan, lalu memakai sheet yang bulannya cocok (atau sheet pertama) dan mengganti data bulan itu.
- **Template**: tombol "Unduh template" di judul halaman Upload membuka pilihan Bulan (tahun mengikuti filter Tahun); file berisi satu sheet bulan itu dan satu baris contoh berkode `CONTOH` yang dilewati saat upload. KODE BU berformat teks agar nol di depan tidak hilang.
- **Tagihan / Pembayaran**: satu sheet per bulan, kolom `NO | KODE BU | NAMA BU | Periode | Peserta | Nominal`. Jenis data mengikuti menu yang dibuka (nama file hanya dipakai untuk peringatan), bulan dari nama sheet atau kolom Periode.
- **Rekap**: kolom `Kode BU | Nama BU | Total Tagihan (...) | Total Bayar (...)`. Hanya kolom sesuai menu (Total Tagihan atau Total Bayar) yang disimpan, dan bulan dibaca dari judul kolom.

Pemetaan kolom dan bulan bisa diubah di layar upload sebelum disimpan. Opsi "Ganti seluruh data bulan yang sama" menghapus data jenis tersebut pada bulan itu sebelum menyimpan isi file; dialog konfirmasi menampilkan jumlah baris lama dan baru.

Semua sheet dalam satu upload disimpan sekaligus: bila satu bulan gagal, tidak ada yang tersimpan. Seluruh baris ditolak, dengan pesan per baris, bila ada isi yang salah: KODE BU bukan 8 digit, Noka bukan 13 digit, jumlah bukan angka atau negatif, atau Tanggal Bayar di luar bulan tagihnya.

## Data Karyawan

Excel Karyawan berisi satu sheet per bulan tagih (template: header satu baris Kode BU .. Bulan Tagih, Tanggal Bayar, Jumlah Bayar; file lama berheader 2 baris tetap terbaca).
Di database disimpan sebagai:

- `karyawan`: satu baris per peserta/keluarga per bulan tagih.
- `karyawan_pembayaran`: riwayat pembayaran, satu baris per peserta/keluarga per bulan yang ada pembayarannya.
  Menu Karyawan PPU BU menampilkan pembayaran terakhir sampai bulan tagih yang dipilih.

Diisi lewat web admin menu **Karyawan** (Upload Excel per bulan, Workspace, Riwayat) atau, untuk file setahun, dari terminal:

```bash
.venv/bin/python -m backend.services.karyawan Data/Karyawan.xlsx 2026   # ±5 detik; bulan tahun 2026 yang ada di file diganti
```

## Data PPU PN

Menu **PPU PN** di monitoring butuh hak Lihat PPU PN (akun SKPD/Satker hanya datanya sendiri). Dashboard punya tab PPU PN berisi ringkasan serta SKPD dan Satker tunggakan tertinggi. Filternya rentang bulan seperti tab PPU BU, tetapi angkanya posisi pada bulan akhir rentang karena saldo tidak boleh dijumlahkan antarbulan.
Sumbernya sheet `Gabungan` di file `PPU PN sd <bulan> <tahun>.xlsx`: satu baris per peserta/keluarga dengan kolom `SKPD`, `Satker`, `nmpst`, `pisapst`, `ketjnspeserta`, `bulan_menunggak`, `saldo`.
Total Tunggakan = jumlah `saldo`, sama dengan sheet `SKPD` dan `Satker` di file itu. Tabel menu berisi ringkasan; rincian per jenis peserta dan daftar Satker ada di popup Detail.
Disimpan di tabel `ppu_pn` (kolom di atas, ditambah `nokapst`, `nomor_hp`, `email`, `nohp_mobjkn`, `email_mobjkn` bila ada; alamat tidak disimpan). Diisi lewat web admin menu **PPU PN** (tombol Upload per bulan), atau dari terminal:

```bash
.venv/bin/python -m backend.services.ppu_pn "Data/PPU PN sd Oktober 2026.xlsx" 2026   # hanya data Oktober 2026 yang diganti
```

Bulan data diambil dari nama file, dan filter Bulan di ketiga menu hanya menampilkan bulan yang sudah diimport. Tahun tidak disimpan, sama dengan Daftar Karyawan.
