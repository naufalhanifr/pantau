"""Database uji: import modul ini sebelum backend. Isi database PANTAU_TEST_DATABASE_URL dihapus total tiap test.

Contoh lokal: docker run -d --name pantau-test-pg -e POSTGRES_PASSWORD=uji -p 55432:5432 postgres:16-alpine
              docker exec pantau-test-pg createdb -U postgres pantau_test
              export PANTAU_TEST_DATABASE_URL="host=127.0.0.1 port=55432 dbname=pantau_test user=postgres password=uji"
"""
import os

import psycopg

URL = os.environ.get("PANTAU_TEST_DATABASE_URL", "")
# Variabel terpisah dari PANTAU_DATABASE_URL: test tidak pernah bisa mengosongkan database sungguhan karena salah env.
assert URL, "Set PANTAU_TEST_DATABASE_URL ke database PostgreSQL khusus test (isinya akan dihapus)."
os.environ["PANTAU_DATABASE_URL"] = URL
os.environ.setdefault("PANTAU_BACKUP_MIN_GAP_SECONDS", "0")   # tes menghitung backup per simpan; yang menguji jeda mengaturnya sendiri


def reset() -> None:
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")


reset()
