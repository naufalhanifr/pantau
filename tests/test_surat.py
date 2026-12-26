"""Surat Riktor/Riklap: isian .docx, nomor per bulan, riwayat, batalkan, hak. Jalankan: .venv/bin/python -m tests.test_surat
Data karangan, template CONTOH buatan tes. PDF sungguhan hanya dicek bila LibreOffice (soffice) terpasang."""
from tests import pg  # noqa: F401  (database uji, sebelum backend)

import os
import re
import zipfile
from datetime import date
from io import BytesIO
from xml.sax.saxutils import escape

os.environ.setdefault("PANTAU_SECRET_KEY", "kunci-uji")

from defusedxml.ElementTree import fromstring
from fastapi.testclient import TestClient

from backend.auth import hash_password
from backend.db import connect, init_db
from backend.main import app
from backend.services import surat

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def docx(body: str, header: str = "") -> bytes:
    """Template uji: isian sengaja dipecah di beberapa run seperti hasil Word."""
    out = BytesIO()
    with zipfile.ZipFile(BytesIO(surat.sample("riktor"))) as source, zipfile.ZipFile(out, "w") as target:
        for info in source.infolist():
            raw = source.read(info)
            if info.filename == "word/document.xml":
                raw = f"<w:document {W}><w:body>{body}</w:body></w:document>".encode()
            target.writestr(info, raw)
        target.writestr("word/header1.xml", f"<w:hdr {W}><w:p>{header}</w:p></w:hdr>")
    return out.getvalue()


def text(content: bytes, part: str = "word/document.xml") -> str:
    with zipfile.ZipFile(BytesIO(content)) as book:
        return book.read(part).decode()


# Isian terpecah run, di badan dan header; nilai di-escape; teks lain dan format run tetap.
template = docx('<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>Nomor: {no</w:t></w:r><w:r><w:t>mor</w:t></w:r><w:r><w:t xml:space="preserve">} tgl </w:t></w:r>'
                '<w:r><w:tab/><w:t>{tanggal_surat}</w:t></w:r></w:p><w:p><w:r><w:t>{nama_bu} {waktu}{salah}</w:t></w:r></w:p>',
                header="<w:r><w:t>{kode_</w:t></w:r><w:r><w:t>bu}</w:t></w:r>")
row = {"jenis": "riktor", "nomor_urut": 12, "tanggal_surat": date(2026, 1, 5), "kode_bu": "00000001",
       "nama_bu": "PT A & B <C>", "tanggal": date(2026, 1, 14), "jam_mulai": "10:00", "jam_selesai": "12:00"}
values = surat.values(row)
assert values["hari_tanggal"] == "Rabu, 14 Januari 2026" and values["waktu"] == "10.00 - 12.00" and values["nomor"] == "12/V-03/0126", values
assert surat.values({**row, "jenis": "riklap"})["waktu"] == ""
# {batas_kirim} sudah dihapus: bukan isian lagi, tapi template tersimpan yang masih memuatnya (juga terpecah run) terisi kosong, bukan teks mentah.
old = docx('<w:p><w:r><w:t>Batas {batas_</w:t></w:r><w:r><w:t>kirim} untuk {nama_bu}</w:t></w:r></w:p>')
assert "batas_kirim" not in surat.ISIAN and surat.values(row)["batas_kirim"] == "" and surat.scan(old) == {"isian": ["nama_bu"], "tidak_dikenal": ["batas_kirim"]}
assert re.sub(r"<[^>]+>", "", text(surat.fill(old, values))) == "Batas  untuk PT A &amp; B &lt;C&gt;"
assert "waktu" not in surat.scan(surat.sample("riklap"))["isian"] and "pukul {waktu} WIB" in text(surat.sample("riktor"))   # Riklap tanpa jam
filled = surat.fill(template, values)
body = text(filled)
assert '<w:rPr><w:b/></w:rPr><w:t xml:space="preserve">Nomor: 12/V-03/0126</w:t>' in body, body
assert "<w:tab/>" in body and "05 Januari 2026" in body and "PT A &amp; B &lt;C&gt; 10.00 - 12.00{salah}" in body, body
assert "00000001" in text(filled, "word/header1.xml")
# Template dengan tautan luar (gambar/berkas) atau field penarik isi ditolak; hyperlink biasa boleh.
rels = lambda link, target: (f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r9" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/{link}" '
                             f'Target="{target}" TargetMode="External"/></Relationships>')


def with_part(content: bytes, name: str, data: str) -> bytes:
    out = BytesIO()
    with zipfile.ZipFile(BytesIO(content)) as source, zipfile.ZipFile(out, "w") as target:
        for info in source.infolist():
            target.writestr(info, source.read(info))
        target.writestr(name, data)
    return out.getvalue()


def rejected(content: bytes) -> bool:
    try:
        surat.scan(content)
    except surat.SuratError:
        return True
    return False


external = with_part(template, "word/_rels/document.xml.rels", rels("image", "file:///etc/hostname"))
included = docx('<w:p><w:r><w:instrText xml:space="preserve"> INCLUDETEXT "file:///etc/hostname" </w:instrText></w:r></w:p>')
assert rejected(external) and rejected(included) and not rejected(with_part(template, "word/_rels/document.xml.rels", rels("hyperlink", "https://contoh.id")))
# Makro VBA (bin atau relasinya) dan altChunk ditolak; hyperlink luar tetap boleh.
RELS = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r8" Type="{}" Target="{}"/></Relationships>'
macro_bin = with_part(template, "word/vbaProject.bin", "bukan vba sungguhan")
macro_rel = with_part(template, "word/_rels/document.xml.rels", RELS.format("http://schemas.microsoft.com/office/2006/relationships/vbaProject", "vbaProject.bin"))
macro_sig = with_part(template, "word/_rels/document.xml.rels", RELS.format("http://schemas.microsoft.com/office/2006/relationships/vbaProjectSignature", "vbaProjectSignature.bin"))
chunk_rel = with_part(template, "word/_rels/document.xml.rels", RELS.format("http://schemas.openxmlformats.org/officeDocument/2006/relationships/aFChunk", "afchunk.html"))
chunk_part = with_part(template, "word/afchunk.html", "<html><body>x</body></html>")
chunk_tag = docx('<w:altChunk r:id="rId9" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/>')
for blocked in (macro_bin, macro_rel, macro_sig, chunk_rel, chunk_part, chunk_tag):
    assert rejected(blocked)
for message, content in (("makro", macro_bin), ("makro", macro_rel), ("altChunk", chunk_tag), ("altChunk", chunk_rel)):
    try:
        surat.scan(content)
    except surat.SuratError as error:
        assert message in str(error), str(error)
assert not rejected(template) and not rejected(with_part(template, "word/_rels/document.xml.rels", rels("hyperlink", "https://contoh.id")))
# Surat dari templat kantor (attachedTemplate) boleh diupload; tautannya dibuang sebelum ke LibreOffice.
attached = with_part(with_part(template, "word/_rels/settings.xml.rels", rels("attachedTemplate", "file:///C:/Templates/Kop.dotm")),
                     "word/settings.xml", '<w:settings xmlns:w="x"><w:attachedTemplate r:id="r9"/></w:settings>')
assert not rejected(attached) and "attachedTemplate" not in text(surat.fill(attached, values), "word/_rels/settings.xml.rels")
assert "attachedTemplate" not in text(surat.fill(attached, values), "word/settings.xml")
# SSRF (temuan SE): tiap jalan pintas ke sumber luar ditolak saat upload (scan) maupun saat membuat surat (fill).
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
rel_doc = lambda *items: with_part(template, "word/_rels/document.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                                   + "".join(f"<Relationship {item}/>" for item in items) + "</Relationships>")
part = lambda name, body: with_part(template, name, f"<w:root {W}>{body}</w:root>")
bypass = {
    "hyperlink di target": rel_doc(f'Id="r1" Type="{R}/image" Target="http://127.0.0.1:8020/api/health?x=/hyperlink" TargetMode="External"'),
    "attachedTemplate di atribut lain": rel_doc(f'Id="x/attachedTemplate" Type="{R}/image" Target="http://127.0.0.1/a" TargetMode="External"'),
    "TargetMode huruf kecil": rel_doc(f'Id="r1" Type="{R}/image" Target="http://127.0.0.1/a" TargetMode="external"'),
    "target internal berskema": rel_doc(f'Id="r1" Type="{R}/image" Target="file:///etc/hostname"'),
    "includetext huruf kecil": docx('<w:p><w:r><w:instrText> includetext "file:///etc/hostname" </w:instrText></w:r></w:p>'),
    "INCLUDETEXT terpecah": docx('<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText> INCLUDE</w:instrText></w:r>'
                                '<w:r><w:instrText>TEXT "http://127.0.0.1/" </w:instrText></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'),
    "fldSimple kutip tunggal": docx("<w:p><w:fldSimple w:instr=' INCLUDEPICTURE \"http://127.0.0.1/a.png\" '/></w:p>"),
    "field di footnotes.xml": part("word/footnotes.xml", '<w:p><w:r><w:instrText> INCLUDETEXT "file:///etc/hostname" </w:instrText></w:r></w:p>'),
    "link huruf kecil": docx('<w:p><w:r><w:instrText> link Excel.Sheet "C:\\a.xlsx" </w:instrText></w:r></w:p>'),
    "DOCTYPE/XXE": with_part(template, "word/document.xml", f'<!DOCTYPE d [<!ENTITY x SYSTEM "file:///etc/hostname">]><w:document {W}><w:body><w:p><w:r><w:t>&x;</w:t></w:r></w:p></w:body></w:document>'),
}
for case, content in bypass.items():
    assert rejected(content), case
    try:
        surat.fill(content, values)
        raise AssertionError(case)
    except surat.SuratError:
        pass
# Mail merge Word (fixture sintetis, bukan file pemilik): pesan khusus, bukan "tautan ke gambar", baik saat upload (scan) maupun surat dibuat (fill).
merge_rel = with_part(template, "word/_rels/settings.xml.rels", rels("mailMergeSource", "file:///C:/Data/Sumber%20Data.xlsx"))
merge_field = lambda code: docx(f'<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText>{code}</w:instrText></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>')
merges = {
    "relasi mailMergeSource + MERGEFIELD": with_part(with_part(merge_rel, "word/document.xml", f'<w:document {W}><w:body><w:p><w:fldSimple w:instr=" MERGEFIELD «nama_bu» "/></w:p></w:body></w:document>'),
                                                   "word/settings.xml", f'<w:settings {W}><w:mailMerge><w:mainDocumentType w:val="formLetters"/></w:mailMerge></w:settings>'),
    "hanya relasi mailMergeSource": merge_rel,
    "hanya w:mailMerge": with_part(template, "word/settings.xml", f'<w:settings {W}><w:mailMerge/></w:settings>'),
    "hanya recipientData": with_part(template, "word/recipientData.xml", f"<w:recipients {W}/>"),
    "MERGEFIELD huruf kecil": merge_field(" mergefield nama_bu "),
    "MERGEFIELD terpecah": docx('<w:p><w:r><w:instrText> MERGE</w:instrText></w:r><w:r><w:instrText>FIELD nama_bu </w:instrText></w:r></w:p>'),
    "MERGEFIELD di header": docx("<w:p/>", header='<w:fldSimple w:instr=" MERGEFIELD nomor "/>'),
}
for case, content in merges.items():
    for call in (surat.scan, lambda c: surat.fill(c, values)):
        try:
            call(content)
            raise AssertionError(case)
        except surat.SuratError as error:
            assert str(error) == surat.MAIL_MERGE_MESSAGE and str(error).startswith("Template masih memakai mail merge Word (sumber data Excel)."), (case, error)
# Tanpa mail merge, relasi luar lain tetap memakai pesan tautan luar (cek mail merge tidak menelan yang lain).
try:
    surat.scan(external)
except surat.SuratError as error:
    assert "tautan ke gambar" in str(error)
# Word normal tetap lolos: hyperlink, gambar tersemat, header/footer dengan field PAGE, HYPERLINK sebagai field.
normal = with_part(rel_doc(f'Id="r1" Type="{R}/hyperlink" Target="https://bpjs-kesehatan.go.id" TargetMode="External"',
                           f'Id="r2" Type="{R}/image" Target="media/image1.png"', f'Id="r3" Type="{R}/footer" Target="footer1.xml"'),
                   "word/footer1.xml", f'<w:ftr {W}><w:p><w:fldSimple w:instr=" PAGE "/><w:r><w:instrText> HYPERLINK "https://a" </w:instrText></w:r></w:p></w:ftr>')
assert not rejected(normal) and surat.fill(normal, values)
assert surat.scan(template) == {"isian": ["nomor", "tanggal_surat", "kode_bu", "nama_bu", "waktu"], "tidak_dikenal": ["salah"]}
assert surat.file_name({**row, "nama_bu": 'PT "X"/Y'}) == "12. Panggilan Pemeriksaan Kantor_PT  X  Y.pdf"

if surat.soffice():   # PDF sungguhan dari template CONTOH
    assert surat.to_pdf([surat.fill(surat.sample("riklap"), values)])[0].startswith(b"%PDF")
else:
    print("soffice tidak ada: uji PDF sungguhan dilewati")


def make_user(username, jenis="pegawai", hak=(), kode_bu=None):
    with connect() as conn:
        conn.execute("INSERT INTO users (username, jenis, hak, password_hash, must_change_password, kode_bu) VALUES (%s, %s, %s, %s, FALSE, %s)",
                     (username, jenis, list(hak), hash_password("sandi-uji-1"), kode_bu))


init_db()
make_user("root", "superadmin")
make_user("pembuat", hak=["surat:lihat", "surat:tambah"])
make_user("pelihat", hak=["surat:lihat"])
make_user("bu", "bu", kode_bu="00000001")
with connect() as conn:
    ids = [conn.execute("INSERT INTO aktivitas (jenis, kode_bu, nama_bu, tanggal, jam_mulai, jam_selesai) VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                        values).fetchone()["id"] for values in (
        ("kantor", "00000001", "PT SATU", date(2026, 1, 14), "10:00", "12:00"),
        ("kantor", "00000002", "PT DUA", date(2026, 1, 15), "09:00", "09:30"),
        ("lapangan", "00000003", "PT TIGA", date(2026, 1, 14), None, None),
        ("kantor", "00000004", "PT EMPAT", date(2026, 3, 1), "13:00", "14:00"),
    )]
satu, dua, tiga, empat = ids

real_pdf = surat.to_pdf
surat.to_pdf = lambda documents: [b"%PDF-palsu " + text(d).encode() for d in documents]   # tanpa LibreOffice: isi docx sebagai "PDF"

with TestClient(app) as client:
    def login(username):
        token = client.post("/api/auth/login", json={"username": username, "password": "sandi-uji-1"}).json()["token"]
        return {"Authorization": f"Bearer {token}"}

    root, pembuat, pelihat, bu = login("root"), login("pembuat"), login("pelihat"), login("bu")
    buat = lambda items, headers=root, **extra: client.post("/api/surat", headers=headers, json={
        "jenis": "riktor", "tanggal_surat": "2026-01-05",
        "items": [{"aktivitas_id": i, "nomor_urut": n} for i, n in items], **extra})

    # Template: belum ada -> "Template belum ada", unduh = CONTOH; upload butuh surat.ubah; akun BU tidak punya menu surat.
    assert client.get("/api/surat/template?jenis=riktor", headers=pelihat).json()["ada"] is False
    assert client.get("/api/surat/template?jenis=riktor", headers=bu).status_code == 403
    assert buat([(satu, 1)]).json()["detail"] == "Template Riktor belum ada."
    sample = client.get("/api/admin/surat/template/file?jenis=riktor", headers=root)
    assert "CONTOH" in sample.headers["content-disposition"] and "BUKAN SURAT RESMI" in text(sample.content)
    assert client.get("/api/admin/surat/template/file?jenis=riktor", headers=pelihat).status_code == 403
    upload = lambda content, headers=root, name="Riktor.docx": client.put("/api/admin/surat/template?jenis=riktor", headers=headers,
                                                                        files={"file": (name, content, surat.DOCX)})
    assert upload(template, pembuat).status_code == 403
    assert upload(b"bukan zip").status_code == 422 and upload(template, name="r.pdf").status_code == 422 and upload(external).status_code == 422
    for case, content in merges.items():
        response = upload(content)
        assert response.status_code == 422 and response.json()["detail"] == surat.MAIL_MERGE_MESSAGE, (case, response.text)
    saved = upload(template).json()
    assert saved["tidak_dikenal"] == ["salah"] and "nomor" in saved["isian"], saved
    assert client.get("/api/surat/template?jenis=riktor", headers=pelihat).json()["nama_file"] == "Riktor.docx"
    assert client.get("/api/admin/surat/template/file?jenis=riktor", headers=root).content == template

    # Tanpa LibreOffice: 503 dan tidak ada surat tersimpan.
    surat.to_pdf, fake_pdf, soffice = real_pdf, surat.to_pdf, surat.soffice
    surat.soffice = lambda: None
    assert buat([(satu, 1)]).status_code == 503
    surat.to_pdf, surat.soffice = fake_pdf, soffice
    assert client.get("/api/surat/riwayat", headers=pelihat).json()["rows"] == []

    # Kandidat: aktivitas kantor di rentang tanggal; pratinjau (cek) tidak menyimpan.
    kandidat = lambda: client.get("/api/surat/kandidat?jenis=riktor&dari=2026-01-01&sampai=2026-01-31", headers=pembuat).json()["rows"]
    assert [r["aktivitas_id"] for r in kandidat()] == [satu, dua]
    assert client.get("/api/surat/kandidat?jenis=riktor&dari=2026-01-01&sampai=2026-01-31", headers=pelihat).status_code == 403
    cek = buat([(satu, 12), (dua, 13)], pembuat, cek=True).json()["items"]
    assert [(c["nama_bu"], c["nomor"], c["nama_file"]) for c in cek] == [
        ("PT SATU", "12/V-03/0126", "12. Panggilan Pemeriksaan Kantor_PT SATU.pdf"), ("PT DUA", "13/V-03/0126", "13. Panggilan Pemeriksaan Kantor_PT DUA.pdf")]
    assert all(r["surat"] is None for r in kandidat())
    # Validasi: aktivitas bukan kantor dan nomor ganda di permintaan (nomor di luar 1–9999 ditolak lebih dulu per kolom, di bawah).
    bad = buat([(tiga, 1), (satu, 2), (dua, 2)]).json()["detail"]
    assert any("bukan Panggilan" in e for e in bad) and any("2/V-03/0126 sudah dipakai" in e for e in bad), bad
    assert "tahun 2000" in buat([(satu, 1)], tanggal_surat="1900-01-05").json()["detail"][0]
    # Klien lama masih mengirim batas_kirim (bahkan nilai rusak): diabaikan, bukan 422.
    assert buat([(satu, 1)], cek=True, batas_kirim="2026-01-20").status_code == 200 and buat([(satu, 1)], cek=True, batas_kirim="bukan tanggal").status_code == 200
    for n in (0, -1, 10000, 2**31, 2**70):   # nomor di luar 1–9999: 422 per kolom (dulu 500 di query), bukan 500
        refused = buat([(satu, n)])
        assert refused.status_code == 422 and refused.json()["detail"] == [{"loc": ["body", "items", 0, "nomor_urut"], "msg": "Minimal 1." if n < 1 else "Maksimal 9999."}], (n, refused.text)
    assert buat([(2**70, 1)]).status_code == 422 and buat([(0, 1)], cek=True).status_code == 422   # id aktivitas di luar bigint: 422, bukan 500

    # Buat 2 surat -> zip berisi PDF per BU; 1 surat -> PDF.
    made = buat([(satu, 12), (dua, 13)], pembuat)
    assert made.headers["content-type"] == "application/zip" and "Surat%20Riktor%2005%20Januari%202026.zip" in made.headers["content-disposition"]
    with zipfile.ZipFile(BytesIO(made.content)) as book:
        assert book.namelist() == ["12. Panggilan Pemeriksaan Kantor_PT SATU.pdf", "13. Panggilan Pemeriksaan Kantor_PT DUA.pdf"]
        assert "Nomor: 12/V-03/0126" in book.read(book.namelist()[0]).decode()
    # Nomor yang sama di bulan yang sama ditolak (Riktor dan Riklap berbagi urutan); bulan lain boleh.
    client.put("/api/admin/surat/template?jenis=riklap", headers=root, files={"file": ("Riklap.docx", surat.sample("riklap"), surat.DOCX)})
    riklap = client.post("/api/surat", headers=root, json={"jenis": "riklap", "tanggal_surat": "2026-01-31",
                                                          "items": [{"aktivitas_id": tiga, "nomor_urut": 12}]})
    assert riklap.status_code == 422 and "12/V-03/0126 sudah dipakai" in riklap.json()["detail"][0], riklap.text
    one = buat([(empat, 12)], tanggal_surat="2026-02-02")
    assert one.headers["content-type"] == "application/pdf" and "12/V-03/0226" in one.text
    # Aktivitas yang suratnya aktif tidak bisa dipilih lagi dan tidak bisa dihapus.
    assert "sudah punya surat aktif 12/V-03/0126" in buat([(satu, 20)]).json()["detail"][0]
    assert [r["surat"]["nomor"] for r in kandidat()] == ["12/V-03/0126", "13/V-03/0126"]
    rincian = client.get("/api/aktivitas/rincian?jenis=kantor&kode_bu=00000001&tahun=2026", headers=root).json()["rows"]
    assert rincian[0]["surat"]["nomor"] == "12/V-03/0126" and rincian[0]["surat"]["tanggal_surat"] == "2026-01-05", rincian
    assert "Batalkan dulu surat 12/V-03/0126" in client.delete(f"/api/aktivitas/{satu}", headers=root).json()["detail"]

    # Riwayat: terbaru dulu, filter jenis dan tanggal dibuat; unduh ulang memakai data aktivitas terbaru.
    history = client.get("/api/surat/riwayat?jenis=riktor", headers=pelihat).json()["rows"]
    assert [(r["nomor"], r["nama_bu"], r["status"], r["dibuat_oleh"]) for r in history] == [
        ("12/V-03/0226", "PT EMPAT", "aktif", "root"), ("13/V-03/0126", "PT DUA", "aktif", "pembuat"), ("12/V-03/0126", "PT SATU", "aktif", "pembuat")]
    assert history[2]["tanggal_pemeriksaan"] == "2026-01-14"
    assert set(history[0]) == {"id", "dibuat_at", "nomor", "kode_bu", "nama_bu", "tanggal_pemeriksaan", "dibuat_oleh", "status", "dibatalkan_oleh", "dibatalkan_at"}
    assert client.get("/api/surat/riwayat?dari=2000-01-01&sampai=2000-12-31", headers=pelihat).json()["rows"] == []
    first, second = history[2]["id"], history[1]["id"]
    with connect() as conn:
        conn.execute("UPDATE aktivitas SET jam_mulai = '14:00', jam_selesai = '15:30' WHERE id = %s", (satu,))
    again = client.get(f"/api/surat/{first}/unduh", headers=pelihat)
    assert again.headers["content-type"] == "application/pdf" and "Nomor: 12/V-03/0126" in again.text and "14.00 - 15.30" in again.text
    many = client.post("/api/surat/unduh", headers=pelihat, json={"ids": [first, second]})
    assert len(zipfile.ZipFile(BytesIO(many.content)).namelist()) == 2

    # Batalkan: hak hapus; nomor lepas dan boleh dipakai lagi; riwayat tetap, status Dibatalkan, tidak bisa diunduh.
    assert client.post(f"/api/surat/{first}/batalkan", headers=pembuat).status_code == 403
    assert client.post(f"/api/surat/{first}/batalkan", headers=root).json() == {"ok": True}
    assert client.post(f"/api/surat/{first}/batalkan", headers=root).status_code == 422
    cancelled = [r for r in client.get("/api/surat/riwayat", headers=pelihat).json()["rows"] if r["id"] == first][0]
    assert (cancelled["status"], cancelled["dibatalkan_oleh"]) == ("dibatalkan", "root")
    assert client.get(f"/api/surat/{first}/unduh", headers=pelihat).status_code == 422
    assert client.post("/api/surat/unduh", headers=pelihat, json={"ids": [first, second]}).status_code == 422
    assert kandidat()[0]["surat"] is None
    assert buat([(satu, 12)]).status_code == 200   # nomor 12 Januari dipakai lagi
    assert client.get("/api/surat/999/unduh", headers=pelihat).status_code == 404

# Blok alamat Riklap/Riktor (gambar EMF + baris "Kantor Cabang") ikut alur badan; di salinan dikunci ke dasar halaman 1 di atas pita.
NS = (f'{W} xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')
SECT = '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="708" w:footer="708" w:gutter="0"/></w:sectPr>'


def shape(rid="rId11", wrap="<wp:wrapNone/>", pos_v="135890"):
    return ('<w:drawing><wp:anchor behindDoc="1" allowOverlap="1"><wp:simplePos x="0" y="0"/><wp:positionH relativeFrom="column"><wp:posOffset>-69850</wp:posOffset></wp:positionH>'
            f'<wp:positionV relativeFrom="paragraph"><wp:posOffset>{pos_v}</wp:posOffset></wp:positionV><wp:extent cx="5431155" cy="970280"/>{wrap}'
            f'<a:graphic><a:graphicData><pic:pic><pic:blipFill><a:blip r:embed="{rid}"/></pic:blipFill></pic:pic></a:graphicData></a:graphic></wp:anchor></w:drawing>')


def para(content="", ppr=""):
    return f"<w:p>{'<w:pPr>' + ppr + '</w:pPr>' if ppr else ''}{content}</w:p>"


def run(content):
    return f"<w:r>{content}</w:r>"


def letter(image="media/image2.emf", rid="rId11", wrap="<wp:wrapNone/>", after=None, sect=SECT, pos_v="135890", between=""):
    """Surat sintetis: latar halaman di paragraf pertama, badan, TTD, spasi kosong, blok alamat, spasi, lalu paragraf Lampiran."""
    after = para(run("<w:t>Lampiran nomor : {nomor}</w:t>"), '<w:pStyle w:val="TableParagraph"/><w:spacing w:before="117"/>') if after is None else after
    body = (f'<w:document {NS}><w:body>' + para(run(shape("rId8", pos_v="0")) + run("<w:t>Kepada {nama_bu}</w:t>")) + para(run("<w:t>isi surat</w:t>"))
            + para(run("<w:t>RW/nr/PP.01.02</w:t>")) + para() + para('<w:bookmarkStart w:id="3" w:name="x"/>', "<w:tabs/>")
            + between + para() + para(run(shape(rid, wrap, pos_v)) + run("<w:t>Kantor Cabang Bekasi</w:t>") + '<w:bookmarkEnd w:id="3"/>', '<w:tabs><w:tab w:val="center" w:pos="4906"/></w:tabs><w:jc w:val="both"/>')
            + para() + para(run("<w:tab/>"), "<w:tabs/>") + after + sect + "</w:body></w:document>")
    out = BytesIO()
    with zipfile.ZipFile(BytesIO(surat.sample("riktor"))) as source, zipfile.ZipFile(out, "w") as target:
        for info in source.infolist():
            target.writestr(info, body.encode() if info.filename == "word/document.xml" else source.read(info))
        target.writestr("word/_rels/document.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                        '<Relationship Id="rId8" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image1.jpeg"/>'
                        f'<Relationship Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="{image}" Id="rId11"/></Relationships>')
    return out.getvalue()


def pinned(name):
    return text(surat.fill(letter(), {**values, "nama_bu": name}))


short, long_ = pinned("PT A"), pinned("PT " + "Panjang " * 13)
body = short
# Gambar pindah ke paragraf pertama, relatif halaman: dasar gambar 27 pt dari tepi bawah A4, sejajar tepi kiri teks (kiri 1440 twip + offset lama).
bottom = 16838 * 635 - 27 * 12700
assert f'<wp:positionV relativeFrom="page"><wp:posOffset>{bottom - 970280}</wp:posOffset></wp:positionV>' in body, body
assert f'<wp:positionH relativeFrom="page"><wp:posOffset>{1440 * 635 - 69850}</wp:posOffset></wp:positionH>' in body
assert body.index("Kepada PT A") < body.index('r:embed="rId11"') < body.index("isi surat"), "gambar di paragraf pertama"
assert body.find("<w:drawing>", body.index("isi surat")) == -1 and body.count("<wp:anchor ") == 2
# Baris "Kantor Cabang" jadi frame: x kiri teks, lebar teks, y = puncak gambar - 135890 EMU, tinggi sampai dasar gambar; isi tidak berubah.
frame = f'<w:framePr w:w="9026" w:h="{round((970280 + 135890) / 635)}" w:hRule="exact" w:wrap="around" w:vAnchor="page" w:hAnchor="page" w:x="1440" w:y="{round((bottom - 970280 - 135890) / 635)}"/>'
assert f"<w:pPr>{frame}<w:tabs>" in body and "Kantor Cabang Bekasi" in body and "RW/nr/PP.01.02" in body, body
# Frame menempel ke paragraf sesudahnya: harus tepat di atas paragraf pertama (halaman 1), bukan di dasar alur sebelum paragraf Lampiran; bookmarkEnd tetap di tempat lama.
assert body.index(frame) < body.index("Kepada PT A") < body.index("isi surat") < body.index("RW/nr/PP.01.02") < body.index("<w:bookmarkEnd") < body.index("pageBreakBefore"), body
assert body.index("<w:bookmarkStart") < body.index("<w:bookmarkEnd") and body.count("<w:bookmarkEnd") == 1 and "<w:bookmarkEnd" not in body[body.index(frame):body.index("Kepada PT A")]
# Spasi kosong di depan & belakang blok hilang (yang berisi bookmark atau teks tetap); paragraf Lampiran mulai halaman baru.
assert body.count("</w:p>") == 10 - 3, body.count("</w:p>")
assert '<w:pPr><w:pStyle w:val="TableParagraph"/><w:pageBreakBefore/><w:spacing w:before="117"/></w:pPr>' in body and 'w:id="3"' in body
# Posisi tidak bergantung panjang nama BU; XML tetap sah.
assert re.sub(r"Kepada [^<]*", "", long_) == re.sub(r"Kepada [^<]*", "", short)
fromstring(short.encode())
# Sudah ada page break (pageBreakBefore atau br page): tidak ditambah lagi.
assert text(surat.fill(letter(after=para(run("<w:t>L</w:t>"), "<w:pageBreakBefore/>")), values)).count("pageBreakBefore") == 1
assert text(surat.fill(letter(after=para(run('<w:br w:type="page"/><w:t>L</w:t>'))), values)).count("pageBreakBefore") == 0
# Struktur tidak dikenali: tidak ada yang diubah (hanya isian yang terisi).
for odd in (with_part(letter(), "word/document.xml", text(letter()).replace('<w:bookmarkEnd w:id="3"/>', '<w:bookmarkStart w:id="4" w:name="z"/>')), letter(image="media/image2.png"), letter(wrap='<wp:wrapSquare wrapText="bothSides"/>'), letter(pos_v="-5"), letter(sect=SECT + SECT),
            letter(after="<w:tbl><w:tr><w:tc><w:p/></w:tc></w:tr></w:tbl>"), letter(after=""), letter(rid="rId99"),
            letter(after=para(run("<w:t>L</w:t>"), "<w:framePr/>"))):
    original = text(odd)
    assert text(surat.fill(odd, values)).replace(' xml:space="preserve"', "") == original.replace("{nama_bu}", escape(values["nama_bu"])).replace("{nomor}", values["nomor"]), original[-600:]

# LibreOffice dibatasi dua proses sekaligus; yang menunggu terlalu lama mendapat SuratBusy (router: 503).
import threading
import time

running, peak, lock = 0, 0, threading.Lock()


def slow_convert(program, documents):
    global running, peak
    with lock:
        running += 1
        peak = max(peak, running)
    time.sleep(0.3)
    with lock:
        running -= 1
    return [b"%PDF" for _ in documents]


real_convert, real_soffice = surat._convert, surat.soffice
surat._convert, surat.soffice = slow_convert, lambda: "/bin/true"
try:
    outcomes = []
    pool = [threading.Thread(target=lambda: outcomes.append(real_pdf([b"x"]))) for _ in range(6)]
    [t.start() for t in pool]
    [t.join() for t in pool]
    assert len(outcomes) == 6 and peak == 2, peak   # semua selesai, tidak pernah lebih dari dua bersamaan
    slots, wait = surat.SOFFICE_SLOTS, surat.SOFFICE_WAIT
    surat.SOFFICE_SLOTS, surat.SOFFICE_WAIT = threading.BoundedSemaphore(0), 0.1   # semua slot terpakai
    try:
        real_pdf([b"x"])
        raise AssertionError("harus SuratBusy")
    except surat.SuratBusy as error:
        assert "Coba lagi" in str(error)
    finally:
        surat.SOFFICE_SLOTS, surat.SOFFICE_WAIT = slots, wait
finally:
    surat._convert, surat.soffice = real_convert, real_soffice

print("ok")
