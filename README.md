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

- Seluruh pantau di balik login. Kata sandi disimpan sebagai hash scrypt. Salah 10× dari satu IP atau untuk satu akun dikunci 15 menit. Login berhasil dan gagal tercatat di log service beserta username dan IP-nya.
- Hak per menu (Lihat/Tambah/Ubah/Hapus) dan lingkup akun luar (BU, SKPD, Satker) dicek server di setiap endpoint, dibaca ulang dari database tiap permintaan.
- Token hanya di memori halaman: tombol Keluar, tutup tab, reload, atau pindah halaman = keluar, dan tokennya dicabut di server. Data di layar dihapus saat keluar.
- Keluar otomatis setelah 30 menit tanpa aktivitas atau saat koneksi terputus. Token dari server juga hanya berlaku 30 menit dan diperpanjang selama pengguna aktif.
- Nama dan No. JKN dikirim lewat body POST, bukan URL, supaya tidak tercatat di log nginx. Respons `/api/*` memakai `Cache-Control: no-store`; semua respons memakai header `Content-Security-Policy`, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`. Pustaka (Chart.js, Tabulator, Font Awesome) di-host sendiri di `web/shared/vendor/`.
- No. JKN peserta PPU PN (`nokapst`) disimpan hanya sebagai kunci riwayat dan tidak pernah dikirim ke browser.
- Jalankan di balik HTTPS. Hitungan gagal login dan token yang dicabut disimpan di memori satu proses: jalankan uvicorn satu worker (seperti `run.sh` dan `pantau.service`).
- `nginx-admin.conf`, `nginx-main.conf`, dan `pantau.service` tidak ikut `deploy.sh`. Dua yang terakhir adalah contoh yang belum pernah dibandingkan dengan server: bandingkan dulu dengan yang terpasang. Setelah mengubah nginx, salin ke `/etc/nginx/sites-available/` lalu `sudo nginx -t && sudo systemctl reload nginx`.
- nginx domain utama wajib meneruskan IP pengunjung: `proxy_set_header Host $host;` dan `proxy_set_header X-Forwarded-For $remote_addr;`. Tanpa itu semua pengunjung terhitung satu IP dan satu orang salah ketik bisa mengunci semua orang.

### Pesan error

Semua error memakai pesan berbahasa Indonesia yang menyebut langkah berikutnya, supaya pengguna tidak melihat kode mentah.

- **Backend** (`ERROR_MESSAGES` di `backend/main.py`): pesan bawaan per kode (404, 405, 422, 429, 500, 503 saat database tidak bisa dihubungi) bila route tidak memberi pesan sendiri. Browser yang membuka alamat yang tidak ada mendapat halaman `web/shared/error.html`, bukan teks JSON.
- **Frontend** (`PANTAU_ERROR_MESSAGES` di `web/shared/common.js`): untuk respons tanpa pesan dari backend, misalnya halaman error nginx (502, 504, 413) atau koneksi putus. Semua permintaan API lewat `pantauFetch`.
- **nginx**: saat backend mati atau terlalu lama (502/504), `nginx-admin.conf` dan `nginx-main.conf` menampilkan `web/shared/error.html`. Halaman ini mandiri tanpa CSS/JS luar, jadi tetap tampil walau backend mati. Path yang tidak ada diteruskan ke aplikasi supaya halaman 404-nya sama.

## Deploy

`./deploy.sh` hanya mengirim yang dipakai aplikasi: `backend/`, `web/`, `requirements.txt`, `run.sh`. Folder alat bantu/agent AI (`.claude`, `.cursor`, dan sejenisnya), test, dan file dokumentasi tidak ikut, dan sisa kiriman lama di server dihapus. Setelah restart, skrip mengatur izin `Data/`, memasang backup harian, dan memberi peringatan bila ada yang belum siap.

Catatan: `deploy.sh` masih untuk VPS lama berbasis SQLite dan sengaja dinonaktifkan selama migrasi PostgreSQL (lihat `POSTGRESQL-MIGRATION.md`). Waktu di Riwayat Perubahan selalu WIB, apa pun zona waktu server.

Checklist deploy pertama versi ini (skrip memeriksa nomor 1 dan 2 dan menulis `PERINGATAN` bila belum):

1. `/etc/pantau.env` berisi `PANTAU_SECRET_KEY` (ambil dari `server.env`), lalu `sudo systemctl restart pantau`. Superadmin pertama dibuat dengan `backend.users` (lihat Akun).
2. `nginx-admin.conf` terbaru terpasang. Tanpanya, upload/simpan file besar gagal 413 karena batas bawaan nginx 1 MB.
3. Data PPU PN terisi: web admin, menu PPU PN, Upload Excel.
4. nginx domain utama: lihat bagian Keamanan di atas dan `nginx-main.conf`, dan pastikan port 8000 tidak terbuka ke internet.

`./deploy.sh --with-data` juga menimpa `Data/` server dengan `Data/` lokal; database server dibackup dulu ke `~/pantau-backup/` di server.

## Backup

Database disalin otomatis ke `backups/` (di luar `Data/`, tidak ikut `deploy.sh`), dengan izin hanya pemilik:

- **Harian** pukul 01:15 lewat cron yang dipasang `deploy.sh`; 7 terakhir disimpan.
- **Sebelum upload yang mengganti data**, satu kali per upload walau berisi banyak bulan, lewat admin atau terminal; 10 terakhir disimpan.

Backup berupa `pg_dump` format custom (`*.dump`), jadi `pg_dump` (paket postgresql-client) wajib terpasang: tanpanya upload yang mengganti data ditolak. Memulihkan: `sudo systemctl stop pantau`, `pg_restore --clean --if-exists --no-owner --dbname="$PANTAU_DATABASE_URL" FILE.dump`, `sudo systemctl start pantau`.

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
  services/excel.py          baca Excel + deteksi kolom/bulan/jenis
  services/records.py        query & simpan tagihan/pembayaran
  services/normalize.py      parsing angka, KODE BU 8 digit, nama bulan
  services/karyawan.py       import Excel Karyawan + query Daftar Karyawan per bulan tagih
  services/ppu_pn.py         import Excel PPU PN + query SKPD/Satker/peserta/riwayat
  services/bu.py             baca/import Excel BU L2 dan L3, daftar, monitoring
  services/aktivitas.py      aktivitas BU: daftar, Semester N SKK, pilihan BU, aturan isian
  services/backup.py         backup database harian dan sebelum data diganti

web/shared/design-system/    komponen CSS bersama (monitoring + admin)
  base.css  table.css  buttons.css  select-menu.css  empty-state.css  login-card.css
  (warna dasar: --pantau-* di base.css)
  badge.css                  label status berwarna: pantau-badge (+ pantau-badge-success / pantau-badge-warning)
  pagination.css + pagination.js   tombol pagination tabel: pantauPagination(halaman, total, go)
  confirm-dialog.css/.js     modal konfirmasi: await pantauConfirm({ title, message, confirmText, tone })
  detail-modal.css/.js       popup detail + tabel: <dialog class="pantau-detail-modal">, buka dengan pantauOpenDetailModal(id)
  select-menu.css/.js        semua <select> otomatis tampil sebagai daftar opsi PANTAU
  app-shell.css/.js          header (jam WIB), sidebar (bisa diciutkan, grup menu opsional), footer: pantau-header / pantau-sidebar / pantau-footer
  layout.css  card.css       padding area konten (pantau-content), jarak antar blok (pantau-page, pantau-page-head), card (pantau-card)
  search-bar.css             searchbar: pantau-search
  dropdown-list.css/.js      list opsi dropdown (pantau-dropdown-list, scrollbar selalu terlihat); pantauPlaceDropdown() memilih muncul di bawah/atas
web/shared/common.js         MONTHS, escapeHtml, formatRupiah (monitoring + admin)
web/shared/vendor/           Chart.js 4.6.1, Tabulator 6.3.1, Font Awesome 6.4.0 (salinan paket npm, tidak diubah)
web/shared/tailwind.css      CSS Tailwind hasil build (tailwind.config.js di root). Build ulang setelah menambah class:
                             npx -y tailwindcss@3.4.17 -o web/shared/tailwind.css --minify

web/monitoring/
  index.html                 kerangka halaman (head + include + urutan script)
  partials/                  header, sidebar, footer, popup detail BU
  pages/                     dashboard.html, badan-usaha.html, karyawan.html, ppu-pn.html
  assets/css/pages/          common, dashboard, badan-usaha, business-detail, karyawan, ppu-pn
  assets/js/core/            api, utils, state, data, period-filter
  assets/js/layout/          navigation (pindah menu)
  assets/js/pages/           dashboard, dashboard-trend, badan-usaha, business-detail, karyawan(-auth), ppu-pn

web/admin/
  index.html  partials/  pages/ (upload, workspace, riwayat; isinya mengikuti menu jenis aktif)
  assets/css/                admin.css, spreadsheet.css (tema Tabulator)
  assets/js/                 core/, layout/, components/spreadsheet.js, pages/, main.js

Data/                        file Excel sumber
tests/                       butuh PostgreSQL khusus test (isinya dihapus) di PANTAU_TEST_DATABASE_URL, lihat tests/pg.py:
                             for t in test_aturan test_karyawan_tanggal test_ppu_pn test_http; do .venv/bin/python -m tests.$t; done
                             (requirements-dev.txt; test_http juga butuh pg_dump dan pg_restore)
                             GitHub Actions menjalankan semuanya tiap push (.github/workflows/test.yml)
```

HTML dipecah per menu, tetapi backend menyusunnya kembali menjadi satu dokumen. Urutan parsing dan eksekusi script di browser tetap sama seperti file tunggal.

## Format Excel yang dikenali

- **Upload per bulan**: di halaman Upload (menu Tagihan atau Pembayaran), tabel 12 bulan menampilkan status data tiap bulan. Tombol Upload/Ganti mengunci bulan, lalu memakai sheet yang bulannya cocok (atau sheet pertama) dan mengganti data bulan itu.
- **Template**: tombol "Download template" di judul halaman Upload (12 sheet, satu per bulan). KODE BU berformat teks agar nol di depan tidak hilang, dan sheet kosong dilewati saat upload.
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
