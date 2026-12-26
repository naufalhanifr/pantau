"""Surat Riktor/Riklap: isi template .docx (isian {nama}) lalu ubah ke PDF dengan LibreOffice."""
import re
import shutil
import subprocess
import tempfile
import threading
import zipfile
from datetime import date
from html import unescape
from io import BytesIO
from pathlib import Path
from typing import Any
from xml.etree.ElementTree import ParseError
from xml.sax.saxutils import escape

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring

from ..config import MONTHS

AKTIVITAS = {"riktor": "kantor", "riklap": "lapangan"}
NAMA = {"riktor": "Riktor", "riklap": "Riklap"}
HAL = {"riktor": "Panggilan Pemeriksaan Kantor", "riklap": "Pemberitahuan Pemeriksaan Lapangan"}
ISIAN = ("nomor", "tanggal_surat", "kode_bu", "nama_bu", "hari_tanggal", "waktu")
# Isian yang sudah dihapus: template tersimpan yang masih memuatnya tidak boleh menampilkan teks mentah {..}, jadi diisi kosong.
DIHAPUS = ("batas_kirim",)
HARI = ("Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu")
# Nomor surat = <urut>/V-03/<BBTT>; periode BBTT = bulan dan 2 digit tahun Tanggal surat.
NOMOR_SQL = "s.nomor_urut || '/V-03/' || s.periode"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def active_numbers(conn: Any, ids: list[int]) -> dict[int, str]:
    """aktivitas_id -> nomor surat aktif (belum dibatalkan) untuk aktivitas yang suratnya masih berlaku."""
    return {r["aktivitas_id"]: r["nomor"] for r in conn.execute(
        f"SELECT s.aktivitas_id, {NOMOR_SQL} AS nomor FROM surat s WHERE s.aktivitas_id = ANY(%s) AND s.dibatalkan_at IS NULL", (ids,))}

_TEXT = re.compile(r"(<w:t(?:\s[^>]*)?>)([^<]*)</w:t>")
_PLACEHOLDER = re.compile(r"\{(" + "|".join(ISIAN + DIHAPUS) + r")\}")
_ANY = re.compile(r"\{([^{}\s]{1,40})\}")
_PART = re.compile(r"word/(document|header\d*|footer\d*)\.xml")
# LibreOffice mengambil sumber luar (gambar/berkas tertaut, field penarik isi) saat membuat PDF: template yang memuatnya ditolak,
# supaya PDF tidak bisa dipakai membaca file server atau alamat jaringan internal (SSRF). Diperiksa dari XML yang di-parse.
_FIELD = re.compile(r"\b(?:INCLUDETEXT|INCLUDEPICTURE|LINK|DDE|DDEAUTO|IMPORT|AUTOTEXT)\b", re.I)
# Templat lampiran Word (attachedTemplate, mis. Normal.dotm atau templat kop kantor) ada di banyak surat: boleh diupload, tapi
# relasi dan elemennya dibuang sebelum diperiksa dan sebelum diberikan ke LibreOffice. Tag yang tidak terbuang tetap ditolak pemeriksa.
_MERGEFIELD = re.compile(r"\bMERGEFIELD\b", re.I)
_ATTR = rb"(?:[^>\"']|\"[^\"]*\"|'[^']*')*"
_RELATIONSHIP = re.compile(rb"<Relationship\b" + _ATTR + rb">")
_ATTACHED_TAG = re.compile(rb"<w:attachedTemplate\b" + _ATTR + rb">")


MAIL_MERGE_MESSAGE = ("Template masih memakai mail merge Word (sumber data Excel). Di Word: Mailings → Start Mail Merge → Normal Word Document, "
                      "lalu ganti setiap field «…» dengan isian seperti {nama_bu}, {nomor}, {tanggal_surat}, {hari_tanggal}, {waktu}. Unggah lagi.")


class SuratError(Exception):
    pass


class SuratBusy(SuratError):
    """Semua slot LibreOffice terpakai terlalu lama; permintaan diminta mengulang (503)."""


def periode(tanggal_surat: date) -> str:
    return f"{tanggal_surat.month:02d}{tanggal_surat.year % 100:02d}"


def nomor(urut: int, tanggal_surat: date) -> str:
    return f"{urut}/V-03/{periode(tanggal_surat)}"


def tanggal(value: date) -> str:
    return f"{value.day:02d} {MONTHS[value.month - 1]} {value.year}"


def values(row: dict[str, Any]) -> dict[str, str]:
    """row: jenis, nomor_urut, tanggal_surat, kode_bu, nama_bu, tanggal (pemeriksaan), jam_mulai, jam_selesai."""
    jam = row["jenis"] == "riktor" and row["jam_mulai"] and row["jam_selesai"]
    return {
        "nomor": nomor(row["nomor_urut"], row["tanggal_surat"]), "tanggal_surat": tanggal(row["tanggal_surat"]),
        "kode_bu": row["kode_bu"], "nama_bu": row["nama_bu"],
        "hari_tanggal": f"{HARI[row['tanggal'].weekday()]}, {tanggal(row['tanggal'])}",
        "waktu": f"{row['jam_mulai'].replace(':', '.')} - {row['jam_selesai'].replace(':', '.')}" if jam else "",
        **dict.fromkeys(DIHAPUS, ""),
    }


def file_name(row: dict[str, Any]) -> str:
    nama = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", row["nama_bu"]).strip()
    return f"{row['nomor_urut']}. {HAL[row['jenis']]}_{nama}.pdf"


def _fill_paragraph(xml: str, data: dict[str, str]) -> str:
    """Isian yang terpecah di beberapa run Word tetap diganti: teks paragraf digabung, nilai masuk ke run awal isian."""
    found = list(_TEXT.finditer(xml))
    texts = [unescape(match[2]) for match in found]
    joined = "".join(texts)
    if not _PLACEHOLDER.search(joined):
        return xml
    owner = [i for i, text in enumerate(texts) for _ in text]
    out, pos = [""] * len(texts), 0
    for match in _PLACEHOLDER.finditer(joined):
        for k in range(pos, match.start()):
            out[owner[k]] += joined[k]
        out[owner[match.start()]] += data[match[1]]
        pos = match.end()
    for k in range(pos, len(joined)):
        out[owner[k]] += joined[k]
    pieces, last = [], 0
    for match, text in zip(found, out):
        pieces += [xml[last:match.start()], f'<w:t xml:space="preserve">{escape(text)}</w:t>']
        last = match.end()
    return "".join(pieces) + xml[last:]


# Blok alamat (baris "Kantor Cabang" + gambar EMF) ikut mengalir di badan: nama BU panjang menurunkannya ke pita hijau di dasar halaman.
# Salinan dikunci ke halaman 1: gambar 27 pt dari tepi bawah (teks terbawah ±5 mm di atas pita), baris "Kantor Cabang" jadi frame di atasnya (dipasang di atas paragraf pertama).
_PARAGRAPH = re.compile(r"<w:tbl[ >]|</w:tbl>|<w:p(?:\s[^>]*)?(?<!/)>.*?</w:p>", re.S)
_PPR_HEAD = re.compile(r"(<w:pPr>(?:<w:(?:pStyle|keepNext|keepLines)\b[^>]*/>)*)")
_EMU, _BLOCK_BOTTOM = 635, 27 * 12700   # EMU per twip; jarak dasar gambar ke tepi bawah halaman


def _attr(tag: str, name: str) -> str | None:
    found = re.search(rf'\b{name}="([^"]*)"', tag)
    return found[1] if found else None


def _blank(paragraph: str) -> bool:
    """Paragraf hanya spasi: tanpa teks, gambar, page break, field, bookmark, frame, atau pemisah seksi."""
    if re.search(r"<w:(?:drawing|pict|object|br|fldChar|fldSimple|sectPr|framePr|bookmark\w+|hyperlink|instrText)\b", paragraph):
        return False
    body = re.sub(r"<w:(pPr|rPr)>.*?</w:\1>|<w:(?:lastRenderedPageBreak|tab)\s*/>|<w:r(?:\s[^>]*)?>|</w:r>|<w:t(?:\s[^>]*)?>\s*</w:t>", "", paragraph, flags=re.S)
    return re.fullmatch(r"<w:p(?:\s[^>]*)?>\s*</w:p>", body) is not None


def _in_ppr(paragraph: str, tag: str) -> str | None:
    if re.search(r"<w:pPr\s*/>", paragraph):
        return None
    if "<w:pPr>" in paragraph:
        return _PPR_HEAD.sub(lambda m: m[1] + tag, paragraph, count=1)
    return re.sub(r"^(<w:p(?:\s[^>]*)?>)", lambda m: f"{m[1]}<w:pPr>{tag}</w:pPr>", paragraph, count=1)


def _pin_address(xml: str, targets: dict[str, str]) -> str:
    """Kunci blok alamat ke halaman 1. Struktur tidak dikenali -> xml dikembalikan apa adanya."""
    sect = re.findall(r"<w:sectPr\b", xml)
    size, margin = re.search(r"<w:pgSz\b[^>]*>", xml), re.search(r"<w:pgMar\b[^>]*>", xml)
    if "txbxContent" in xml or len(sect) != 1 or not size or not margin:
        return xml
    try:
        page_w, page_h = int(_attr(size[0], "w:w")), int(_attr(size[0], "w:h"))
        left, right = int(_attr(margin[0], "w:left")), int(_attr(margin[0], "w:right"))
    except (TypeError, ValueError):
        return xml
    blocks, depth, table = [], 0, 0   # paragraf & tabel tingkat atas, urut dokumen: (jenis, awal, akhir)
    for match in _PARAGRAPH.finditer(xml):
        if match[0].startswith("<w:tbl"):
            depth += 1
            table = match.start() if depth == 1 else table
        elif match[0] == "</w:tbl>":
            depth -= 1
            if depth == 0:
                blocks.append(("tbl", table, match.end()))
        elif depth == 0:
            blocks.append(("p", match.start(), match.end()))
    emf = [i for i, (kind, a, b) in enumerate(blocks) if kind == "p" and "<wp:anchor" in xml[a:b]
           and (m := re.search(r'r:embed="([^"]+)"', xml[a:b])) and targets.get(m[1], "").lower().endswith(".emf")]
    if len(emf) != 1 or emf[0] == 0:
        return xml
    at = emf[0]
    start, end = blocks[at][1], blocks[at][2]
    paragraph = xml[start:end]
    shape = re.findall(r"<w:drawing>.*?</w:drawing>", paragraph, re.S)
    if len(shape) != 1 or "<w:framePr" in paragraph or "<wp:wrapNone/>" not in shape[0]:
        return xml
    pos_h = re.search(r'<wp:positionH relativeFrom="column"><wp:posOffset>(-?\d+)</wp:posOffset></wp:positionH>', shape[0])
    pos_v = re.search(r'<wp:positionV relativeFrom="paragraph"><wp:posOffset>(-?\d+)</wp:posOffset></wp:positionV>', shape[0])
    extent = re.search(r'<wp:extent cx="\d+" cy="(\d+)"\s*/>', shape[0])
    if not (pos_h and pos_v and extent) or not 0 <= int(pos_v[1]) < int(extent[1]):
        return xml
    # Run yang hanya berisi gambar itu dipindah utuh.
    inside = paragraph.find(shape[0])
    run_start = max(paragraph.rfind("<w:r>", 0, inside), paragraph.rfind("<w:r ", 0, inside))
    run_end = paragraph.find("</w:r>", inside) + len("</w:r>")
    run = paragraph[run_start:run_end]
    if run_start < 0 or len(re.findall(r"<w:r[ >]", run)) != 1 or "<w:t>" in run or "<w:t " in run:
        return xml
    height, offset = int(extent[1]), int(pos_v[1])
    top = page_h * _EMU - _BLOCK_BOTTOM - height   # puncak gambar dari tepi atas halaman
    moved = run.replace(pos_h[0], f'<wp:positionH relativeFrom="page"><wp:posOffset>{left * _EMU + int(pos_h[1])}</wp:posOffset></wp:positionH>')
    moved = moved.replace(pos_v[0], f'<wp:positionV relativeFrom="page"><wp:posOffset>{top}</wp:posOffset></wp:positionV>')
    frame = (f'<w:framePr w:w="{page_w - left - right}" w:h="{round((height + offset) / _EMU)}" w:hRule="exact" w:wrap="around" '
             f'w:vAnchor="page" w:hAnchor="page" w:x="{left}" w:y="{round((top - offset) / _EMU)}"/>')
    framed = _in_ppr(paragraph[:run_start] + paragraph[run_end:], frame)
    # Frame menempel ke paragraf SESUDAHNYA dan ikut halamannya: ditaruh tepat di atas paragraf pertama (pasti halaman 1), bukan di dasar alur.
    ends = re.findall(r"<w:bookmarkEnd\b[^>]*/>", paragraph)
    if framed is None or "<w:bookmarkStart" in paragraph:
        return xml
    framed = re.sub(r"<w:bookmarkEnd\b[^>]*/>", "", framed)
    # Spasi kosong di depan & belakang blok dibuang; paragraf isi pertama sesudahnya (halaman Lampiran) mulai halaman baru.
    spacers, k = [], at - 1
    while k > 0 and blocks[k][0] == "p" and _blank(xml[blocks[k][1]:blocks[k][2]]):
        spacers.append(k)
        k -= 1
    k = at + 1
    while k < len(blocks) and blocks[k][0] == "p" and _blank(xml[blocks[k][1]:blocks[k][2]]):
        spacers.append(k)
        k += 1
    following = xml[blocks[k][1]:blocks[k][2]] if k < len(blocks) and blocks[k][0] == "p" else None
    if following is None or "<w:framePr" in following or "<w:sectPr" in following or blocks[0][0] != "p" or "<w:framePr" in xml[blocks[0][1]:blocks[0][2]]:
        return xml
    if "<w:pageBreakBefore" not in following and 'w:type="page"' not in following:
        following = _in_ppr(following, "<w:pageBreakBefore/>")
        if following is None:
            return xml
    edits = [(blocks[0][2] - len("</w:p>"), blocks[0][2] - len("</w:p>"), moved), (blocks[0][1], blocks[0][1], framed), (start, end, "".join(ends)),
             (blocks[k][1], blocks[k][2], following)]
    edits += [(blocks[i][1], blocks[i][2], "") for i in spacers]
    for a, b, text in sorted(edits, reverse=True):
        xml = xml[:a] + text + xml[b:]
    return xml


def _local(name: str) -> str:
    return name.rsplit("}", 1)[-1]


def _detach(name: str, raw: bytes) -> bytes:
    """Buang relasi attachedTemplate (semua .rels) dan elemen w:attachedTemplate (settings.xml)."""
    if name.endswith(".rels"):
        return _RELATIONSHIP.sub(lambda m: b"" if re.search(rb"""\bType\s*=\s*["'][^"']*/attachedTemplate["']""", m[0]) else m[0], raw)
    return _ATTACHED_TAG.sub(b"", raw) if name == "word/settings.xml" else raw


def _instructions(root) -> str:
    """Teks instruksi field satu part, digabung (w:instrText terpecah) dengan pemisah di awal tiap field, plus semua atribut w:instr."""
    instructions = []
    for element in root.iter():
        tag = _local(element.tag)
        if tag == "fldChar":
            instructions.append(" ")
        elif tag in ("instrText", "delInstrText"):
            instructions.append(element.text or "")
        instructions += [f" {value} " for key, value in element.attrib.items() if _local(key) == "instr"]
    return "".join(instructions)


def _mail_merge(source: zipfile.ZipFile) -> bool:
    """Template Word mail merge: relasi mailMergeSource (sumber data Excel), <w:mailMerge>, recipientData, atau field MERGEFIELD."""
    for info in source.infolist():
        name = info.filename
        if name == "word/recipientData.xml":
            return True
        if not name.endswith((".xml", ".rels")):
            continue
        raw = source.read(info)
        if name.endswith(".rels") and re.search(rb"""/mailMergeSource["']""", raw):
            return True
        if name == "word/settings.xml" and re.search(rb"<w:mailMerge\b", raw):
            return True
        if name.endswith(".xml") and b"instr" in raw.lower():
            try:
                if _MERGEFIELD.search(_instructions(fromstring(raw, forbid_dtd=True))):
                    return True
            except (DefusedXmlException, ParseError, ValueError):
                pass   # XML rusak dilaporkan _check
    return False


# Makro VBA (bin + relasi) dan altChunk (dokumen/HTML lain yang disisipkan) tidak dibutuhkan surat; hyperlink luar tetap boleh (02 ARD).
MACRO_RELATIONS = ("/vbaProject", "/vbaProjectSignature", "/vbaData")
MACRO_MESSAGE = "Template memuat makro (VBA). Simpan ulang dari Word sebagai .docx biasa tanpa makro, lalu unggah lagi."
CHUNK_MESSAGE = "Template menyisipkan dokumen lain (altChunk). Hapus isi sisipannya, simpan ulang dari Word sebagai .docx, lalu unggah lagi."


def _check(name: str, raw: bytes) -> None:
    """Satu part XML: tanpa DTD/entitas, relasi luar hanya hyperlink, tanpa field penarik isi (kapital apa pun, terpecah di beberapa run)."""
    try:
        root = fromstring(raw, forbid_dtd=True)
    except (DefusedXmlException, ParseError, ValueError):
        raise SuratError(f"Template memuat XML yang tidak diizinkan atau rusak ({name}). Simpan ulang dari Word sebagai .docx, lalu unggah lagi.")
    if name.endswith(".rels"):
        for rel in root.iter():
            if _local(rel.tag) != "Relationship":
                continue
            target, kind = rel.get("Target", ""), rel.get("Type", "")
            external = rel.get("TargetMode", "Internal") != "Internal" or re.match(r"[a-z][a-z0-9+.-]*:", target, re.I)
            if kind.endswith(MACRO_RELATIONS):
                raise SuratError(MACRO_MESSAGE)
            if kind.endswith("/aFChunk"):
                raise SuratError(CHUNK_MESSAGE)
            if external and not kind.endswith("/hyperlink"):
                raise SuratError("Template memuat tautan ke gambar atau berkas di luar dokumen. Hapus tautannya (sisipkan gambar langsung), lalu unggah lagi.")
        return
    if any(_local(element.tag) == "altChunk" for element in root.iter()):
        raise SuratError(CHUNK_MESSAGE)
    if _FIELD.search(_instructions(root)):
        raise SuratError("Template memakai field INCLUDETEXT, INCLUDEPICTURE, atau LINK yang menarik isi dari luar. Hapus field itu, lalu unggah lagi.")


def _parts(content: bytes) -> zipfile.ZipFile:
    """Template .docx yang sudah dibersihkan (attachedTemplate) dan diperiksa: dipakai saat upload dan setiap kali surat dibuat,
    jadi template lama di database juga diperiksa sebelum sampai ke LibreOffice."""
    try:
        source = zipfile.ZipFile(BytesIO(content))
        source.getinfo("word/document.xml")
    except (zipfile.BadZipFile, KeyError):
        raise SuratError("File harus .docx Word yang tidak rusak.")
    if _mail_merge(source):   # sebelum pemeriksaan tautan luar: sumber data mail merge juga berupa relasi luar
        source.close()
        raise SuratError(MAIL_MERGE_MESSAGE)
    buffer = BytesIO()
    with source, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            lowered = info.filename.lower()
            if "vbaproject" in lowered or lowered == "word/vbadata.xml":
                raise SuratError(MACRO_MESSAGE)
            if lowered.startswith("word/afchunk"):
                raise SuratError(CHUNK_MESSAGE)
            raw = _detach(info.filename, source.read(info))
            if info.filename.endswith((".xml", ".rels")):
                _check(info.filename, raw)
            target.writestr(info, raw)
    return zipfile.ZipFile(buffer)


def fill(content: bytes, data: dict[str, str]) -> bytes:
    """Template .docx + nilai isian -> .docx terisi (badan, header, footer)."""
    source, buffer = _parts(content), BytesIO()
    with source, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
        rels = source.read("word/_rels/document.xml.rels").decode("utf-8") if "word/_rels/document.xml.rels" in source.namelist() else ""
        targets = {_attr(tag, "Id"): _attr(tag, "Target") or "" for tag in re.findall(r"<Relationship\b[^>]*>", rels)}
        for info in source.infolist():
            raw = source.read(info)
            if _PART.fullmatch(info.filename):
                # Dipotong per akhir paragraf: isian tidak pernah menyeberang paragraf.
                xml = "</w:p>".join(_fill_paragraph(chunk, data) for chunk in raw.decode("utf-8").split("</w:p>"))
                raw = (_pin_address(xml, targets) if info.filename == "word/document.xml" else xml).encode("utf-8")
            target.writestr(info, raw)
    return buffer.getvalue()


def scan(content: bytes) -> dict[str, list[str]]:
    """Isian yang dipakai template dan teks {..} lain (kemungkinan salah ketik)."""
    found = set()
    with _parts(content) as book:
        for name in book.namelist():
            if _PART.fullmatch(name):
                for chunk in book.read(name).decode("utf-8").split("</w:p>"):
                    found.update(_ANY.findall("".join(unescape(m[2]) for m in _TEXT.finditer(chunk))))
    return {"isian": [name for name in ISIAN if name in found], "tidak_dikenal": sorted(found - set(ISIAN))}


def sample(jenis: str) -> bytes:
    """Template CONTOH buatan aplikasi (bukan surat resmi) agar pemilik tahu cara menulis isian."""
    lines = [f"CONTOH TEMPLATE {NAMA[jenis].upper()} - BUKAN SURAT RESMI", "Nomor: {nomor}", "Bekasi, {tanggal_surat}",
             f"Hal: {HAL[jenis]}", "Kepada Yth. Pimpinan {nama_bu} (Kode {kode_bu})", "di Kota Bekasi",
             "Pemeriksaan dilaksanakan pada {hari_tanggal}" + (" pukul {waktu} WIB." if jenis == "riktor" else ".")]
    body = "".join(f"<w:p><w:r><w:t xml:space=\"preserve\">{escape(line)}</w:t></w:r></w:p>" for line in lines)
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as book:
        book.writestr("[Content_Types].xml",
                      '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                      '<Default Extension="xml" ContentType="application/xml"/>'
                      f'<Override PartName="/word/document.xml" ContentType="{DOCX}.main+xml"/></Types>')
        book.writestr("_rels/.rels",
                      '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                      '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
                      '</Relationships>')
        book.writestr("word/document.xml",
                      '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                      f"<w:body>{body}</w:body></w:document>")
    return buffer.getvalue()


def soffice() -> str | None:
    return shutil.which("soffice") or shutil.which("libreoffice")


# Satu proses LibreOffice memakan ratusan MB: permintaan PDF serentak antre di sini (menunggu paling lama WAIT detik, lalu 503).
SOFFICE_SLOTS, SOFFICE_WAIT = threading.BoundedSemaphore(2), 30


def to_pdf(documents: list[bytes]) -> list[bytes]:
    """Semua .docx diubah dalam satu panggilan LibreOffice; profil sementara agar permintaan serentak tidak saling mengunci."""
    program = soffice()
    if not program:
        raise SuratError("LibreOffice (soffice) belum terpasang di server; PDF tidak bisa dibuat.")
    if not SOFFICE_SLOTS.acquire(timeout=SOFFICE_WAIT):
        raise SuratBusy("Server sedang membuat PDF untuk permintaan lain. Coba lagi sebentar lagi.")
    try:
        return _convert(program, documents)
    finally:
        SOFFICE_SLOTS.release()


def _convert(program: str, documents: list[bytes]) -> list[bytes]:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        paths = [folder / f"{i}.docx" for i in range(len(documents))]
        for path, content in zip(paths, documents):
            path.write_bytes(content)
        try:
            subprocess.run([program, f"-env:UserInstallation={(folder / 'profil').as_uri()}", "--headless", "--convert-to", "pdf",
                            "--outdir", tmp, *map(str, paths)], capture_output=True, timeout=60 + 5 * len(documents), check=True)
            return [path.with_suffix(".pdf").read_bytes() for path in paths]
        except (subprocess.SubprocessError, OSError):
            raise SuratError("Gagal membuat PDF. Periksa template .docx.")


def bundle(files: list[tuple[str, bytes]]) -> bytes:
    """Zip berisi PDF; nama yang sama diberi akhiran (2), (3), ..."""
    buffer, used = BytesIO(), set()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as book:
        for name, content in files:
            unique, n = name, 1
            while unique in used:
                n += 1
                unique = f"{name[:-4]} ({n}).pdf"
            used.add(unique)
            book.writestr(unique, content)
    return buffer.getvalue()
