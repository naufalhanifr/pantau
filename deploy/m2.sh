#!/usr/bin/env bash
# M2: produksi pindah dari user evorastudio (sudo NOPASSWD) ke user `pantau` dengan unit terkunci (pola staging).
# Sekali jalan; berkas ini disimpan sebagai catatan langkah dan untuk rollback.
#   deploy/m2.sh prep      tanpa downtime: user, role Postgres, folder backup, lalu rehearsal (DB salinan, unit uji port 8001, dibongkar lagi)
#   deploy/m2.sh cutover   downtime ±1 menit: backup, stop, ganti pemilik DB + kode, pasang unit, start, cek
#   deploy/m2.sh rollback  kembali ke evorastudio (dump pra-M2 ada di backups/pantau-sebelum-m2-*)
set -euo pipefail
cd "$(dirname "$0")/.."

HOST=evorastudio@103.196.152.16
# ~ diurai ssh sendiri: HOME di Windows bisa berisi spasi.
RSH="ssh -i ~/.ssh/NAUFAL-WINDOWS -o IdentitiesOnly=yes"
remote() { $RSH "$HOST" bash -s -- "$@"; }
# Unit dikirim tanpa \r (berkas repo CRLF), seperti deploy.sh.
send_unit() { tr -d '\r' < pantau.service | $RSH "$HOST" 'mkdir -p -m 700 ~/pantau-nginx && cat > ~/pantau-nginx/pantau.service.m2'; }

case "${1:-}" in
prep)
  send_unit
  remote <<'REMOTE'
set -euo pipefail
id pantau >/dev/null 2>&1 || sudo -n useradd --system --home-dir /var/lib/pantau --no-create-home --shell /usr/sbin/nologin --user-group pantau
sudo -n install -d -o pantau -g pantau -m 700 /var/lib/pantau /var/lib/pantau/backups
sudo -n -u postgres psql -Atc "SELECT 1 FROM pg_roles WHERE rolname='pantau'" | grep -q 1 \
  || sudo -n -u postgres createuser --no-superuser --no-createdb --no-createrole pantau
echo "user: $(id pantau)"

# --- Rehearsal: salinan DB milik role pantau + unit yang sama (port 8001, state folder sendiri), tanpa menyentuh produksi.
U=pantau-m2test
cleanup() {
  sudo -n systemctl stop $U $U-job 2>/dev/null || true
  sudo -n rm -f /etc/systemd/system/$U.service /etc/systemd/system/$U-job.service /etc/pantau-m2test.env /usr/local/lib/pantau/m2test.sh /tmp/m2.dump
  sudo -n rm -rf /var/lib/$U
  sudo -n systemctl daemon-reload
  sudo -n -u postgres dropdb --if-exists pantau_m2test
}
trap cleanup EXIT
cleanup
pg_dump --format=custom --no-owner --no-acl --dbname=pantau --file=/tmp/m2.dump
sudo -n -u postgres createdb -O pantau pantau_m2test
sudo -n -u postgres pg_restore --no-owner --role=pantau -d pantau_m2test < /tmp/m2.dump
printf 'PANTAU_DATABASE_URL=dbname=pantau_m2test\nPANTAU_BACKUP_DIR=/var/lib/%s/backups\n' $U | sudo -n tee /etc/pantau-m2test.env >/dev/null
sudo -n chmod 600 /etc/pantau-m2test.env
# Unit uji = unit M2 dengan port, folder state dan DB lain (EnvironmentFile kedua menimpa yang pertama).
mk() { sed -e "s#--port 8000#--port 8001#" -e "s#^StateDirectory=pantau#StateDirectory=$U#" \
  -e "s#^EnvironmentFile=/etc/pantau.env#EnvironmentFile=/etc/pantau.env\nEnvironmentFile=/etc/pantau-m2test.env#" ~/pantau-nginx/pantau.service.m2; }
mk | sudo -n tee /etc/systemd/system/$U.service >/dev/null
# Job sekali jalan di sandbox yang sama: membuktikan batas (tulis kode ditolak, folder lain tak terlihat) dan yang harus jalan (DB, backup, soffice).
sudo -n tee /usr/local/lib/pantau/m2test.sh >/dev/null <<'JOB'
#!/bin/sh
echo "user=$(id -un) uid=$(id -u) $(grep NoNewPrivs /proc/self/status)"
touch /var/www/pantau/x 2>&1 | head -1
ls /var/www /srv 2>&1 | head -3
ls /home 2>&1 | head -2
cat /etc/pantau.env 2>&1 | head -1
echo "tagihan=$(psql "$PANTAU_DATABASE_URL" -Atc 'select count(*) from tagihan')"
psql "$PANTAU_DATABASE_URL" -Atc 'create table m2_probe(x int); drop table m2_probe' && echo "DDL di DB salinan: ok (pemilik)"
.venv/bin/python -m backend.services.backup harian
ls -l "$PANTAU_BACKUP_DIR" | tail -1
printf 'uji' > /tmp/m2.txt
soffice -env:UserInstallation=file:///tmp/profil --headless --convert-to pdf --outdir /tmp /tmp/m2.txt 2>&1 | tail -1
ls /tmp/m2.pdf
JOB
sudo -n chmod 755 /usr/local/lib/pantau/m2test.sh
mk | sed -e 's#^ExecStart=.*#ExecStart=/usr/local/lib/pantau/m2test.sh#' -e 's#^Type=simple#Type=oneshot#' -e '/^Restart/d' \
  | sudo -n tee /etc/systemd/system/$U-job.service >/dev/null
sudo -n systemctl daemon-reload
echo "--- job di sandbox"
sudo -n systemctl start $U-job || { sudo -n journalctl -u $U-job --no-pager -n 30; exit 1; }
sudo -n journalctl -u $U-job --no-pager -o cat | tail -n 20
echo "--- app penuh di port 8001 (migrasi init_db jalan di DB salinan)"
sudo -n systemctl start $U
for _ in $(seq 30); do curl -fs -o /dev/null http://127.0.0.1:8001/api/health && break; sleep 1; done
pid=$(systemctl show -p MainPID --value $U)
echo "aktif=$(systemctl is-active $U) proses=$(ps -o user= -p $pid) health=$(curl -s -o /dev/null -w %{http_code} http://127.0.0.1:8001/api/health) /=$(curl -s -o /dev/null -w %{http_code} http://127.0.0.1:8001/) /admin=$(curl -s -o /dev/null -w %{http_code} http://127.0.0.1:8001/admin) me=$(curl -s -o /dev/null -w %{http_code} http://127.0.0.1:8001/api/auth/me)"
sudo -n journalctl -u $U --no-pager -p warning -o cat | tail -5
systemd-analyze security $U --no-pager 2>/dev/null | tail -1
echo "REHEARSAL SELESAI (dibongkar)"
REMOTE
  ;;

cutover)
  send_unit
  remote <<'REMOTE'
set -euo pipefail
APP=/var/www/pantau; TS=$(date +%Y%m%d-%H%M%S)
id pantau >/dev/null && sudo -n test -d /var/lib/pantau/backups || { echo "jalankan prep dulu" >&2; exit 1; }
# 1. backup + salinan unit dan cron lama (untuk rollback)
BK=$APP/backups/pantau-sebelum-m2-$TS.dump
pg_dump --format=custom --no-owner --no-acl --dbname=pantau --file=$BK; chmod 600 $BK; pg_restore --list $BK >/dev/null; echo "Backup: $BK"
sudo -n cp -p /etc/systemd/system/pantau.service ~/pantau-nginx/pantau.service.pra-m2
sudo -n cp -p /etc/cron.d/pantau-backup ~/pantau-nginx/pantau-backup.pra-m2
# 2. stop (nginx menampilkan halaman galat)
sudo -n systemctl stop pantau
echo "pantau berhenti $(date +%T)"
# 3. DB: pantau jadi pemilik semua objek (REASSIGN juga memindahkan pemilik database)
sudo -n -u postgres psql -v ON_ERROR_STOP=1 -d pantau -c "REASSIGN OWNED BY evorastudio TO pantau" -c "ALTER DATABASE pantau OWNER TO pantau"
# 4. kode milik root; backup pindah ke /var/lib/pantau
sudo -n rmdir /var/lib/pantau/backups
sudo -n mv $APP/backups /var/lib/pantau/backups
sudo -n chown -R pantau:pantau /var/lib/pantau
sudo -n chown -R root:root $APP
sudo -n chmod -R go-w $APP
grep -q '^PANTAU_BACKUP_DIR=' /etc/pantau.env || echo 'PANTAU_BACKUP_DIR=/var/lib/pantau/backups' | sudo -n tee -a /etc/pantau.env >/dev/null
# 5. unit baru + cron backup harian sebagai pantau
sudo -n install -m 644 -o root -g root ~/pantau-nginx/pantau.service.m2 /etc/systemd/system/pantau.service
sudo -n systemctl daemon-reload
echo "15 1 * * * root systemd-run --uid=pantau --gid=pantau -p EnvironmentFile=/etc/pantau.env -p WorkingDirectory=$APP --wait --quiet $APP/.venv/bin/python -m backend.services.backup harian" \
  | sudo -n tee /etc/cron.d/pantau-backup >/dev/null
sudo -n systemctl start pantau
for _ in $(seq 60); do curl -fs -o /dev/null http://127.0.0.1:8000/api/health && break; sleep 1; done
echo "pantau hidup $(date +%T): $(systemctl is-active pantau), proses=$(ps -o user= -p $(systemctl show -p MainPID --value pantau)), health=$(curl -s -o /dev/null -w %{http_code} http://127.0.0.1:8000/api/health)"
REMOTE
  ;;

rollback)
  remote <<'REMOTE'
set -euo pipefail
APP=/var/www/pantau
sudo -n systemctl stop pantau || true
sudo -n -u postgres psql -v ON_ERROR_STOP=1 -d pantau -c "REASSIGN OWNED BY pantau TO evorastudio" -c "ALTER DATABASE pantau OWNER TO evorastudio"
sudo -n mv /var/lib/pantau/backups $APP/backups
sudo -n chown -R evorastudio:evorastudio $APP
sudo -n install -d -o pantau -g pantau -m 700 /var/lib/pantau/backups
sudo -n sed -i '/^PANTAU_BACKUP_DIR=/d' /etc/pantau.env
sudo -n install -m 644 -o root -g root ~/pantau-nginx/pantau.service.pra-m2 /etc/systemd/system/pantau.service
sudo -n install -m 644 -o root -g root ~/pantau-nginx/pantau-backup.pra-m2 /etc/cron.d/pantau-backup
sudo -n systemctl daemon-reload
sudo -n systemctl start pantau
for _ in $(seq 60); do curl -fs -o /dev/null http://127.0.0.1:8000/api/health && break; sleep 1; done
echo "rollback: $(systemctl is-active pantau), proses=$(ps -o user= -p $(systemctl show -p MainPID --value pantau)), health=$(curl -s -o /dev/null -w %{http_code} http://127.0.0.1:8000/api/health)"
REMOTE
  ;;

*) sed -n 2,6p "$0" >&2; exit 2 ;;
esac
