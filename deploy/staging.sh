#!/usr/bin/env bash
# STAGING PANTAU (https://staging-pantau.evora-studio.com) di server produksi, terpisah dari produksi:
# user sistem pantau-staging, folder /var/www/pantau-staging, port 8020, unit pantau-staging (cgroup dibatasi),
# PostgreSQL di container Docker pantau-staging-pg (127.0.0.1:5433, dibatasi), env /etc/pantau-staging.env, vhost nginx sendiri.
# Hanya data palsu (deploy/staging_data.py). Skrip ini tidak menyebut path, service, atau database produksi.
#
#   deploy/staging.sh setup    sekali: user, folder, env, database, unit, sertifikat, nginx; lalu deploy + reset
#   deploy/staging.sh deploy   kirim commit HEAD folder ini (backend/ web/ deploy/staging_data.py; wajib sudah di-commit) lalu restart
#   deploy/staging.sh reset    hapus database staging, buat baru, isi data palsu, akun uji baru -> ~/pantau-staging-akun.txt (600)
#   deploy/staging.sh stop     matikan aplikasi dan database staging (nginx menampilkan halaman galat)
#   deploy/staging.sh start    nyalakan lagi
#   deploy/staging.sh hapus    bongkar total: nginx, sertifikat, unit, container + volume, env, folder, user
set -euo pipefail
cd "$(dirname "$0")/.."

HOST=evorastudio@103.196.152.16
# ~ diurai ssh sendiri: HOME di Windows bisa berisi spasi.
RSH="ssh -i ~/.ssh/NAUFAL-WINDOWS -o IdentitiesOnly=yes"
remote() { $RSH "$HOST" bash -s; }

# Variabel bersama untuk semua bagian di server (heredoc berkutip: tidak ada ekspansi lokal).
read -r -d '' COMMON <<'COMMON' || true
set -euo pipefail
APP=/var/www/pantau-staging
SVC=pantau-staging
ENVF=/etc/pantau-staging.env
DB=pantau-staging-pg
VOL=pantau-staging-pgdata
DOMAIN=staging-pantau.evora-studio.com
as_staging() { sudo -n systemd-run --uid=$SVC --gid=$SVC -p EnvironmentFile=$ENVF -p WorkingDirectory=$APP --pipe --wait --quiet "$@"; }
db_start() {
  if ! sudo -n docker inspect $DB >/dev/null 2>&1; then
    sudo -n docker run -d --name $DB --restart unless-stopped --cpus 1 --memory 1g --memory-swap 1g --pids-limit 200 --shm-size 256m \
      --env-file /etc/pantau-staging.db.env -e POSTGRES_USER=pantau -e POSTGRES_DB=pantau \
      -v $VOL:/var/lib/postgresql/data -p 127.0.0.1:5433:5432 postgres:16-alpine \
      -c shared_buffers=256MB -c max_connections=100 >/dev/null
  else
    sudo -n docker start $DB >/dev/null
  fi
  for _ in $(seq 60); do sudo -n docker exec $DB pg_isready -q -U pantau -d pantau 2>/dev/null && return; sleep 1; done
  echo "GAGAL: database staging tidak siap." >&2; exit 1
}
COMMON

case "${1:-}" in
setup)
  { echo "$COMMON"; cat <<'REMOTE'; } | remote
id $SVC >/dev/null 2>&1 || sudo -n useradd --system --home-dir $APP --no-create-home --shell /usr/sbin/nologin $SVC
sudo -n install -d -o "$USER" -g "$USER" -m 755 $APP
if ! sudo -n test -f $ENVF; then
  pw=$(openssl rand -hex 24)
  printf 'PANTAU_STAGING=1\nPANTAU_YEAR=2026\nPANTAU_SECRET_KEY=%s\nPANTAU_DATABASE_URL=host=127.0.0.1 port=5433 dbname=pantau user=pantau password=%s\n' \
    "$(openssl rand -hex 32)" "$pw" | sudo -n install -m 600 -o root -g root /dev/stdin $ENVF
  printf 'POSTGRES_PASSWORD=%s\n' "$pw" | sudo -n install -m 600 -o root -g root /dev/stdin /etc/pantau-staging.db.env
fi
sudo -n docker pull -q postgres:16-alpine >/dev/null
db_start
if ! sudo -n test -d /etc/letsencrypt/live/$DOMAIN; then
  # Sertifikat pertama: vhost HTTP sementara, lalu certbot certonly (konfigurasi final dipasang deploy).
  printf 'server { listen 80; listen [::]:80; server_name %s; location / { return 404; } }\n' $DOMAIN | sudo -n tee /etc/nginx/sites-available/$SVC >/dev/null
  sudo -n ln -sf /etc/nginx/sites-available/$SVC /etc/nginx/sites-enabled/$SVC
  sudo -n nginx -t -q && sudo -n systemctl reload nginx
  sudo -n certbot certonly --nginx -d $DOMAIN --non-interactive --quiet
fi
REMOTE
  "$0" deploy
  "$0" reset
  ;;

deploy)
  # Kode dimiliki evorastudio dan hanya-baca bagi service: celah di staging tidak bisa mengubah kodenya sendiri.
  $RSH "$HOST" "test -d /var/www/pantau-staging" || { echo "GAGAL: jalankan deploy/staging.sh setup dulu." >&2; exit 1; }
  # Yang dikirim adalah commit HEAD (git archive, LF juga dari Windows, tanpa rsync lokal); perubahan belum di-commit ditolak.
  # umask 022: berkas hasil ekstrak 644/755 seperti sebelumnya (umask evorastudio 002 membuatnya bisa ditulis grup).
  SENT=(backend web requirements.txt deploy/staging_data.py deploy/pantau-staging.service deploy/nginx-staging.conf deploy/soffice-nonet deploy/apparmor-pantau-soffice)
  [ -z "$(git status --porcelain -- "${SENT[@]}")" ] || { echo "GAGAL: ada perubahan belum di-commit di ${SENT[*]}; commit dulu." >&2; exit 1; }
  git -c core.autocrlf=false archive HEAD "${SENT[@]}" \
    | $RSH "$HOST" "set -e; umask 022; t=\$(mktemp -d); trap 'rm -rf \"\$t\"' EXIT; tar -x -C \"\$t\"
        rsync -a --delete --exclude __pycache__ \"\$t\"/backend \"\$t\"/web \"\$t\"/requirements.txt /var/www/pantau-staging/
        rsync -a \"\$t\"/deploy/staging_data.py /var/www/pantau-staging/deploy/
        cp \"\$t\"/deploy/pantau-staging.service \"\$t\"/deploy/nginx-staging.conf \"\$t\"/deploy/soffice-nonet \"\$t\"/deploy/apparmor-pantau-soffice /tmp/"
  { echo "$COMMON"; cat <<'REMOTE'; } | remote
cd $APP
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q --disable-pip-version-check -r requirements.txt
# soffice tanpa jaringan: wrapper + profil AppArmor (sama dengan produksi, lihat deploy/soffice-nonet).
sudo -n install -d -m 755 /usr/local/lib/pantau/bin
sudo -n install -m 755 -o root -g root /tmp/soffice-nonet /usr/local/lib/pantau/bin/soffice
sudo -n install -m 644 -o root -g root /tmp/apparmor-pantau-soffice /etc/apparmor.d/pantau-soffice
sudo -n apparmor_parser -r /etc/apparmor.d/pantau-soffice
sudo -n install -m 644 -o root -g root /tmp/pantau-staging.service /etc/systemd/system/$SVC.service
sudo -n systemctl daemon-reload
sudo -n systemctl enable -q $SVC
db_start
sudo -n systemctl restart $SVC
for _ in $(seq 30); do curl -fs -o /dev/null http://127.0.0.1:8020/api/health && break; sleep 1; done
echo "service: $(systemctl is-active $SVC), health: $(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8020/api/health)"
# nginx: pasang bila berbeda; gagal nginx -t -> kembalikan yang lama (nginx produksi tidak ikut tersentuh).
avail=/etc/nginx/sites-available/$SVC
if ! sudo -n cmp -s /tmp/nginx-staging.conf $avail; then
  sudo -n cp -a $avail $avail.sebelumnya 2>/dev/null || true
  sudo -n install -m 644 /tmp/nginx-staging.conf $avail
  sudo -n ln -sf $avail /etc/nginx/sites-enabled/$SVC
  if sudo -n nginx -t -q; then sudo -n systemctl reload nginx; echo "nginx staging diperbarui"
  else sudo -n cp -a $avail.sebelumnya $avail; echo "GAGAL: nginx -t; konfigurasi staging lama dipulihkan." >&2; exit 1; fi
fi
rm -f /tmp/pantau-staging.service /tmp/nginx-staging.conf /tmp/soffice-nonet /tmp/apparmor-pantau-soffice
REMOTE
  ;;

reset)
  { echo "$COMMON"; cat <<'REMOTE'; } | remote
sudo -n systemctl stop $SVC
sudo -n docker rm -f $DB >/dev/null 2>&1 || true
sudo -n docker volume rm $VOL >/dev/null 2>&1 || true
db_start
sudo -n docker exec $DB psql -q -U pantau -d pantau -c "CREATE TABLE staging_penanda (dibuat TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP)"
umask 077
as_staging $APP/.venv/bin/python -m deploy.staging_data > ~/pantau-staging-akun.txt
chmod 600 ~/pantau-staging-akun.txt
tail -1 ~/pantau-staging-akun.txt
sudo -n systemctl start $SVC
for _ in $(seq 30); do curl -fs -o /dev/null http://127.0.0.1:8020/api/health && break; sleep 1; done
echo "service: $(systemctl is-active $SVC); akun uji: ~/pantau-staging-akun.txt"
REMOTE
  ;;

stop)
  { echo "$COMMON"; echo 'sudo -n systemctl stop $SVC; sudo -n docker stop $DB >/dev/null; echo "staging mati"'; } | remote ;;

start)
  { echo "$COMMON"; echo 'db_start; sudo -n systemctl start $SVC; echo "staging: $(systemctl is-active $SVC)"'; } | remote ;;

hapus)
  { echo "$COMMON"; cat <<'REMOTE'; } | remote
sudo -n rm -f /etc/nginx/sites-enabled/$SVC /etc/nginx/sites-available/$SVC /etc/nginx/sites-available/$SVC.sebelumnya
sudo -n nginx -t -q && sudo -n systemctl reload nginx
sudo -n certbot delete --cert-name $DOMAIN --non-interactive --quiet || true
sudo -n systemctl disable --now -q $SVC || true
sudo -n rm -f /etc/systemd/system/$SVC.service && sudo -n systemctl daemon-reload
sudo -n docker rm -f $DB >/dev/null 2>&1 || true
sudo -n docker volume rm $VOL >/dev/null 2>&1 || true
sudo -n rm -rf $APP /var/lib/pantau-staging $ENVF /etc/pantau-staging.db.env ~/pantau-staging-akun.txt /var/log/nginx/pantau-staging.*
sudo -n userdel $SVC 2>/dev/null || true
echo "staging dibongkar"
REMOTE
  ;;

*)
  sed -n '2,13p' "$0"; exit 1 ;;
esac
