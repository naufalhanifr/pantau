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
from xml.etree.ElementTree import ParseError
from xml.sax.saxutils import escape

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring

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
            if external and not kind.endswith("/hyperlink"):
                raise SuratError("Template memuat tautan ke gambar atau berkas di luar dokumen. Hapus tautannya (sisipkan gambar langsung), lalu unggah lagi.")
        return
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
            raw = _detach(info.filename, source.read(info))
            if info.filename.endswith((".xml", ".rels")):
                _check(info.filename, raw)
            target.writestr(info, raw)
    return zipfile.ZipFile(buffer)


def fill(content: bytes, data: dict[str, str]) -> bytes:
    """Template .docx + nilai isian -> .docx terisi (badan, header, footer)."""
    source, buffer = _parts(content), BytesIO()
    with source, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            raw = source.read(info)
            if _PART.fullmatch(info.filename):
                # Dipotong per akhir paragraf: isian tidak pernah menyeberang paragraf.
                raw = "</w:p>".join(_fill_paragraph(chunk, data) for chunk in raw.decode("utf-8").split("</w:p>")).encode("utf-8")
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
