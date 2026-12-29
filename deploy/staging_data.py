"""Isi database STAGING dengan data palsu bervolume setara produksi, lalu cetak akun uji (kata sandi acak) ke stdout.

Hanya untuk staging: dijalankan oleh deploy/staging.sh reset di server, dengan env /etc/pantau-staging.env.
Tiga pengaman supaya tidak pernah mengisi database produksi:
  1. env PANTAU_STAGING=1 (hanya ada di /etc/pantau-staging.env),
  2. tabel penanda staging_penanda (dibuat staging.sh di database container staging, tidak ada di produksi),
  3. tabel perusahaan harus kosong.
Semua nama, nomor kartu, kode BU, nomor HP dan email dibuat acak; kode BU berawalan 99 dan nomor kartu 999 agar jelas palsu.
"""
import os
import random
import sys
from datetime import date, timedelta

from psycopg.types.json import Jsonb

from backend.auth import ALL_HAK, hash_password, new_password
from backend.db import connect, init_db
from backend.services import surat
from backend.services.bu import KONDISI_L3, STATUS_L3

TAHUN = 2026
BULAN = ("Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November")
rng = random.Random(int(os.environ.get("STAGING_SEED", "2026")))

SUKU = ("ra", "di", "an", "to", "su", "wi", "ja", "ya", "ni", "ka", "sa", "ri", "ma", "na", "lu", "pu", "ti", "da", "ga", "ha")
USAHA = ("Sejahtera", "Makmur", "Abadi", "Jaya", "Mandiri", "Sentosa", "Utama", "Prima", "Lestari", "Gemilang", "Karya", "Teknik",
         "Logistik", "Niaga", "Konstruksi", "Medika", "Pangan", "Tekstil", "Plastik", "Logam")


def kata() -> str:
    return "".join(rng.choice(SUKU) for _ in range(rng.randint(2, 3))).capitalize()


def orang() -> str:
    return f"{kata()} {kata()}".upper()


def perusahaan(i: int) -> tuple[str, str]:
    bentuk = rng.choice(("PT", "PT", "PT", "CV", "KOPERASI", "YAYASAN"))
    return f"99{i:06d}", f"{bentuk} UJI {kata().upper()} {rng.choice(USAHA).upper()} {i % 97}"


def copy(conn, table: str, columns: tuple[str, ...], rows: list[tuple]) -> None:
    with conn.cursor().copy(f"COPY {table} ({', '.join(columns)}) FROM STDIN") as cp:
        for row in rows:
            cp.write_row(row)


def guard(conn) -> None:
    if os.environ.get("PANTAU_STAGING") != "1":
        sys.exit("GAGAL: PANTAU_STAGING=1 tidak di-set; ini bukan env staging.")
    if not conn.execute("SELECT to_regclass('staging_penanda') IS NOT NULL AS ada").fetchone()["ada"]:
        sys.exit("GAGAL: tabel staging_penanda tidak ada; ini bukan database staging.")
    if conn.execute("SELECT COUNT(*) AS n FROM perusahaan").fetchone()["n"]:
        sys.exit("GAGAL: database staging sudah berisi data; pakai deploy/staging.sh reset (membuat database baru).")


def main() -> None:
    init_db()
    with connect() as conn:
        guard(conn)

        bu = [perusahaan(i) for i in range(1, 2501)]
        copy(conn, "perusahaan", ("kode_bu", "nama_bu"), bu)

        # Tagihan dan pembayaran: 2.380 BU Januari-September, 2.430 Oktober, 2.500 November (seperti pola produksi).
        tagihan, bayar = [], []
        for b, bulan in enumerate(BULAN):
            aktif = 2380 if b < 9 else 2430 if b == 9 else 2500
            for kode, nama in bu[:aktif]:
                peserta = min(int(rng.paretovariate(1.3)) * 3, 1100)
                nominal = peserta * rng.randint(150_000, 700_000)
                tagihan.append((TAHUN, kode, bulan, bulan, peserta, nominal, nama))
                lunas = rng.random()
                dibayar = nominal if lunas < 0.75 else int(nominal * rng.random()) if lunas < 0.9 else 0
                bayar.append((TAHUN, kode, bulan, bulan, peserta if dibayar else 0, dibayar, nama))
        kolom = ("tahun", "kode_bu", "bulan", "periode", "peserta", "nominal", "nama_bu")
        copy(conn, "tagihan", kolom, tagihan)
        copy(conn, "pembayaran", kolom, bayar)

        # Karyawan menunggak: ±19 rb peserta dengan keluarganya (±29 rb kartu), tiap bulan ±56% muncul -> ±195 rb baris.
        keluarga, noka = [], 999_000_000_0000
        for _ in range(19_000):
            kode, nama_bu = rng.choice(bu[:1800])
            noka += 1
            kepala, nama_kepala = f"{noka:013d}", orang()
            anggota = [(kepala, nama_kepala, "Peserta")]
            for status in rng.choices(("Istri", "Suami", "Anak", "Keluarga Tambahan"), (36, 4, 48, 1), k=rng.choice((0, 0, 0, 1, 1, 2))):
                noka += 1
                anggota.append((f"{noka:013d}", orang(), status))
            keluarga += [(kode, nama_bu, kepala, nama_kepala, *a) for a in anggota]
        karyawan, kar_bayar = [], []
        for b, bulan in enumerate(BULAN):
            for kode, nama_bu, kepala, nama_kepala, noka_kel, nama_kel, status in keluarga:
                if rng.random() < 0.56:
                    menunggak = rng.randint(1, 24)
                    tagih = menunggak * rng.choice((35_000, 42_000, 100_000, 150_000))
                    karyawan.append((TAHUN, bulan, f"{bulan} {TAHUN}", kode, nama_bu, kepala, nama_kepala, noka_kel, nama_kel, status, menunggak, tagih))
                    if rng.random() < 0.045:
                        hari = date(TAHUN, b + 1, rng.randint(1, 28))
                        kar_bayar.append((TAHUN, bulan, noka_kel, hari.isoformat(), tagih))
        copy(conn, "karyawan", ("tahun", "bulan", "periode", "kode_bu", "nama_bu", "noka_peserta", "nama_peserta", "noka_keluarga",
                                "nama_keluarga", "status", "bulan_menunggak", "nominal_tagihan"), karyawan)
        copy(conn, "karyawan_pembayaran", ("tahun", "bulan", "noka_keluarga", "tanggal_bayar", "jumlah_bayar"), kar_bayar)

        # PPU PN Oktober: 52 SKPD, 355 satker, ±3 rb peserta; sebagian punya HP/email palsu (domain .invalid).
        skpd = [f"DINAS UJI {kata().upper()} {i}" for i in range(1, 53)]
        satker = [(rng.choice(skpd), f"SATKER UJI {kata().upper()} {i}") for i in range(1, 356)]
        ppu = []
        for i in range(3064):
            s, k = rng.choice(satker)
            noka += 1
            kontak = rng.random() < 0.3
            ppu.append((TAHUN, "Oktober", s, k, orang(), rng.choices(("Peserta", "Istri", "Suami", "Anak", "Keluarga Tambahan"), (42, 15, 7, 36, 1))[0],
                        rng.choice(("PEGAWAI PEMERINTAH DENGAN PERJANJIAN KERJA", "PNS DAERAH")), rng.randint(0, 24), rng.randint(0, 3_000_000),
                        f"{noka:013d}", f"0899{rng.randint(0, 99_999_999):08d}" if kontak else None,
                        f"uji{i}@contoh.invalid" if kontak else None, None, None))
        copy(conn, "ppu_pn", ("tahun", "bulan", "skpd", "satker", "nama_peserta", "status", "jenis", "bulan_menunggak", "saldo", "nokapst",
                              "nomor_hp", "email", "nohp_mobjkn", "email_mobjkn"), ppu)

        for jenis, bulan in [("karyawan", ", ".join(BULAN[:9])), ("ppu_pn", "")] + [(j, b) for b in BULAN[9:] for j in ("tagihan", "pembayaran", "karyawan")]:
            conn.execute("INSERT INTO import_log (tahun, action, source, jenis, bulan, rows_written, detail) VALUES (%s, 'upload', %s, %s, %s, %s, %s)",
                         (TAHUN, f"data-palsu-{jenis}.xlsx", jenis, bulan, rng.randint(2000, 20000), Jsonb({"staging": True})))

        # BU L2 (300 BU per bulan) dan L3 (600 BU).
        l2 = []
        for b, bulan in enumerate(BULAN):
            for kode, nama in rng.sample(bu, 300):
                piutang = rng.randint(1, 200) * 500_000
                dibayar = piutang if rng.random() < 0.4 else rng.randint(0, piutang)
                sisa = piutang - dibayar
                tgl = date(TAHUN, b + 1, rng.randint(1, 28)) if dibayar else None
                l2.append((TAHUN, bulan, kode, nama, rng.randint(1, 12), piutang, dibayar, sisa, tgl, "Lunas" if sisa == 0 else "Belum Bayar"))
        copy(conn, "bu_l2", ("tahun", "bulan", "kode_bu", "nama_bu", "jml_bulan_menunggak", "total_piutang", "jumlah_bayar", "sisa_piutang",
                             "tanggal_bayar", "status"), l2)
        l3 = []
        for kode, nama in rng.sample(bu, 600):
            nilai = rng.randint(10, 2000) * 1_000_000
            terbayar = rng.randint(0, nilai)
            l3.append((TAHUN, kode, nama, rng.randint(3, 36), nilai, terbayar, nilai - terbayar, rng.choice(STATUS_L3 + (None,)),
                       date(TAHUN, rng.randint(1, 11), rng.randint(1, 28)) if terbayar else None, rng.choice(KONDISI_L3 + (None,))))
        copy(conn, "bu_l3", ("tahun", "kode_bu", "nama_bu", "jml_bulan_menunggak", "nilai_piutang", "piutang_terbayar", "sisa_piutang",
                             "status_kepatuhan", "tanggal_terakhir_bayar", "kondisi_bu"), l3)

        # Aktivitas 2026 (±4 rb) dan surat untuk sebagian pemeriksaan kantor (Riktor) dan lapangan (Riklap) yang sudah lewat.
        today = date.today()
        hasil = {"lapangan": ("Ditemukan", "Tidak ditemukan"), "kantor": ("Hadir", "Tidak hadir"), "skk": ("Hadir", "Tidak hadir"), "lapse": ()}
        aktivitas = []
        for _ in range(4000):
            jenis = rng.choices(("lapangan", "kantor", "skk", "lapse"), (40, 35, 15, 10))[0]
            kode, nama = rng.choice(bu)
            tgl = date(TAHUN, 1, 2) + timedelta(days=rng.randint(0, 362))
            mulai = rng.choice(("08:00", "08:30", "09:00", "10:00", "13:00", "14:30")) if jenis == "kantor" else None
            selesai = f"{int(mulai[:2]) + 1:02d}{mulai[2:]}" if mulai else None
            isi = rng.choice(hasil[jenis]) if hasil[jenis] and tgl < today and rng.random() < 0.85 else None
            aktivitas.append((jenis, kode, nama, tgl, mulai, selesai, isi, rng.choice(("", "", "Catatan uji"))))
        copy(conn, "aktivitas", ("jenis", "kode_bu", "nama_bu", "tanggal", "jam_mulai", "jam_selesai", "hasil", "catatan"), aktivitas)

        rows = conn.execute("SELECT id, jenis, kode_bu, nama_bu, tanggal FROM aktivitas WHERE jenis IN ('kantor', 'lapangan') AND tanggal < %s "
                            "ORDER BY tanggal, id", (today,)).fetchall()
        urut: dict[str, int] = {}
        surat_rows = []
        for row in rows:
            if rng.random() > 0.6:
                continue
            tanggal_surat = row["tanggal"] - timedelta(days=7)
            periode = surat.periode(tanggal_surat)
            urut[periode] = urut.get(periode, 0) + 1
            batal = rng.random() < 0.03
            surat_rows.append(("riktor" if row["jenis"] == "kantor" else "riklap", row["id"], row["kode_bu"], row["nama_bu"], row["tanggal"],
                               urut[periode], periode, tanggal_surat, "uji-superadmin",
                               "uji-superadmin" if batal else None, row["tanggal"] if batal else None))
        copy(conn, "surat", ("jenis", "aktivitas_id", "kode_bu", "nama_bu", "tanggal_pemeriksaan", "nomor_urut", "periode", "tanggal_surat",
                             "dibuat_oleh", "dibatalkan_oleh", "dibatalkan_at"), surat_rows)
        for jenis in ("riktor", "riklap"):
            conn.execute("INSERT INTO surat_template (jenis, nama_file, isi, diupload_oleh) VALUES (%s, %s, %s, 'uji-superadmin')",
                         (jenis, f"CONTOH {jenis}.docx", surat.sample(jenis)))

        # Akun uji: semua jenis akun, kata sandi acak, tidak wajib ganti (alat pentest bisa langsung login).
        lihat = sorted(h for h in ALL_HAK if h.endswith(":lihat"))
        akun = [
            ("uji-superadmin", "superadmin", None, None, None, []),
            ("uji-pegawai-penuh", "pegawai", None, None, None, sorted(ALL_HAK)),
            ("uji-pegawai-lihat", "pegawai", None, None, None, lihat),
            ("uji-pegawai-tanpa-hak", "pegawai", None, None, None, []),
            ("uji-bu", "bu", bu[0][0], None, None, []),
            ("uji-bu-2", "bu", bu[1][0], None, None, []),
            ("uji-skpd", "skpd", None, satker[0][0], None, []),
            ("uji-satker", "satker", None, satker[0][0], satker[0][1], []),
        ]
        print("# Akun uji PANTAU STAGING (data palsu). Jangan dipakai di produksi.")
        for username, jenis, kode, s, k, hak in akun:
            password = new_password()
            conn.execute("INSERT INTO users (username, nama, jenis, kode_bu, skpd, satker, hak, password_hash, must_change_password) "
                         "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, FALSE)", (username, username, jenis, kode, s, k, hak, hash_password(password)))
            print(f"{username}\t{jenis}\t{password}")

        counts = {t: conn.execute(f"SELECT COUNT(*) AS n FROM {t}").fetchone()["n"] for t in (
            "perusahaan", "tagihan", "pembayaran", "karyawan", "karyawan_pembayaran", "ppu_pn", "bu_l2", "bu_l3", "aktivitas", "surat", "users")}
    print("# " + ", ".join(f"{t} {n}" for t, n in counts.items()))


if __name__ == "__main__":
    main()
