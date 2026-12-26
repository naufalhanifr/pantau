"""Data Daftar Karyawan per bulan tagih: import dari Excel dan query untuk web monitoring.

Import: python -m backend.services.karyawan Data/Karyawan.xlsx 2026
Sumber: satu sheet per bulan (nama sheet = bulan). Header satu baris (template): Kode BU .. Bulan Tagih, Tanggal Bayar,
Jumlah Bayar. File lama dengan header 2 baris (kolom bulan berisi sub-judul Tanggal Bayar | Jumlah Bayar) tetap terbaca. Data peserta masuk tabel karyawan, pembayaran ke karyawan_pembayaran.
"""
import sys
from datetime import date, datetime
from typing import Any

from openpyxl import load_workbook

from ..config import MONTHS
from ..db import log_change
from .excel import template_workbook
from .normalize import ExcelError, amount_error, like_pattern, normalize_kode, normalize_month, normalize_name, parse_amount, parse_number

COLUMNS = {
    "kode_bu": "kode bu",
    "nama_bu": "nama bu",
    "noka_peserta": "noka peserta",
    "nama_peserta": "nama peserta",
    "noka_keluarga": "noka peserta/keluarga",
    "nama_keluarga": "nama peserta/keluarga",
    "status": "pisapst",
    "bulan_menunggak": "bulan menunggak",
    "nominal_tagihan": "sisa tagihan aktif",
    "bulan_tagih": "bulan tagih",
}
# Bentuk satu baris hasil baca Excel / input admin: data karyawan + pembayaran bulan itu.
ROW_FIELDS = (
    "bulan", "periode", "kode_bu", "nama_bu", "noka_peserta", "nama_peserta", "noka_keluarga",
    "nama_keluarga", "status", "bulan_menunggak", "nominal_tagihan", "tanggal_bayar", "jumlah_bayar",
)
# Kolom yang ditinjau/diedit di web admin (urutan grid), tanpa "bulan" karena itu kunci per halaman.
ADMIN_LABELS = {
    "periode": "Bulan Tagih", "kode_bu": "Kode BU", "nama_bu": "Nama BU", "noka_peserta": "Noka Peserta",
    "nama_peserta": "Nama Peserta", "noka_keluarga": "Noka Peserta/Keluarga", "nama_keluarga": "Nama Peserta/Keluarga",
    "status": "Pisapst", "bulan_menunggak": "Bulan Menunggak", "nominal_tagihan": "Sisa Tagihan Aktif",
    "tanggal_bayar": "Tanggal Bayar (dd/mm/yyyy)", "jumlah_bayar": "Jumlah Bayar (0 + tanggal kosong = belum bayar)",
}
KARYAWAN_FIELDS = ROW_FIELDS[:11]
SEARCH_COLUMNS = ("nama_bu", "kode_bu", "nama_peserta", "nama_keluarga", "noka_peserta", "noka_keluarga")


def _noka(value: Any) -> str:
    """No. JKN 13 digit; angka dari Excel kehilangan nol di depan."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value or "").strip()
    return text.zfill(13) if text.isdigit() else text


# Tanggal Bayar: database & monitoring memakai ISO (2026-01-30); web admin & template memakai dd/mm/yyyy.
DATE_FORMAT = "%d/%m/%Y"


def _iso(value: Any) -> str | None:
    """Tanggal dari Excel (date atau teks dd/mm/yyyy / ISO) ke ISO; teks lain diteruskan apa adanya."""
    if isinstance(value, date):
        return value.isoformat()
    text = str(value or "").strip()
    for parse in (lambda t: datetime.strptime(t, DATE_FORMAT).date(), date.fromisoformat):
        try:
            return parse(text).isoformat()
        except ValueError:
            pass
    return text or None


def _display(value: str | None) -> str | None:
    """ISO ke dd/mm/yyyy untuk web admin; nilai yang bukan ISO ditampilkan apa adanya agar bisa diperbaiki."""
    try:
        return date.fromisoformat(value).strftime(DATE_FORMAT) if value else value
    except ValueError:
        return value


def _number_or_raw(value: Any) -> Any:
    """Angka dari file; teks yang bukan angka diteruskan apa adanya supaya ditolak _row_problems, bukan jadi 0."""
    number = parse_number(value)
    return value if number is None else number


def _row_problems(bulan: str, kode: str, noka: str, menunggak: Any, tagihan: Any, tanggal_iso: str | None, jumlah: Any) -> list[str]:
    """Aturan isi satu baris, untuk upload admin, workspace, dan import terminal. Tanggal bayar selalu di bulan tagihnya."""
    problems = [amount_error(value, label) for value, label in (
        (menunggak, "Bulan Menunggak"), (tagihan, "Sisa Tagihan Aktif"), (jumlah, "Jumlah Bayar"),
    )]
    if not (kode.isdigit() and len(kode) == 8):
        problems.append(f"Kode BU harus 8 digit angka ({kode[:40]}).")
    if not (noka.isdigit() and len(noka) == 13):
        problems.append(f"Noka Peserta/Keluarga harus 13 digit angka ({noka[:40]}).")
    if tanggal_iso:
        try:
            month = date.fromisoformat(tanggal_iso).month
        except ValueError:
            problems.append(f"Tanggal Bayar harus berformat dd/mm/yyyy ({tanggal_iso[:40]}).")
        else:
            if MONTHS[month - 1] != bulan:
                problems.append(f"Tanggal Bayar {tanggal_iso} di luar bulan tagih {bulan}.")
    return [problem for problem in problems if problem]


def validate_rows(rows: list[tuple]) -> list[str]:
    """Baris hasil read_workbook (ROW_FIELDS), untuk import terminal yang tidak lewat clean."""
    return [
        f"Baris {position} ({row[0]}, {row[6]}): {problem}"
        for position, row in enumerate(rows, start=1)
        for problem in _row_problems(row[0], row[2], row[6], row[9], row[10], row[11], row[12])
    ]


def _periode(value: Any) -> tuple[str, str] | None:
    if isinstance(value, (date, datetime)):
        name = MONTHS[value.month - 1]
        return name, f"{name} {value.year}"
    name = normalize_month(value)
    return (name, name) if name else None


def read_workbook(path: Any) -> list[tuple]:
    """path: lokasi file atau file-like (BytesIO dari upload admin). Sheet tanpa header karyawan dilewati."""
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        parsed, found = [], False
        for sheet in workbook.worksheets:
            rows = sheet.iter_rows(values_only=True)
            header = [str(cell or "").strip().lower() for cell in next(rows, ())]
            if "kode bu" not in header:   # bukan sheet data
                continue
            found = True
            pay_header = header if "tanggal bayar" in header else [str(cell or "").strip().lower() for cell in next(rows, ())]
            missing = [name for name in (*COLUMNS.values(), "tanggal bayar", "jumlah bayar") if name not in header and name not in pay_header]
            if missing:
                raise ExcelError(f"Sheet {sheet.title}: kolom tidak ditemukan: {', '.join(name.title() for name in missing)}")
            index = {field: header.index(name) for field, name in COLUMNS.items()}
            tanggal_col, jumlah_col = pay_header.index("tanggal bayar"), pay_header.index("jumlah bayar")
            sheet_month = normalize_month(sheet.title)
            for row in rows:
                row = (*row, *[None] * (len(header) - len(row)))
                if normalize_kode(row[index["kode_bu"]]) == "CONTOH":   # baris contoh template
                    continue
                noka_keluarga = _noka(row[index["noka_keluarga"]])
                periode = _periode(row[index["bulan_tagih"]]) or ((sheet_month, sheet_month) if sheet_month else None)
                if not noka_keluarga or not periode:
                    continue
                tanggal, jumlah = row[tanggal_col], row[jumlah_col]
                parsed.append((
                    *periode,
                    normalize_kode(row[index["kode_bu"]]), normalize_name(row[index["nama_bu"]]),
                    _noka(row[index["noka_peserta"]]), normalize_name(row[index["nama_peserta"]]),
                    noka_keluarga, normalize_name(row[index["nama_keluarga"]]),
                    normalize_name(row[index["status"]]),
                    _number_or_raw(row[index["bulan_menunggak"]]), _number_or_raw(row[index["nominal_tagihan"]]),
                    _iso(tanggal.date() if isinstance(tanggal, datetime) else tanggal),
                    _number_or_raw(jumlah) if jumlah is not None else None,
                ))
        if not found:
            raise ExcelError("Kolom tidak ditemukan: Kode BU. Pakai template Karyawan.")
        return parsed
    finally:
        workbook.close()


def _insert(conn: Any, tahun: int, rows: list[tuple]) -> None:
    """Baris (ROW_FIELDS) ditulis ulang utuh: data karyawan, lalu pembayaran bulan itu.
    Pembayaran ada jika ada Tanggal Bayar atau Jumlah Bayar > 0 (grid admin mengubah sel kosong jadi 0)."""
    # ON CONFLICT DO UPDATE mempertahankan kolom urutan, sehingga baris edit tidak pindah posisi.
    updates = ", ".join(f"{field} = excluded.{field}" for field in KARYAWAN_FIELDS if field not in ("bulan", "noka_keluarga"))
    with conn.cursor() as cur:
        cur.executemany(
            f"INSERT INTO karyawan (tahun, {', '.join(KARYAWAN_FIELDS)}) VALUES ({', '.join(['%s'] * (len(KARYAWAN_FIELDS) + 1))}) "
            f"ON CONFLICT (tahun, bulan, noka_keluarga) DO UPDATE SET {updates}",
            [(tahun, *row[:11]) for row in rows],
        )
        cur.executemany("DELETE FROM karyawan_pembayaran WHERE tahun = %s AND bulan = %s AND noka_keluarga = %s", [(tahun, row[0], row[6]) for row in rows])
        cur.executemany(
            "INSERT INTO karyawan_pembayaran (tahun, bulan, noka_keluarga, tanggal_bayar, jumlah_bayar) VALUES (%s, %s, %s, %s, %s)",
            [(tahun, row[0], row[6], row[11], row[12] or 0) for row in rows if row[11] or row[12]],
        )


def _delete_month(conn: Any, tahun: int, bulan: str) -> int:
    conn.execute("DELETE FROM karyawan_pembayaran WHERE tahun = %s AND bulan = %s", (tahun, bulan))
    return conn.execute("DELETE FROM karyawan WHERE tahun = %s AND bulan = %s", (tahun, bulan)).rowcount


def import_rows(conn: Any, tahun: int, rows: list[tuple], source: str) -> dict[str, Any]:
    """Ganti seluruh data bulan yang ada di file; bulan lain tidak disentuh."""
    months = sorted({row[0] for row in rows}, key=MONTHS.index)
    deleted = sum(_delete_month(conn, tahun, bulan) for bulan in months)
    _insert(conn, tahun, rows)
    log_change(conn, "upload", source, "karyawan", tahun, ", ".join(months), len(rows), deleted)
    return {"months": months, "written": len(rows), "deleted": deleted}


# Web admin: upload per bulan, workspace, template.

def admin_sheets(rows: list[tuple], bulan: str = "") -> list[dict[str, Any]]:
    """Hasil read_workbook dalam bentuk parse_workbook (satu sheet per bulan tagih) untuk ditinjau di admin."""
    by_month: dict[str, list[list]] = {}
    for row in rows:
        if not bulan or row[0] == bulan:
            by_month.setdefault(row[0], []).append([*row[1:11], _display(row[11]), row[12]])
    return [{
        "name": month,
        "headers": list(ADMIN_LABELS.values()),
        "rows": by_month[month],
        "mapping": {field: index for index, field in enumerate(ADMIN_LABELS)},
        "jenis": "karyawan",
        "bulan": month,
    } for month in MONTHS if month in by_month]


def clean(bulan: str, items: list[dict[str, Any]]) -> tuple[list[tuple], list[str]]:
    cleaned, errors, seen = [], [], set()
    for position, item in enumerate(items, start=1):
        noka = _noka(item.get("noka_keluarga"))
        if not noka:
            errors.append(f"Baris {position}: Noka Peserta/Keluarga kosong.")
            continue
        if noka in seen:
            errors.append(f"Baris {position}: Noka Peserta/Keluarga {noka} duplikat.")
            continue
        seen.add(noka)
        tanggal = str(item.get("tanggal_bayar") or "").strip() or None
        if tanggal:
            try:
                tanggal = datetime.strptime(tanggal, DATE_FORMAT).date().isoformat()
            except ValueError:
                errors.append(f"Baris {position} (noka {noka}): Tanggal Bayar harus berformat dd/mm/yyyy, misalnya 30/01/2026.")
                continue
        kode = normalize_kode(item.get("kode_bu"))
        problems = _row_problems(bulan, kode, noka, item.get("bulan_menunggak"), item.get("nominal_tagihan"), tanggal, item.get("jumlah_bayar"))
        if problems:
            errors += [f"Baris {position} (noka {noka}): {problem}" for problem in problems]
            continue
        periode = normalize_name(item.get("periode"))
        cleaned.append((
            bulan, periode if normalize_month(periode) == bulan else bulan,
            kode, normalize_name(item.get("nama_bu")),
            _noka(item.get("noka_peserta")), normalize_name(item.get("nama_peserta")),
            noka, normalize_name(item.get("nama_keluarga")), normalize_name(item.get("status")),
            parse_amount(item.get("bulan_menunggak")), parse_amount(item.get("nominal_tagihan")),
            tanggal, parse_amount(item.get("jumlah_bayar")),
        ))
    return cleaned, errors


def import_month(conn: Any, tahun: int, bulan: str, cleaned: list[tuple], replace: bool, source: str) -> dict[str, int]:
    """Baris dari clean(): ganti (atau perbarui) data satu bulan tagih."""
    deleted = _delete_month(conn, tahun, bulan) if replace else 0
    _insert(conn, tahun, cleaned)
    log_change(conn, "upload", source, "karyawan", tahun, bulan, len(cleaned), deleted)
    return {"written": len(cleaned), "deleted": deleted}


def month_rows(conn: Any, tahun: int, bulan: str) -> list[dict[str, Any]]:
    """Baris workspace admin: data karyawan + pembayaran bulan itu saja."""
    sql = (
        f"SELECT {', '.join('k.' + field for field in KARYAWAN_FIELDS[1:])}, p.tanggal_bayar, p.jumlah_bayar "
        "FROM karyawan k LEFT JOIN karyawan_pembayaran p ON p.tahun = k.tahun AND p.bulan = k.bulan AND p.noka_keluarga = k.noka_keluarga "
        "WHERE k.tahun = %s AND k.bulan = %s ORDER BY k.urutan"
    )
    return [{**row, "tanggal_bayar": _display(row["tanggal_bayar"])} for row in conn.execute(sql, (tahun, bulan))]


def save_workspace(conn: Any, tahun: int, bulan: str, cleaned: list[tuple], deletes: list[str]) -> dict[str, int]:
    nokas = [_noka(k) for k in deletes if k]
    conn.execute("DELETE FROM karyawan_pembayaran WHERE tahun = %s AND bulan = %s AND noka_keluarga = ANY(%s)", (tahun, bulan, nokas))
    deleted = conn.execute("DELETE FROM karyawan WHERE tahun = %s AND bulan = %s AND noka_keluarga = ANY(%s)", (tahun, bulan, nokas)).rowcount
    _insert(conn, tahun, cleaned)
    log_change(conn, "workspace", "Workspace admin", "karyawan", tahun, bulan, len(cleaned), deleted)
    return {"written": len(cleaned), "deleted": deleted}


def workspace_plan(conn: Any, tahun: int, bulan: str, cleaned: list[tuple], deletes: list[str]) -> dict[str, int]:
    """Jumlah baris workspace karyawan yang baru (hak Tambah), isinya berubah (Ubah) dan dihapus (Hapus)."""
    nokas = [row[6] for row in cleaned]
    found = {r["noka_keluarga"]: r for r in conn.execute(
        f"SELECT {', '.join('k.' + field for field in KARYAWAN_FIELDS)}, p.tanggal_bayar, p.jumlah_bayar FROM karyawan k "
        "LEFT JOIN karyawan_pembayaran p ON p.tahun = k.tahun AND p.bulan = k.bulan AND p.noka_keluarga = k.noka_keluarga "
        "WHERE k.tahun = %s AND k.bulan = %s AND k.noka_keluarga = ANY(%s)", (tahun, bulan, nokas))}
    baru = diubah = 0
    for row in cleaned:
        old = found.get(row[6])
        if old is None:
            baru += 1
        elif (tuple(old[field] for field in KARYAWAN_FIELDS), _iso(old["tanggal_bayar"]), old["jumlah_bayar"] or 0) != (row[:11], row[11], row[12] or 0):
            diubah += 1
    wanted = [k for k in dict.fromkeys(_noka(k) for k in deletes) if k and k not in set(nokas)]
    hapus = conn.execute("SELECT COUNT(*) AS n FROM karyawan WHERE tahun = %s AND bulan = %s AND noka_keluarga = ANY(%s)", (tahun, bulan, wanted)).fetchone()["n"]
    return {"baru": baru, "diubah": diubah, "hapus": hapus}


TEMPLATE_HEADERS = ["Kode BU", "Nama BU", "Noka Peserta", "Nama Peserta", "Noka Peserta/Keluarga", "Nama Peserta/Keluarga",
                    "Pisapst", "Bulan Menunggak", "Sisa Tagihan Aktif", "Bulan Tagih", "Tanggal Bayar", "Jumlah Bayar"]


def build_template(bulan: str, tahun: int) -> bytes:
    """Template satu bulan tagih, format read_workbook dengan header satu baris."""
    example = ["CONTOH", "PT CONTOH", "0000000000001", "PESERTA CONTOH", "0000000000001", "PESERTA CONTOH", "Peserta",
               1, 100000, f"{bulan} {tahun}", f"15/{MONTHS.index(bulan) + 1:02d}/{tahun}", 100000]
    return template_workbook(bulan, TEMPLATE_HEADERS, example, text_columns=(0, 2, 4, 10))


# Akun BU hanya melihat baris BU-nya: kode_bu None = semua BU.
SCOPE_SQL = "(%(kode_bu)s::text IS NULL OR k.kode_bu = %(kode_bu)s)"


def available_months(conn: Any, tahun: int, kode_bu: str | None = None) -> list[dict[str, Any]]:
    found = {row["bulan"]: row for row in conn.execute(
        f"SELECT bulan, MIN(periode) AS periode, COUNT(*) AS total FROM karyawan k WHERE tahun = %(tahun)s AND {SCOPE_SQL} GROUP BY bulan",
        {"tahun": tahun, "kode_bu": kode_bu},
    )}
    return [found[bulan] for bulan in MONTHS if bulan in found]


def business_names(conn: Any, tahun: int, bulan: str, kode_bu: str | None = None) -> list[str]:
    sql = (f"SELECT DISTINCT nama_bu, LOWER(nama_bu) FROM karyawan k WHERE tahun = %(tahun)s AND bulan = %(bulan)s AND nama_bu != '' "
           f"AND {SCOPE_SQL} ORDER BY LOWER(nama_bu)")
    return [row["nama_bu"] for row in conn.execute(sql, {"tahun": tahun, "bulan": bulan, "kode_bu": kode_bu})]


# Status bayar dari pembayaran pada bulan tagih itu (b): lunas jika bayar >= sisa tagihan, nyicil jika kurang.
# Sisa Tagihan Aktif di Excel adalah sisa sebelum pembayaran bulan itu. Nilainya urutan sort: lunas, nyicil, belum.
STATUS_BAYAR = ("lunas", "nyicil", "belum")
STATUS_BAYAR_SQL = "CASE WHEN b.noka_keluarga IS NULL THEN 2 WHEN b.jumlah_bayar >= k.nominal_tagihan THEN 0 ELSE 1 END"
# Kolom yang bisa diurutkan di Daftar Karyawan: kunci API -> (kolom SQL, teks?). l = pembayaran terakhir.
SORT_COLUMNS = {
    "nama_bu": ("k.nama_bu", True), "nama_peserta": ("k.nama_peserta", True),
    "nama_keluarga": ("k.nama_keluarga", True), "status": ("k.status", True),
    "bulan_menunggak": ("k.bulan_menunggak", False), "nominal_tagihan": ("k.nominal_tagihan", False),
    "jumlah_bayar": ("l.jumlah_bayar", False), "tanggal_bayar": ("l.tanggal_bayar", False),
    "status_bayar": (STATUS_BAYAR_SQL, False),   # ekspresi, bukan alias SELECT: PostgreSQL menolak alias di dalam ekspresi ORDER BY
}
# Filter status bayar sebagai predikat biasa (bukan CASE = n): perkiraan baris planner tetap benar. CASE membuat planner
# menebak ~90 baris dan memilih nested loop (4 detik untuk 17 ribu baris).
STATUS_BAYAR_WHERE = ("b.noka_keluarga IS NOT NULL AND b.jumlah_bayar >= k.nominal_tagihan",
                      "b.noka_keluarga IS NOT NULL AND b.jumlah_bayar < k.nominal_tagihan", "b.noka_keluarga IS NULL")
JOIN_BAYAR_BULAN = "LEFT JOIN karyawan_pembayaran b ON b.tahun = k.tahun AND b.bulan = k.bulan AND b.noka_keluarga = k.noka_keluarga"


def pay_summary(conn: Any, tahun: int, bulan: str, kode_bu: str | None = None) -> dict[str, int]:
    """Jumlah baris per status bayar pada bulan tagih, tanpa filter lain (kartu ringkasan Daftar Karyawan)."""
    counts = {row["status"]: row["n"] for row in conn.execute(
        f"SELECT {STATUS_BAYAR_SQL} AS status, COUNT(*) AS n FROM karyawan k {JOIN_BAYAR_BULAN} "
        f"WHERE k.tahun = %(tahun)s AND k.bulan = %(bulan)s AND {SCOPE_SQL} GROUP BY 1",
        {"tahun": tahun, "bulan": bulan, "kode_bu": kode_bu},
    )}
    return {name: counts.get(index, 0) for index, name in enumerate(STATUS_BAYAR)}


def employee_page(
    conn: Any, tahun: int, bulan: str, q: str, status: str, bu: str, page: int, size: int,
    bayar: str = "", sort: str = "", desc: bool = False, kode_bu: str | None = None,
) -> dict[str, Any]:
    """bayar: salah satu STATUS_BAYAR. sort: kunci SORT_COLUMNS. kode_bu: lingkup akun BU."""
    where, params = ["k.tahun = %s", "k.bulan = %s"], [tahun, bulan]
    if kode_bu:
        where.append("k.kode_bu = %s")
        params.append(kode_bu)
    if q:
        where.append("(" + " OR ".join(f"k.{column} ILIKE %s ESCAPE '\\'" for column in SEARCH_COLUMNS) + ")")
        params += [like_pattern(q)] * len(SEARCH_COLUMNS)
    if status:
        where.append("LOWER(k.status) = LOWER(%s)")
        params.append(status)
    if bu:
        where.append("LOWER(k.nama_bu) = LOWER(%s)")
        params.append(bu)
    if bayar:
        where.append(STATUS_BAYAR_WHERE[STATUS_BAYAR.index(bayar)])
    clause = " AND ".join(where)
    total = conn.execute(f"SELECT COUNT(*) AS n FROM karyawan k {JOIN_BAYAR_BULAN} WHERE {clause}", params).fetchone()["n"]
    page = min(max(1, page), max(1, -(-total // size)))
    order = "k.urutan"
    if sort:
        column, text = SORT_COLUMNS[sort]
        # Baris tanpa pembayaran selalu di bawah, baik urut naik maupun turun.
        order = f"{column} IS NULL, {f'LOWER({column})' if text else column} {'DESC' if desc else 'ASC'}, k.urutan"
    # Pembayaran terakhir: bulan tagih terbaru (s.d. bulan terpilih), lalu tanggal; pembayaran tanpa tanggal ikut dihitung.
    rows = conn.execute(
        "WITH l AS (SELECT DISTINCT ON (noka_keluarga) noka_keluarga, tanggal_bayar, jumlah_bayar FROM karyawan_pembayaran "
        "WHERE tahun = %s AND bulan = ANY(%s) ORDER BY noka_keluarga, array_position(%s::text[], bulan) DESC, tanggal_bayar DESC) "
        f"SELECT {', '.join('k.' + field for field in KARYAWAN_FIELDS)}, l.tanggal_bayar, l.jumlah_bayar, "
        f"{STATUS_BAYAR_SQL} AS status_bayar_urutan "
        f"FROM karyawan k LEFT JOIN l ON l.noka_keluarga = k.noka_keluarga {JOIN_BAYAR_BULAN} "
        f"WHERE {clause} ORDER BY {order} LIMIT %s OFFSET %s",
        [tahun, MONTHS[:MONTHS.index(bulan) + 1], MONTHS, *params, size, (page - 1) * size],
    )
    return {"total": total, "page": page, "rows": [
        {**row, "status_bayar": STATUS_BAYAR[row.pop("status_bayar_urutan")]} for row in rows
    ]}


def payment_history(conn: Any, tahun: int, noka_keluarga: str, bulan: str, kode_bu: str | None = None) -> list[dict[str, Any]]:
    """Riwayat satu peserta/keluarga dari Januari s.d. bulan tagih terpilih: tagihan dan pembayaran tiap bulan."""
    return conn.execute(
        "SELECT k.bulan, k.bulan_menunggak, k.nominal_tagihan, b.tanggal_bayar, b.jumlah_bayar "
        f"FROM karyawan k {JOIN_BAYAR_BULAN} "
        f"WHERE k.tahun = %(tahun)s AND k.noka_keluarga = %(noka)s AND k.bulan = ANY(%(bulan)s) AND {SCOPE_SQL} "
        "ORDER BY array_position(%(months)s::text[], k.bulan)",
        {"tahun": tahun, "noka": noka_keluarga, "bulan": MONTHS[:MONTHS.index(bulan) + 1], "months": MONTHS, "kode_bu": kode_bu},
    ).fetchall()


if __name__ == "__main__":
    from ..db import connect, init_db
    from .backup import backup_db

    if len(sys.argv) != 3 or not sys.argv[2].isdigit():
        sys.exit("Pakai: python -m backend.services.karyawan Data/Karyawan.xlsx 2026")
    init_db()
    try:
        parsed = read_workbook(sys.argv[1])
    except ExcelError as error:
        sys.exit(str(error))
    problems = validate_rows(parsed)
    if problems:
        sys.exit("Data lama tidak diubah. Perbaiki dulu:\n" + "\n".join(problems[:50]))
    backup_db("sebelum-ganti")
    with connect() as conn:
        result = import_rows(conn, int(sys.argv[2]), parsed, sys.argv[1])
    print(f"{result['written']} baris karyawan disimpan ({', '.join(result['months'])}); {result['deleted']} baris lama diganti.")
