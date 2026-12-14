"""BU L2 (menunggak tahun berjalan, per bulan tagih) dan BU L3 (menunggak tahun sebelumnya, satu daftar per tahun).

Sumber: file "L2 Baru" / "L3 Baru" atau template aplikasi. Header dicari di 10 baris pertama, kolom dikenali dari nama
(tanpa beda huruf/spasi); kolom lain (rincian bulan, _Rekap, pengawasan, petugas) diabaikan.
"""
import re
from datetime import date, datetime, timedelta
from typing import Any

from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from ..config import MONTHS
from ..db import log_change
from .excel import template_workbook
from .records import monitoring_rows
from .normalize import ExcelError, amount_error, like_pattern, normalize_kode, normalize_month, normalize_name, parse_amount

L2_COLUMNS = {
    "kode_bu": "Kode Entitas", "nama_bu": "Nama BU", "periode": "Periode Awal Menunggak", "jml_bulan_menunggak": "Jml Bulan Menunggak",
    "total_piutang": "Total Piutang", "jumlah_bayar": "Jumlah Bayar", "sisa_piutang": "Sisa Piutang", "tanggal_bayar": "Tanggal Bayar",
    "status": "Status",
}
L3_COLUMNS = {
    "kode_bu": "Kode Entitas", "nama_bu": "Badan Usaha", "jml_bulan_menunggak": "Jumlah Bulan Menunggak",
    "nilai_piutang": "Nilai Piutang TMT 31 Desember", "piutang_terbayar": "Nominal Piutang Terbayarkan",
    "tanggal_terakhir_bayar": "Tanggal Terakhir Bayar", "sisa_piutang": "Sisa Piutang",
}
# Status Kepatuhan dan Kondisi Badan Usaha: dua kolom centang per grup di baris header kedua, "Dalam Pemantauan (√)" dst.
# Centang = sel yang isinya HANYA tanda centang (√ ✓ ✔ ☑) atau huruf v/V, spasi di sekitarnya diabaikan; isi lain apa pun
# ("0", "-", "x", teks, angka) dianggap kosong tanpa peringatan. (judul kolom, nilai disimpan)
TICK_MARKS = {"√", "✓", "✔", "☑", "v"}
L3_STATUS_TICKS = (("Dalam Pemantauan", "Dalam Pemantauan"), ("Selesai", "Lunas"))
L3_KONDISI_TICKS = (("Ditemukan", "Ditemukan"), ("Tidak Ditemukan", "Tidak Ditemukan"))
# Judul kolom ini berakhiran tahun ("... 31 Desember 2025"), jadi dicocokkan dari awalannya.
PREFIX_COLUMNS = {"nilai_piutang"}
L2_AMOUNTS = ("jml_bulan_menunggak", "total_piutang", "jumlah_bayar", "sisa_piutang")
L3_AMOUNTS = ("jml_bulan_menunggak", "nilai_piutang", "piutang_terbayar", "sisa_piutang")
STATUS_L2 = ("Lunas", "Belum Bayar")
STATUS_L3 = ("Dalam Pemantauan", "Lunas")   # "Selesai" hanya di Excel; di sistem Lunas
KONDISI_L3 = ("Ditemukan", "Tidak Ditemukan")


def _key(value: Any) -> str:
    return " ".join(str(value or "").split()).lower()


def _header(rows: list[tuple], columns: dict[str, str]) -> tuple[int, dict[str, int]] | None:
    """(indeks baris header, kolom -> indeks) dari 10 baris pertama; None bila Kode Entitas tidak ada."""
    for position, row in enumerate(rows[:10]):
        cells = [_key(cell) for cell in row]
        if "kode entitas" not in cells:
            continue
        mapping = {}
        for field, label in columns.items():
            wanted = label.lower()
            found = [i for i, cell in enumerate(cells) if cell == wanted or (field in PREFIX_COLUMNS and cell.startswith(wanted))]
            if found:
                mapping[field] = found[0]
        missing = [label for field, label in columns.items() if field not in mapping]
        if missing:
            raise ExcelError(f"Kolom tidak ditemukan: {', '.join(missing)}")
        return position, mapping
    return None


def _date(value: Any) -> date | None:
    """Tanggal bayar: tanggal Excel, nomor seri Excel, dd/mm/yyyy, ISO, atau "17 Januari 2026"; kosong/"-" = None.
    ValueError bila tidak terbaca."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if 1 <= value < 2958466:   # nomor seri Excel (sampai 31-12-9999)
            return date(1899, 12, 30) + timedelta(days=int(value))
        raise ValueError(str(value))
    text = str(value or "").strip()
    if text in ("", "-"):
        return None
    named = re.fullmatch(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", text)
    if named and named.group(2).lower() in [m.lower() for m in MONTHS]:
        return date(int(named.group(3)), [m.lower() for m in MONTHS].index(named.group(2).lower()) + 1, int(named.group(1)))
    for parse in (lambda t: datetime.strptime(t, "%d/%m/%Y").date(), date.fromisoformat):
        try:
            return parse(text)
        except ValueError:
            pass
    raise ValueError(text)


def _ticked(value: Any) -> bool:
    """Sel centang L3: hanya tanda centang atau v/V (U+FE0F dari emoji ✔️ ☑️ diabaikan)."""
    return str(value or "").replace("\ufe0f", "").strip().lower() in TICK_MARKS


def _dash(value: Any) -> Any:
    """"Rp-", "Rp -" dan "-" di kolom nominal berarti 0 (format akuntansi)."""
    return 0 if isinstance(value, str) and value.replace("Rp", "").replace(" ", "").strip() == "-" else value


def _ticks(rows: list[tuple], start: int, groups: tuple[tuple[tuple[str, str], ...], ...]) -> tuple[int, dict[str, int]]:
    """Kolom centang di baris header (start) atau baris di bawahnya: (indeks baris terakhir yang dipakai, "tick<g>_<i>" -> kolom)."""
    found, last = {}, start
    for offset in (0, 1):
        for index, cell in enumerate(rows[start + offset] if start + offset < len(rows) else ()):
            label = re.sub(r"\s*\(.*?\)", "", _key(cell)).strip()
            for g, group in enumerate(groups):
                for i, (title, _) in enumerate(group):
                    if label == title.lower() and f"tick{g}_{i}" not in found:
                        found[f"tick{g}_{i}"] = index
                        last = max(last, start + offset)
    missing = [f"{title} (√)" if g == 0 else title for g, group in enumerate(groups) for i, (title, _) in enumerate(group) if f"tick{g}_{i}" not in found]
    if missing:
        raise ExcelError(f"Kolom tidak ditemukan: {', '.join(missing)}. Pakai template BU L3 terbaru.")
    return last, found


def _periode(value: Any, tahun: int) -> tuple[int, str] | None:
    """Periode Awal Menunggak -> (tahun, bulan). Biasanya nama bulan saja (tahun upload); tanggal atau teks bertahun memakai tahunnya."""
    if isinstance(value, (date, datetime)):
        return value.year, MONTHS[value.month - 1]
    text = str(value or "").strip()
    year = re.search(r"(?<!\d)(\d{4})(?!\d)", text)
    bulan = normalize_month(text)
    if not bulan:
        number = re.fullmatch(r"(\d{1,2})[-/](\d{4})|(\d{4})[-/]?(\d{1,2})", text)
        month = number and int(number.group(1) or number.group(4))
        bulan = MONTHS[month - 1] if month and 1 <= month <= 12 else None
    return (int(year.group(1)) if year else tahun, bulan) if bulan else None


def _choice(value: Any, choices: tuple[str, ...]) -> str | None:
    """Pilihan tanpa beda huruf/spasi; None bila kosong, ValueError bila di luar pilihan."""
    text = _key(value)
    if not text:
        return None
    for choice in choices:
        if text == choice.lower():
            return choice
    raise ValueError(text)


def read_workbook(content: Any, level: str, tahun: int) -> tuple[list[dict[str, Any]], list[str]]:
    """level 'l2' | 'l3'. Semua sheet yang punya header dibaca; satu baris salah = ExcelError dengan pesan per baris.
    Sisa Piutang (dan Status L2) dihitung server seperti Ubah BU; nilai Excel yang berbeda jadi peringatan, bukan galat."""
    columns = L2_COLUMNS if level == "l2" else L3_COLUMNS
    workbook = load_workbook(content, read_only=True, data_only=True)
    try:
        parsed, problems, warnings, seen, found = [], [], [], set(), False
        for sheet in workbook.worksheets:
            rows = list(sheet.iter_rows(values_only=True))
            header = _header(rows, columns)
            if not header:
                continue
            found = True
            start, index = header
            if level == "l3":   # header dua baris: kolom centang Status Kepatuhan dan Kondisi Badan Usaha
                start, ticks = _ticks(rows, start, (L3_STATUS_TICKS, L3_KONDISI_TICKS))
                index = {**index, **ticks}
            for position, values in enumerate(rows[start + 1:], start=start + 2):
                values = (*values, *[None] * (max(index.values()) + 1 - len(values)))
                cell = {field: values[i] for field, i in index.items()}
                kode = normalize_kode(cell["kode_bu"])
                if not kode or kode == "CONTOH":   # baris kosong / baris contoh template
                    continue
                where = f"Sheet {sheet.title} baris {position} (Kode {kode[:20]})"
                for field in (L2_AMOUNTS if level == "l2" else L3_AMOUNTS):
                    cell[field] = _dash(cell[field])
                errors = [amount_error(cell[field], columns[field]) for field in (L2_AMOUNTS if level == "l2" else L3_AMOUNTS)]
                if not (kode.isdigit() and len(kode) == 8):
                    errors.append(f"Kode Entitas harus 8 digit angka ({kode[:40]}).")
                row = {"kode_bu": kode, "nama_bu": normalize_name(cell["nama_bu"]),
                       **{field: parse_amount(cell[field]) for field in (L2_AMOUNTS if level == "l2" else L3_AMOUNTS)}}
                paid, total = ("jumlah_bayar", "total_piutang") if level == "l2" else ("piutang_terbayar", "nilai_piutang")
                if not row["nama_bu"]:
                    errors.append(f"{columns['nama_bu']} wajib diisi.")
                if row["jml_bulan_menunggak"] > 999:
                    errors.append(f"{columns['jml_bulan_menunggak']} maksimal 999 ({row['jml_bulan_menunggak']}).")
                if (row[paid] or 0) > (row[total] or 0):
                    errors.append(f"{columns[paid]} tidak boleh melebihi {columns[total]}.")
                sisa = (row[total] or 0) - (row[paid] or 0)
                if cell["sisa_piutang"] not in (None, "") and row["sisa_piutang"] != sisa:
                    warnings.append(f"{where}: Sisa Piutang di file {row['sisa_piutang']}, dihitung {sisa}.")
                row["sisa_piutang"] = sisa
                if level == "l2":
                    periode = _periode(cell["periode"], tahun)
                    if not periode:
                        errors.append(f"Periode Awal Menunggak tidak dikenal ({str(cell['periode'])[:40]}).")
                    row["tahun"], row["bulan"] = periode or (tahun, "")
                    try:
                        row["tanggal_bayar"] = _date(cell["tanggal_bayar"])
                        if row["tanggal_bayar"] and not 2000 <= row["tanggal_bayar"].year <= 2100:
                            errors.append(f"Tanggal Bayar harus di antara tahun 2000 dan 2100 ({row['tanggal_bayar']}).")
                    except ValueError:
                        errors.append(f"Tanggal Bayar harus tanggal atau dd/mm/yyyy ({str(cell['tanggal_bayar'])[:40]}).")
                    try:
                        status = _choice(cell["status"], STATUS_L2)
                    except ValueError:
                        status = None
                        errors.append(f"Status harus Lunas atau Belum Bayar ({str(cell['status'])[:40]}).")
                    row["status"] = status_l2(sisa)
                    if status and status != row["status"]:
                        warnings.append(f"{where}: Status di file {status}, dihitung {row['status']}.")
                    unique = (row["tahun"], row["bulan"], kode)
                else:
                    for g, (label, group, field) in enumerate((("Status Kepatuhan", L3_STATUS_TICKS, "status_kepatuhan"),
                                                               ("Kondisi Badan Usaha", L3_KONDISI_TICKS, "kondisi_bu"))):
                        ticked = [value for i, (_, value) in enumerate(group) if _ticked(cell[f"tick{g}_{i}"])]
                        if len(ticked) > 1:
                            errors.append(f"{label}: hanya boleh satu centang ({' dan '.join(title for title, _ in group)} sama-sama dicentang).")
                        row[field] = ticked[0] if len(ticked) == 1 else None
                    try:
                        row["tanggal_terakhir_bayar"] = _date(cell["tanggal_terakhir_bayar"])
                        if row["tanggal_terakhir_bayar"] and not 2000 <= row["tanggal_terakhir_bayar"].year <= 2100:
                            errors.append(f"Tanggal Terakhir Bayar harus di antara tahun 2000 dan 2100 ({row['tanggal_terakhir_bayar']}).")
                    except ValueError:
                        errors.append(f"Tanggal Terakhir Bayar harus tanggal atau teks seperti 17 Januari 2026 ({str(cell['tanggal_terakhir_bayar'])[:40]}).")
                    unique = kode
                if unique in seen:
                    errors.append("Kode Entitas duplikat" + (f" di bulan {row['bulan']}." if level == "l2" else "."))
                seen.add(unique)
                problems += [f"{where}: {error}" for error in errors if error]
                parsed.append(row)
        if not found:
            raise ExcelError("Kolom tidak ditemukan: Kode Entitas. Pakai template BU " + level.upper() + ".")
        if problems:
            raise ExcelError("Data lama tidak diubah. Perbaiki dulu:\n" + "\n".join(problems[:50]))
        return parsed, warnings
    finally:
        workbook.close()


def status_l2(sisa: int) -> str:
    return "Lunas" if sisa <= 0 else "Belum Bayar"


def build_template(level: str, bulan: str, tahun: int) -> bytes:
    if level == "l2":
        headers = list(L2_COLUMNS.values())
        example = ["CONTOH", "PT CONTOH", bulan, 3, 3000000, 1000000, 2000000, None, "Belum Bayar"]
    else:
        return _template_l3(tahun)
    return template_workbook(bulan, headers, example, text_columns=(0,))


def _template_l3(tahun: int) -> bytes:
    """Format file L3 pemilik: header dua baris (kolom biasa digabung dua baris; Status Kepatuhan dan Kondisi Badan Usaha
    masing-masing dua kolom centang), baris CONTOH di baris 3."""
    singles = [f"{label} {tahun - 1}" if field in PREFIX_COLUMNS else label for field, label in L3_COLUMNS.items()]
    sub = [f"{title} (√)" for title, _ in L3_STATUS_TICKS] + [title for title, _ in L3_KONDISI_TICKS]
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = str(tahun)
    sheet.append(singles + ["Status Kepatuhan", None, "Kondisi Badan Usaha", None])
    sheet.append([None] * len(singles) + sub)
    sheet.append(["CONTOH", "PT CONTOH", 12, 12000000, 2000000, None, 10000000])
    last = len(singles)
    for column in range(1, last + 1):
        sheet.merge_cells(start_row=1, start_column=column, end_row=2, end_column=column)
    sheet.merge_cells(start_row=1, start_column=last + 1, end_row=1, end_column=last + 2)
    sheet.merge_cells(start_row=1, start_column=last + 3, end_row=1, end_column=last + 4)
    for row in (1, 2):
        for column in range(1, last + 5):
            cell = sheet.cell(row=row, column=column)
            cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="059669")
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for column in range(1, last + 5):
        sheet.cell(row=3, column=column).font = Font(italic=True, color="808080")
        sheet.column_dimensions[get_column_letter(column)].width = 24 if column <= last else 20
    for row in range(3, 2003):   # kode berformat teks agar nol di depan tidak hilang
        sheet.cell(row=row, column=1).number_format = "@"
    sheet.freeze_panes = "A3"
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


# Kategori BU di tahun itu, dihitung saat tampil: "L2" bila ada di daftar L2 (bulan mana pun), "L3" bila di daftar L3.
def kategori_sql(column: str) -> str:
    return (
        f"ARRAY_REMOVE(ARRAY[CASE WHEN EXISTS (SELECT 1 FROM bu_l2 k2 WHERE k2.tahun = %(tahun)s AND k2.kode_bu = {column}) THEN 'L2' END, "
        f"CASE WHEN EXISTS (SELECT 1 FROM bu_l3 k3 WHERE k3.tahun = %(tahun)s AND k3.kode_bu = {column}) THEN 'L3' END], NULL) AS kategori"
    )


# BU yang sudah di-Lapse tidak tampil di daftar/monitoring/pilihan BU L2 dan L3 mulai bulan Lapse (riwayat sebelumnya tetap). Dihitung dari aktivitas
# jenis lapse (tanpa flag di bu_l2/bu_l3): Lapse dihapus = BU tampil lagi. L2 per baris: bulan baris >= bulan Lapse paling awal.
_MONTHS_ARRAY = "ARRAY[" + ", ".join(f"'{m}'" for m in MONTHS) + "]::text[]"


def l2_visible(alias: str) -> str:
    return (f"NOT EXISTS (SELECT 1 FROM aktivitas lz WHERE lz.jenis = 'lapse' AND lz.kode_bu = {alias}.kode_bu "
            f"AND lz.tanggal < (make_date({alias}.tahun, array_position({_MONTHS_ARRAY}, {alias}.bulan), 1) + INTERVAL '1 month')::date)")


def l3_visible(alias: str, akhir: str) -> str:
    """L3 satu daftar per tahun (tanpa bulan): tersembunyi bila ada Lapse sebelum tanggal `akhir` (ekspresi SQL, awal bulan sesudah akhir rentang)."""
    return f"NOT EXISTS (SELECT 1 FROM aktivitas lz WHERE lz.jenis = 'lapse' AND lz.kode_bu = {alias}.kode_bu AND lz.tanggal < {akhir})"


def l3_end(tahun: int, today: date) -> date:
    """Akhir untuk daftar L3 tanpa rentang bulan: Lapse sampai bulan berjalan, paling jauh akhir tahun itu."""
    return min(date(tahun + 1, 1, 1), date(today.year + (today.month == 12), today.month % 12 + 1, 1))


# Jumlah aktivitas BU itu di periode (dan jenis, bila diisi). Butuh parameter mulai, akhir, jenis.
def aktivitas_sql(column: str) -> str:
    return (
        f"(SELECT COUNT(*) FROM aktivitas a WHERE a.kode_bu = {column} AND a.tanggal >= %(mulai)s AND a.tanggal < %(akhir)s "
        "AND (%(jenis)s = '' OR a.jenis = %(jenis)s)) AS aktivitas"
    )


def l2_months(conn: Any, tahun: int) -> list[str]:
    found = {row["bulan"] for row in conn.execute("SELECT DISTINCT bulan FROM bu_l2 WHERE tahun = %s", (tahun,))}
    return [bulan for bulan in MONTHS if bulan in found]


def period(tahun: int, dari: str, sampai: str) -> dict[str, Any]:
    """Parameter SQL rentang bulan: indeks bulan (1-12) dan rentang tanggal [mulai, akhir)."""
    first, last = MONTHS.index(dari) + 1, MONTHS.index(sampai) + 1
    return {"tahun": tahun, "dari_i": first, "sampai_i": last, "months": MONTHS, "mulai": date(tahun, first, 1),
            "akhir": date(tahun + 1, 1, 1) if last == 12 else date(tahun, last + 1, 1)}


SEARCH_SQL = "(%(q)s = '' OR x.nama_bu ILIKE %(like)s ESCAPE '\\' OR x.kode_bu ILIKE %(like)s ESCAPE '\\')"


def l2_rows(conn: Any, params: dict[str, Any], q: str, jenis: str, status: str) -> list[dict[str, Any]]:
    return conn.execute(
        f"SELECT * FROM (SELECT x.*, {kategori_sql('x.kode_bu')}, {aktivitas_sql('x.kode_bu')} FROM bu_l2 x "
        "WHERE x.tahun = %(tahun)s AND array_position(%(months)s::text[], x.bulan) BETWEEN %(dari_i)s AND %(sampai_i)s "
        f"AND {l2_visible('x')} AND {SEARCH_SQL} AND (%(status)s = '' OR x.status = %(status)s)) r "
        "WHERE (%(jenis)s = '' OR r.aktivitas > 0) ORDER BY r.sisa_piutang DESC, r.kode_bu, array_position(%(months)s::text[], r.bulan)",
        {**params, "q": q, "like": like_pattern(q), "jenis": jenis, "status": status},
    ).fetchall()


def l3_rows(conn: Any, params: dict[str, Any], q: str, jenis: str) -> list[dict[str, Any]]:
    return conn.execute(
        f"SELECT * FROM (SELECT x.*, {kategori_sql('x.kode_bu')}, {aktivitas_sql('x.kode_bu')} FROM bu_l3 x "
        f"WHERE x.tahun = %(tahun)s AND {l3_visible('x', '%(akhir)s')} AND {SEARCH_SQL}) r "
        "WHERE (%(jenis)s = '' OR r.aktivitas > 0) ORDER BY r.sisa_piutang DESC, r.kode_bu",
        {**params, "q": q, "like": like_pattern(q), "jenis": jenis},
    ).fetchall()


TABLE = {"l2": "bu_l2", "l3": "bu_l3"}
# Satu bulan (L2) atau satu tahun (L3): cakupan workspace admin.
SCOPE = {"l2": "tahun = %(tahun)s AND bulan = %(bulan)s", "l3": "tahun = %(tahun)s"}
# Kolom kunci (dengan tipe untuk UNNEST) dan kolom isi yang dibandingkan untuk menentukan baris berubah atau tidak.
KEYS = {"l2": {"tahun": "int", "bulan": "text", "kode_bu": "text"}, "l3": {"tahun": "int", "kode_bu": "text"}}
FIELDS = {
    "l2": ("nama_bu", "jml_bulan_menunggak", "total_piutang", "jumlah_bayar", "sisa_piutang", "tanggal_bayar", "status"),
    "l3": ("nama_bu", "jml_bulan_menunggak", "nilai_piutang", "piutang_terbayar", "sisa_piutang", "status_kepatuhan", "tanggal_terakhir_bayar", "kondisi_bu"),
}


def _write(conn: Any, level: str, rows: list[dict[str, Any]]) -> None:
    """Tambah baris, atau perbarui bila (tahun, bulan, kode) / (tahun, kode) sudah ada. Baris sudah membawa tahun (dan bulan untuk L2)."""
    columns = [*KEYS[level], *FIELDS[level]]
    names, values = ", ".join(columns), ", ".join(f"%({c})s" for c in columns)
    update = ", ".join(f"{c} = excluded.{c}" for c in FIELDS[level])
    with conn.cursor() as cur:
        cur.executemany(f"INSERT INTO {TABLE[level]} ({names}) VALUES ({values}) ON CONFLICT ({', '.join(KEYS[level])}) DO UPDATE SET {update}", rows)


def _ref(level: str, row: dict[str, Any]) -> dict[str, Any]:
    return {"kode_bu": row["kode_bu"], "nama_bu": row["nama_bu"], **({"bulan": row["bulan"], "tahun": row["tahun"]} if level == "l2" else {})}


def split(conn: Any, level: str, rows: list[dict[str, Any]]) -> tuple[list, list, list]:
    """(baru, diperbarui, sama): baris belum ada, baris yang sudah ada dengan isi berbeda, dan yang sudah ada dengan isi sama."""
    keys = KEYS[level]
    found = {tuple(r[c] for c in keys): r for r in conn.execute(
        f"SELECT * FROM {TABLE[level]} WHERE ({', '.join(keys)}) IN (SELECT * FROM UNNEST({', '.join(f'%({c})s::{t}[]' for c, t in keys.items())}))",
        {c: [r[c] for r in rows] for c in keys}).fetchall()}
    result: tuple[list, list, list] = ([], [], [])
    for row in rows:
        old = found.get(tuple(row[c] for c in keys))
        result[0 if old is None else 2 if all(old[f] == row[f] for f in FIELDS[level]) else 1].append(row)
    return result


def _add_only(conn: Any, level: str, rows: list[dict[str, Any]], source: str, tahun: int, label: str) -> dict[str, Any]:
    """Mode Tambah: BU baru ditambah, BU yang sudah ada di bulan (L2) / tahun (L3) yang sama diperbarui dengan isi file, sisanya tidak disentuh."""
    baru, diperbarui, sama = split(conn, level, rows)
    _write(conn, level, baru + diperbarui)
    detail = {"masuk": [_ref(level, r) for r in baru], "keluar": [], "diperbarui": [_ref(level, r) for r in diperbarui]}
    log_change(conn, "tambah", source, TABLE[level], tahun, label, len(baru) + len(diperbarui), 0, detail)
    return {"written": len(baru) + len(diperbarui), "deleted": 0, **detail, "baru": detail["masuk"], "tidak_berubah": len(sama)}


def _also(conn: Any, level: str, tahun: int | list[int], kodes: list[str]) -> list[dict[str, Any]]:
    """BU file ini yang juga ada di daftar level lain pada tahun yang sama (untuk peringatan di pratinjau)."""
    return conn.execute(
        f"SELECT kode_bu, MIN(nama_bu) AS nama_bu FROM {TABLE[level]} WHERE tahun = ANY(%s) AND kode_bu = ANY(%s) GROUP BY kode_bu ORDER BY kode_bu",
        (tahun if isinstance(tahun, list) else [tahun], kodes)).fetchall()


def import_l2(conn: Any, rows: list[dict[str, Any]], source: str, tahun: int, mode: str = "ganti") -> dict[str, Any]:
    """Ganti: data tiap (tahun, bulan) yang ada di file diganti, bulan lain tetap; masuk/keluar dibanding data yang diganti.
    Tambah: lihat _add_only."""
    months = sorted({(row["tahun"], row["bulan"]) for row in rows}, key=lambda m: (m[0], MONTHS.index(m[1])))
    label = ", ".join(bulan if year == tahun else f"{bulan} {year}" for year, bulan in months)
    if mode == "tambah":
        extra = _add_only(conn, "l2", rows, source, tahun, label)
        old = []
    else:
        keys = {"tahun": [m[0] for m in months], "bulan": [m[1] for m in months]}
        old = conn.execute(
            "DELETE FROM bu_l2 WHERE (tahun, bulan) IN (SELECT * FROM UNNEST(%(tahun)s::int[], %(bulan)s::text[])) RETURNING tahun, bulan, kode_bu, nama_bu",
            keys,
        ).fetchall()
        _write(conn, "l2", rows)
        before = {(r["tahun"], r["bulan"], r["kode_bu"]): r["nama_bu"] for r in old}
        after = {(r["tahun"], r["bulan"], r["kode_bu"]): r["nama_bu"] for r in rows}
        pick = lambda keys, names: [{"kode_bu": k[2], "nama_bu": names[k], "bulan": k[1], "tahun": k[0]} for k in sorted(keys - (before.keys() & after.keys()), key=str)]
        extra = {"masuk": pick(after.keys(), after), "keluar": pick(before.keys(), before)}
        log_change(conn, "ganti" if old else "upload", source, "bu_l2", tahun, label, len(rows), len(old), extra)
    return {
        "written": len(rows), "deleted": len(old), "months": [{"tahun": year, "bulan": bulan} for year, bulan in months], **extra,
        "juga_l3": _also(conn, "l3", sorted({m[0] for m in months}), [r["kode_bu"] for r in rows]), "total_tunggakan": sum(r["sisa_piutang"] for r in rows),
        "beda_tahun": [{"kode_bu": r["kode_bu"], "nama_bu": r["nama_bu"], "tahun": r["tahun"], "bulan": r["bulan"]} for r in rows if r["tahun"] != tahun],
    }


def import_l3(conn: Any, rows: list[dict[str, Any]], source: str, tahun: int, bulan: str, mode: str = "ganti") -> dict[str, Any]:
    """Ganti: isi file mengganti seluruh daftar L3 tahun itu; bulan hanya dicatat di riwayat. Tambah: lihat _add_only."""
    rows = [{**row, "tahun": tahun} for row in rows]
    if mode == "tambah":
        extra, old = _add_only(conn, "l3", rows, source, tahun, bulan), []
    else:
        old = conn.execute("DELETE FROM bu_l3 WHERE tahun = %s RETURNING kode_bu, nama_bu", (tahun,)).fetchall()
        _write(conn, "l3", rows)
        before = {r["kode_bu"]: r["nama_bu"] for r in old}
        after = {r["kode_bu"]: r["nama_bu"] for r in rows}
        extra = {
            "masuk": [{"kode_bu": k, "nama_bu": after[k]} for k in sorted(after.keys() - before.keys())],
            "keluar": [{"kode_bu": k, "nama_bu": before[k]} for k in sorted(before.keys() - after.keys())],
        }
        log_change(conn, "ganti" if old else "upload", source, "bu_l3", tahun, bulan, len(rows), len(old), extra)
    return {"written": len(rows), "deleted": len(old), "months": [{"tahun": tahun, "bulan": bulan}], **extra,
            "juga_l2": _also(conn, "l2", tahun, [r["kode_bu"] for r in rows]), "total_tunggakan": sum(r["sisa_piutang"] for r in rows)}


def clean_rows(level: str, rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Baris workspace: aturan isi sama dengan upload (read_workbook). Sisa Piutang dan Status L2 dihitung di sini, nilai kiriman klien diabaikan."""
    columns = L2_COLUMNS if level == "l2" else L3_COLUMNS
    amounts = [f for f in (L2_AMOUNTS if level == "l2" else L3_AMOUNTS) if f != "sisa_piutang"]
    paid, total = ("jumlah_bayar", "total_piutang") if level == "l2" else ("piutang_terbayar", "nilai_piutang")
    cleaned, errors, seen = [], [], set()
    for position, cell in enumerate(rows, start=1):
        kode = normalize_kode(cell.get("kode_bu"))
        found = []
        if not kode:
            found.append("Kode BU kosong.")
        elif not (kode.isdigit() and len(kode) == 8):
            found.append(f"Kode BU harus 8 digit angka ({kode[:40]}).")
        elif kode in seen:
            found.append("Kode BU duplikat.")
        seen.add(kode)
        row = {"kode_bu": kode, "nama_bu": normalize_name(cell.get("nama_bu")), **{f: parse_amount(cell.get(f)) for f in amounts}}
        if not row["nama_bu"]:
            found.append(f"{columns['nama_bu']} wajib diisi.")
        found += [error for f in amounts if (error := amount_error(cell.get(f), columns[f]))]
        if row["jml_bulan_menunggak"] > 999:
            found.append(f"{columns['jml_bulan_menunggak']} maksimal 999 ({row['jml_bulan_menunggak']}).")
        if row[paid] > row[total]:
            found.append(f"{columns[paid]} tidak boleh melebihi {columns[total]}.")
        row["sisa_piutang"] = row[total] - row[paid]
        date_field = "tanggal_bayar" if level == "l2" else "tanggal_terakhir_bayar"
        try:
            row[date_field] = _date(cell.get(date_field))
            if row[date_field] and not 2000 <= row[date_field].year <= 2100:
                found.append(f"{columns.get(date_field, date_field)} harus di antara tahun 2000 dan 2100.")
        except ValueError:
            row[date_field] = None
            found.append(f"{columns.get(date_field, date_field)} harus tanggal ({str(cell.get(date_field))[:40]}).")
        if level == "l2":
            row["status"] = status_l2(row["sisa_piutang"])
        else:
            for field, label, choices in (("status_kepatuhan", "Status Kepatuhan", STATUS_L3), ("kondisi_bu", "Kondisi Badan Usaha", KONDISI_L3)):
                try:
                    row[field] = _choice(cell.get(field), choices)
                except ValueError:
                    row[field] = None
                    found.append(f"{label} harus {' atau '.join(choices)}.")
        errors += [f"Baris {position}{f' (Kode {kode[:20]})' if kode else ''}: {error}" for error in found]
        cleaned.append(row)
    return cleaned, errors


def workspace_rows(conn: Any, level: str, tahun: int, bulan: str) -> list[dict[str, Any]]:
    """Isi workspace admin: semua baris tersimpan apa adanya (L2 satu bulan, L3 satu tahun), tanpa penyaring Lapse."""
    return conn.execute(
        f"SELECT kode_bu, {', '.join(FIELDS[level])} FROM {TABLE[level]} WHERE {SCOPE[level]} "
        "ORDER BY sisa_piutang DESC, kode_bu", {"tahun": tahun, "bulan": bulan}).fetchall()


def workspace_plan(conn: Any, level: str, tahun: int, bulan: str, cleaned: list[dict[str, Any]], deletes: list[str]) -> dict[str, list]:
    """Apa yang akan terjadi pada simpan workspace: baris baru (hak Tambah), berubah (hak Ubah), tidak berubah, dan dihapus (hak Hapus).
    Kode yang ada di deletes sekaligus di upserts dianggap diubah, bukan dihapus."""
    rows = [{**r, "tahun": tahun, **({"bulan": bulan} if level == "l2" else {})} for r in cleaned]
    baru, diperbarui, sama = split(conn, level, rows) if rows else ([], [], [])
    wanted = [k for k in dict.fromkeys(normalize_kode(k) for k in deletes) if k and k not in {r["kode_bu"] for r in rows}]
    gone = conn.execute(
        f"SELECT kode_bu, nama_bu FROM {TABLE[level]} WHERE {SCOPE[level]} AND kode_bu = ANY(%(kodes)s) ORDER BY kode_bu",
        {"tahun": tahun, "bulan": bulan, "kodes": wanted}).fetchall()
    return {"baru": baru, "diperbarui": diperbarui, "sama": sama, "gone": gone}


def save_workspace(conn: Any, level: str, tahun: int, bulan: str, plan: dict[str, list]) -> dict[str, int]:
    """Tulis hasil workspace_plan dalam satu transaksi dan catat di Riwayat Perubahan (sumber Workspace). L3 tidak punya bulan: riwayat memakai
    bulan pencatatan terakhir tahun itu, seperti Hapus Daftar L3."""
    written = plan["baru"] + plan["diperbarui"]
    _write(conn, level, written)
    if plan["gone"]:
        conn.execute(f"DELETE FROM {TABLE[level]} WHERE {SCOPE[level]} AND kode_bu = ANY(%(kodes)s)",
                     {"tahun": tahun, "bulan": bulan, "kodes": [r["kode_bu"] for r in plan["gone"]]})
    if level == "l3":
        last = conn.execute("SELECT bulan FROM import_log WHERE jenis = 'bu_l3' AND tahun = %s ORDER BY id DESC LIMIT 1", (tahun,)).fetchone()
        bulan = last["bulan"] if last else ""
    ref = lambda rows: [_ref(level, {**r, "tahun": tahun, "bulan": bulan}) for r in rows]
    detail = {"masuk": ref(plan["baru"]), "keluar": ref(plan["gone"]), "diperbarui": ref(plan["diperbarui"])}
    log_change(conn, "workspace", "Workspace", TABLE[level], tahun, bulan, len(written), len(plan["gone"]), detail)
    return {"written": len(written), "deleted": len(plan["gone"]), "baru": len(plan["baru"]), "diperbarui": len(plan["diperbarui"]), "tidak_berubah": len(plan["sama"])}


def tunggakan(conn: Any, kategori: str, tahun: int, kode_bu: str, months: list[str]) -> list[dict[str, Any]]:
    """Rincian Tunggakan satu BU untuk modal Detail BU, tanpa penyaring Lapse. L2 dan PPU BU per bulan (hanya bulan yang ada datanya di `months`);
    L3 satu baris tahun itu (bulan diabaikan)."""
    if kategori == "l2":
        return conn.execute(
            "SELECT bulan, jml_bulan_menunggak, total_piutang, jumlah_bayar, sisa_piutang, tanggal_bayar, status FROM bu_l2 "
            "WHERE tahun = %s AND kode_bu = %s AND bulan = ANY(%s) ORDER BY array_position(%s::text[], bulan)", (tahun, kode_bu, months, list(MONTHS))).fetchall()
    if kategori == "l3":
        return conn.execute(
            "SELECT jml_bulan_menunggak, nilai_piutang, piutang_terbayar, sisa_piutang, tanggal_terakhir_bayar, status_kepatuhan, kondisi_bu "
            "FROM bu_l3 WHERE tahun = %s AND kode_bu = %s", (tahun, kode_bu)).fetchall()
    return [{"bulan": r["bulan"], "tagihan": r["tagihan"], "pembayaran": r["bayar"], "sisa_tagihan": r["tagihan"] - r["bayar"]}
            for r in monitoring_rows(conn, tahun, kode_bu) if r["bulan"] in months]


def monitoring(conn: Any, params: dict[str, Any], show_l2: bool, show_l3: bool) -> dict[str, Any]:
    """Kartu, tren (L2), dan 10 BU tunggakan tertinggi per tab Monitoring Badan Usaha."""
    p = {**params, "jenis": ""}
    in_period = "x.tahun = %(tahun)s AND array_position(%(months)s::text[], x.bulan) BETWEEN %(dari_i)s AND %(sampai_i)s"
    l2_period = f"{in_period} AND {l2_visible('x')}"   # Tab L2/L3 menyembunyikan BU ber-Lapse; tab SKK dan Lapse tidak
    count_in_period = "SELECT COUNT(*) AS n FROM aktivitas a WHERE a.tanggal >= %(mulai)s AND a.tanggal < %(akhir)s AND a.kode_bu IN "
    top_sql = lambda source: conn.execute(
        f"SELECT t.kode_bu, t.nama_bu, t.tunggakan, {kategori_sql('t.kode_bu')}, {aktivitas_sql('t.kode_bu')}, "
        "(SELECT jsonb_build_object('jenis', a.jenis, 'tanggal', a.tanggal) FROM aktivitas a WHERE a.kode_bu = t.kode_bu "
        "AND a.tanggal >= %(mulai)s AND a.tanggal < %(akhir)s ORDER BY a.tanggal DESC, a.id DESC LIMIT 1) AS aktivitas_terakhir "
        f"FROM ({source}) t "
        "ORDER BY t.tunggakan DESC, t.kode_bu LIMIT 10", p).fetchall()
    result: dict[str, Any] = {"l2": None, "l3": None}
    if show_l2:
        cards = conn.execute(f"SELECT COUNT(DISTINCT x.kode_bu) AS jumlah_bu, COALESCE(SUM(x.sisa_piutang), 0)::bigint AS total_tunggakan FROM bu_l2 x WHERE {l2_period}", p).fetchone()
        result["l2"] = {
            **cards,
            "total_aktivitas": conn.execute(count_in_period + f"(SELECT x.kode_bu FROM bu_l2 x WHERE {l2_period})", p).fetchone()["n"],
            "trend": conn.execute(
                f"SELECT x.bulan, COUNT(DISTINCT x.kode_bu) AS jumlah_bu, SUM(x.sisa_piutang)::bigint AS tunggakan, "
                f"SUM(x.jumlah_bayar)::bigint AS pembayaran FROM bu_l2 x WHERE {l2_period} "
                "GROUP BY x.bulan ORDER BY array_position(%(months)s::text[], x.bulan)", p).fetchall(),
            "top": top_sql(f"SELECT x.kode_bu, MIN(x.nama_bu) AS nama_bu, SUM(x.sisa_piutang)::bigint AS tunggakan FROM bu_l2 x WHERE {l2_period} GROUP BY x.kode_bu"),
        }
    if show_l3:
        l3_year = f"x.tahun = %(tahun)s AND {l3_visible('x', '%(akhir)s')}"
        cards = conn.execute(f"SELECT COUNT(*) AS jumlah_bu, COALESCE(SUM(x.sisa_piutang), 0)::bigint AS total_tunggakan FROM bu_l3 x WHERE {l3_year}", p).fetchone()
        result["l3"] = {
            **cards,
            "total_aktivitas": conn.execute(count_in_period + f"(SELECT x.kode_bu FROM bu_l3 x WHERE {l3_year})", p).fetchone()["n"],
            "top": top_sql(f"SELECT x.kode_bu, x.nama_bu, x.sisa_piutang AS tunggakan FROM bu_l3 x WHERE {l3_year}"),
        }
    for jenis in ("skk", "lapse"):
        # BU yang punya aktivitas jenis itu di periode; tunggakan = Sisa Piutang di L2 (periode) + L3 tahun itu.
        source = (
            "SELECT a.kode_bu, MIN(a.nama_bu) AS nama_bu, BOOL_OR(a.hasil = 'Hadir') AS hadir, "
            f"COALESCE((SELECT SUM(x.sisa_piutang) FROM bu_l2 x WHERE x.kode_bu = a.kode_bu AND {in_period}), 0) "
            "+ COALESCE((SELECT SUM(y.sisa_piutang) FROM bu_l3 y WHERE y.kode_bu = a.kode_bu AND y.tahun = %(tahun)s), 0) AS tunggakan "
            f"FROM aktivitas a WHERE a.jenis = '{jenis}' AND a.tanggal >= %(mulai)s AND a.tanggal < %(akhir)s GROUP BY a.kode_bu"
        )
        cards = conn.execute(
            f"SELECT COUNT(*) AS jumlah_bu, COUNT(*) FILTER (WHERE hadir) AS kehadiran, COALESCE(SUM(tunggakan), 0)::bigint AS total_tunggakan FROM ({source}) s", p,
        ).fetchone()
        if jenis == "lapse":
            cards.pop("kehadiran")
        result[jenis] = {**cards, "top": top_sql(source)}
    return result
