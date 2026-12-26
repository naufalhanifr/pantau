"""Periksa template surat yang tersimpan di database dengan aturan validasi saat ini (hanya membaca; isi template tidak dicetak).

    PANTAU_DATABASE_URL=... python -m deploy.cek_template

Dijalankan sebelum deploy aturan baru (mis. tolak makro/altChunk): template asli yang sudah ada harus tetap lolos."""
from backend.db import connect
from backend.services import surat

with connect() as conn:
    rows = conn.execute("SELECT jenis, nama_file, isi FROM surat_template ORDER BY jenis").fetchall()
if not rows:
    print("Tidak ada template tersimpan.")
failed = False
for row in rows:
    try:
        found = surat.scan(bytes(row["isi"]))
        print(f"{row['jenis']} ({row['nama_file']}): lolos; isian {len(found['isian'])}, tidak dikenal {len(found['tidak_dikenal'])}")
    except surat.SuratError as error:
        failed = True
        print(f"{row['jenis']} ({row['nama_file']}): DITOLAK: {error}")
raise SystemExit(1 if failed else 0)
