"""Surat Riktor/Riklap: isi template .docx (isian {nama}) lalu ubah ke PDF dengan LibreOffice."""
import re
import shutil
import subprocess
import tempfile
import zipfile
from datetime import date
from html import unescape
from io import BytesIO
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from ..config import MONTHS

AKTIVITAS = {"riktor": "kantor", "riklap": "lapangan"}
NAMA = {"riktor": "Riktor", "riklap": "Riklap"}
HAL = {"riktor": "Panggilan Pemeriksaan Kantor", "riklap": "Pemberitahuan Pemeriksaan Lapangan"}
ISIAN = ("nomor", "tanggal_surat", "kode_bu", "nama_bu", "hari_tanggal", "waktu", "batas_kirim")
HARI = ("Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu")
# Nomor surat = <urut>/V-03/<BBTT>; periode BBTT = bulan dan 2 digit tahun Tanggal surat.
NOMOR_SQL = "s.nomor_urut || '/V-03/' || s.periode"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

_TEXT = re.compile(r"(<w:t(?:\s[^>]*)?>)([^<]*)</w:t>")
_PLACEHOLDER = re.compile(r"\{(" + "|".join(ISIAN) + r")\}")
_ANY = re.compile(r"\{([^{}\s]{1,40})\}")
_PART = re.compile(r"word/(document|header\d*|footer\d*)\.xml")
# Tautan ke sumber luar (gambar, file, templat) dan field yang menarik isi dari luar dibuat LibreOffice saat mengubah ke PDF:
# template yang memuatnya ditolak, supaya PDF tidak bisa dipakai membaca file server atau alamat jaringan internal.
_EXTERNAL = re.compile(rb"<Relationship\b[^>]*TargetMode=[\"']External[\"'][^>]*>")
# Templat lampiran Word (attachedTemplate, mis. Normal.dotm atau templat kop kantor) ada di hampir semua surat dari templat:
# boleh diupload, tapi tautannya dibuang sebelum diberikan ke LibreOffice.
_ATTACHED = re.compile(rb"<Relationship\b[^>]*/attachedTemplate[\"'][^>]*>|<w:attachedTemplate\b[^>]*/>")
_FIELD = re.compile(rb"(?:<w:instrText[^>]*>|w:instr=\")[^<\"]*\b(?:INCLUDETEXT|INCLUDEPICTURE|LINK|DDE|DDEAUTO|IMPORT|AUTOTEXT)\b")


class SuratError(Exception):
    pass


def periode(tanggal_surat: date) -> str:
    return f"{tanggal_surat.month:02d}{tanggal_surat.year % 100:02d}"


def nomor(urut: int, tanggal_surat: date) -> str:
    return f"{urut}/V-03/{periode(tanggal_surat)}"


def tanggal(value: date) -> str:
    return f"{value.day:02d} {MONTHS[value.month - 1]} {value.year}"


def values(row: dict[str, Any]) -> dict[str, str]:
    """row: jenis, nomor_urut, tanggal_surat, batas_kirim, kode_bu, nama_bu, tanggal (pemeriksaan), jam_mulai, jam_selesai."""
    jam = row["jenis"] == "riktor" and row["jam_mulai"] and row["jam_selesai"]
    return {
        "nomor": nomor(row["nomor_urut"], row["tanggal_surat"]), "tanggal_surat": tanggal(row["tanggal_surat"]),
        "kode_bu": row["kode_bu"], "nama_bu": row["nama_bu"],
        "hari_tanggal": f"{HARI[row['tanggal'].weekday()]}, {tanggal(row['tanggal'])}",
        "waktu": f"{row['jam_mulai'].replace(':', '.')} - {row['jam_selesai'].replace(':', '.')}" if jam else "",
        "batas_kirim": tanggal(row["batas_kirim"]),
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


def _parts(content: bytes) -> zipfile.ZipFile:
    try:
        book = zipfile.ZipFile(BytesIO(content))
        book.getinfo("word/document.xml")
    except (zipfile.BadZipFile, KeyError):
        raise SuratError("File harus .docx Word yang tidak rusak.")
    for name in book.namelist():
        if name.endswith(".rels") and any(b"/hyperlink" not in link[0] and b"/attachedTemplate" not in link[0] for link in _EXTERNAL.finditer(book.read(name))):
            raise SuratError("Template memuat tautan ke gambar atau berkas di luar dokumen. Hapus tautannya (sisipkan gambar langsung), lalu unggah lagi.")
        if _PART.fullmatch(name) and _FIELD.search(book.read(name)):
            raise SuratError("Template memakai field INCLUDETEXT, INCLUDEPICTURE, atau LINK yang menarik isi dari luar. Hapus field itu, lalu unggah lagi.")
    return book


def fill(content: bytes, data: dict[str, str]) -> bytes:
    """Template .docx + nilai isian -> .docx terisi (badan, header, footer)."""
    source, buffer = _parts(content), BytesIO()
    with source, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            raw = source.read(info)
            if _PART.fullmatch(info.filename):
                # Dipotong per akhir paragraf: isian tidak pernah menyeberang paragraf.
                raw = "</w:p>".join(_fill_paragraph(chunk, data) for chunk in raw.decode("utf-8").split("</w:p>")).encode("utf-8")
            elif info.filename in ("word/settings.xml", "word/_rels/settings.xml.rels"):
                raw = _ATTACHED.sub(b"", raw)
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
             "Pemeriksaan dilaksanakan pada {hari_tanggal}" + (" pukul {waktu} WIB." if jenis == "riktor" else "."),
             "Dokumen dikirim paling lambat {batas_kirim}."]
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


def to_pdf(documents: list[bytes]) -> list[bytes]:
    """Semua .docx diubah dalam satu panggilan LibreOffice; profil sementara agar permintaan serentak tidak saling mengunci."""
    program = soffice()
    if not program:
        raise SuratError("LibreOffice (soffice) belum terpasang di server; PDF tidak bisa dibuat.")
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
