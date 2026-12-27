#!/usr/bin/env bash
# Deploy PANTAU ke produksi: kode aplikasi di server disamakan persis dengan folder ini.
# Dikirim lewat git archive HEAD (tanpa rsync lokal, jadi jalan dari Git Bash di Windows): berkas yang dikirim wajib sudah di-commit.
# Database PostgreSQL dibackup dulu, karena start pertama versi baru menjalankan migrasi skema (backend/db.py init_db).
# Data dari SQLite lama dipindah sekali, terpisah, dengan deploy/sqlite_ke_postgres.py (lihat README "Deploy").
set -euo pipefail
cd "$(dirname "$0")"

HOST=evorastudio@103.196.152.16
APP=/var/www/pantau
# ~ diurai ssh sendiri: HOME di Windows bisa berisi spasi.
RSH="ssh -i ~/.ssh/NAUFAL-WINDOWS -o IdentitiesOnly=yes"

# Yang dikirim adalah commit HEAD; perubahan yang belum di-commit akan tertinggal, jadi ditolak.
SENT=(backend web requirements.txt run.sh nginx-main.conf nginx-admin.conf pantau.service deploy/soffice-nonet deploy/apparmor-pantau-soffice)
[ -z "$(git status --porcelain -- "${SENT[@]}")" ] || { echo "GAGAL: ada perubahan belum di-commit di ${SENT[*]}; commit dulu." >&2; exit 1; }

# Bagian di server memakai heredoc berkutip: variabel di dalamnya milik server, bukan lokal. Argumen pertamanya $APP.
remote() { $RSH "$HOST" bash -s -- "$APP"; }

# 1. Periksa server sebelum mengubah apa pun: bila gagal, server tetap di versi lama.
remote <<'REMOTE'
set -euo pipefail
APP=$1; cd "$APP"
missing=()
for v in PANTAU_DATABASE_URL PANTAU_SECRET_KEY PANTAU_YEAR; do sudo -n grep -q "^$v=" /etc/pantau.env || missing+=("$v"); done
[ ${#missing[@]} -eq 0 ] || { echo "GAGAL: /etc/pantau.env belum berisi ${missing[*]}; deploy dibatalkan." >&2; exit 1; }
for bin in pg_dump soffice; do command -v "$bin" >/dev/null || { echo "GAGAL: $bin belum terpasang (README Backup / Surat)." >&2; exit 1; }; done
user=$(systemctl show -p User --value pantau)
# Perintah dengan user dan env yang sama dengan pantau.service (/etc/pantau.env hanya bisa dibaca root).
as_service() { sudo -n systemd-run --uid="$user" --gid="$user" -p EnvironmentFile=/etc/pantau.env -p WorkingDirectory="$APP" --pipe --wait --quiet "$@"; }
tables=$(as_service /bin/sh -c 'psql "$PANTAU_DATABASE_URL" -Atc "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = '"'"'tagihan'"'"'"')
if [ "$tables" != 1 ]; then
  echo "GAGAL: database di PANTAU_DATABASE_URL tidak bisa dibuka atau belum berisi data PANTAU." >&2
  [ -f Data/pantau.db ] && echo "Data masih di SQLite (Data/pantau.db): pindahkan dulu dengan deploy/sqlite_ke_postgres.py (README Deploy)." >&2
  exit 1
fi
REMOTE

# 2. Paket Python dipasang sebelum kode dikirim.
# Kode milik root dan hanya-baca bagi service (user pantau).
git show HEAD:requirements.txt | $RSH "$HOST" "sudo -n tee $APP/requirements.txt >/dev/null"
remote <<'REMOTE'
set -euo pipefail
cd "$1"
[ -d .venv ] || sudo -n python3 -m venv .venv
sudo -n .venv/bin/pip install -q -r requirements.txt
REMOTE

# 3. Backup database sebelum kode baru (dan migrasinya) jalan. Gagal = deploy berhenti di sini, kode lama tetap terpasang.
remote <<'REMOTE'
set -euo pipefail
APP=$1; cd "$APP"
user=$(systemctl show -p User --value pantau)
# PANTAU_DATABASE_URL produksi memakai peer auth (tanpa kata sandi), jadi aman dipakai sebagai argumen pg_dump.
sudo -n systemd-run --uid="$user" --gid="$user" -p EnvironmentFile=/etc/pantau.env -p WorkingDirectory="$APP" --pipe --wait --quiet /bin/sh -c '
  set -e
  dir=${PANTAU_BACKUP_DIR:-backups}; mkdir -p -m 700 "$dir"
  file="$(realpath -m "$dir")/pantau-sebelum-deploy-$(date +%Y%m%d-%H%M%S).dump"
  pg_dump --format=custom --no-owner --no-acl --dbname="$PANTAU_DATABASE_URL" --file="$file"
  chmod 600 "$file"; pg_restore --list "$file" >/dev/null
  ls -t "$dir"/pantau-sebelum-deploy-*.dump | tail -n +11 | xargs -r rm --
  echo "Backup: $file"'
REMOTE

# 4. Kirim kode. Daftar putih: hanya yang dibutuhkan aplikasi saat jalan; folder alat bantu/agent AI, test, dan dokumentasi tidak ikut.
# git archive (core.autocrlf=false: tetap LF dari Windows) diekstrak ke folder sementara di server, lalu sudo rsync di sana:
# tanpa -o/-g (berkas baru dimiliki root), sisa kiriman lama di dalam daftar putih dihapus.
git -c core.autocrlf=false archive HEAD backend web requirements.txt run.sh \
  | $RSH "$HOST" "set -e; t=\$(mktemp -d); trap 'rm -rf \"\$t\"' EXIT; tar -x -C \"\$t\"
      sudo -n rsync -rlt --delete --chmod=u=rwX,go=rX --exclude __pycache__ --exclude .DS_Store \
        --include '/backend/***' --include '/web/***' --include /requirements.txt --include /run.sh --exclude '*' \"\$t\"/ $APP/"

# Config nginx dikirim ke ~/pantau-nginx (dipasang di langkah 5). Tanpa \r: berkas repo memakai CRLF.
$RSH "$HOST" 'mkdir -p -m 700 ~/pantau-nginx'
tr -d '\r' < nginx-main.conf | $RSH "$HOST" 'cat > ~/pantau-nginx/pantau'
tr -d '\r' < nginx-admin.conf | $RSH "$HOST" 'cat > ~/pantau-nginx/pantau-admin'
tr -d '\r' < pantau.service | $RSH "$HOST" 'cat > ~/pantau-nginx/pantau.service'
for f in soffice-nonet apparmor-pantau-soffice; do tr -d '\r' < "deploy/$f" | $RSH "$HOST" "cat > ~/pantau-nginx/$f"; done

# 5. Restart (migrasi jalan saat start), cek, pasang backup harian, perbarui nginx.
remote <<'REMOTE'
set -euo pipefail
APP=$1; cd "$APP"
# Sisa kiriman versi lama di luar daftar putih (tidak dihapus rsync karena dikecualikan).
sudo -n rm -rf .agents .augment .claude .cline .codebuddy .codewhale .codex .continue .cursor .factory .gemini .github .hermes .kilocode \
  .kiro .opencode .qoder .roo .trae .warp .windsurf AGENTS.md CLAUDE.md DESIGN.md README.md deploy.sh tailwind.config.js tests _backup \
  nginx-admin.conf nginx-main.conf pantau.service requirements-dev.txt
# soffice tanpa jaringan (wrapper + profil AppArmor) dan unit; wrapper diuji sebagai user service sebelum restart.
# .pyc dibuat saat deploy: kode hanya-baca bagi service, jadi Python tidak bisa menulisnya sendiri.
sudo -n .venv/bin/python -m compileall -q backend
sudo -n install -d -m 755 /usr/local/lib/pantau/bin
sudo -n install -m 755 -o root -g root ~/pantau-nginx/soffice-nonet /usr/local/lib/pantau/bin/soffice
sudo -n install -m 644 -o root -g root ~/pantau-nginx/apparmor-pantau-soffice /etc/apparmor.d/pantau-soffice
sudo -n apparmor_parser -r /etc/apparmor.d/pantau-soffice
svc_user=$(systemctl show -p User --value pantau)
sudo -n systemd-run --uid="$svc_user" --gid="$svc_user" --pipe --wait --quiet /usr/local/lib/pantau/bin/soffice --version >/dev/null \
  || { echo "GAGAL: soffice tanpa jaringan tidak bisa jalan; service tidak di-restart." >&2; exit 1; }
if ! sudo -n cmp -s ~/pantau-nginx/pantau.service /etc/systemd/system/pantau.service; then
  sudo -n cp -p /etc/systemd/system/pantau.service ~/pantau-nginx/pantau.service.sebelum-deploy
  sudo -n install -m 644 -o root -g root ~/pantau-nginx/pantau.service /etc/systemd/system/pantau.service
  sudo -n systemctl daemon-reload
  echo "pantau.service diperbarui (lama: ~/pantau-nginx/pantau.service.sebelum-deploy)"
fi
sudo -n systemctl restart pantau
for _ in $(seq 1 60); do curl -fs -o /dev/null http://127.0.0.1:8000/api/health && break; sleep 1; done
systemctl is-active pantau
curl -fsS -o /dev/null -w 'HTTP %{http_code}\n' http://127.0.0.1:8000/
curl -fsS -o /dev/null http://127.0.0.1:8000/api/health
user=$(systemctl show -p User --value pantau)
# Backup harian 01:15 sebagai user service dengan env-nya; berkas cron.d ditimpa, jadi deploy berulang tidak menggandakan jadwal.
echo "15 1 * * * root systemd-run --uid=$user --gid=$user -p EnvironmentFile=/etc/pantau.env -p WorkingDirectory=$APP --wait --quiet $APP/.venv/bin/python -m backend.services.backup harian" \
  | sudo -n tee /etc/cron.d/pantau-backup >/dev/null
superadmin=$(sudo -n systemd-run --uid="$user" --gid="$user" -p EnvironmentFile=/etc/pantau.env --pipe --wait --quiet /bin/sh -c \
  'psql "$PANTAU_DATABASE_URL" -Atc "SELECT COUNT(*) FROM users WHERE jenis = '"'"'superadmin'"'"' AND aktif"')
[ "$superadmin" != 0 ] || echo "PERINGATAN: belum ada superadmin. Pemilik menjalankan di server: cd $APP && sudo systemd-run --uid=$user --gid=$user -p EnvironmentFile=/etc/pantau.env -p WorkingDirectory=$APP --pty .venv/bin/python -m backend.users superadmin <username> --prompt"
# nginx dari repo (nginx-main.conf, nginx-admin.conf = config produksi + perubahan): hanya berkas yang beda, diff dicetak.
# nginx -t gagal = semua berkas yang diganti dipulihkan.
new=(); for name in pantau pantau-admin; do
  sudo -n cmp -s "$HOME/pantau-nginx/$name" "/etc/nginx/sites-available/$name" && continue
  diff -u "/etc/nginx/sites-available/$name" "$HOME/pantau-nginx/$name" || true
  sudo -n cp -p "/etc/nginx/sites-available/$name" "$HOME/pantau-nginx/$name.sebelum-deploy"
  sudo -n install -m 644 -o root -g root "$HOME/pantau-nginx/$name" "/etc/nginx/sites-available/$name"
  new+=("$name")
done
if [ ${#new[@]} -gt 0 ]; then
  if sudo -n nginx -t 2>/dev/null; then sudo -n systemctl reload nginx && echo "nginx diperbarui: ${new[*]}"
  else
    for name in "${new[@]}"; do sudo -n install -m 644 -o root -g root "$HOME/pantau-nginx/$name.sebelum-deploy" "/etc/nginx/sites-available/$name"; done
    echo "PERINGATAN: nginx -t gagal; config ${new[*]} dikembalikan (upload besar bisa 413, login tanpa rate limit nginx)."
  fi
fi
for v in PANTAU_ADMIN_PASSWORD PANTAU_KARYAWAN_PASSWORD PANTAU_PPU_PN_PASSWORD PANTAU_TOKEN_TTL; do
  sudo -n grep -q "^$v=" /etc/pantau.env && echo "Catatan: $v di /etc/pantau.env tidak dipakai lagi dan boleh dihapus."
done
[ ! -f server.env ] || echo "PERINGATAN: $APP/server.env (berisi rahasia) masih ada di server; hapus bila isinya sudah ada di /etc/pantau.env."
true
REMOTE
