"""Surat Riktor/Riklap: isian .docx, nomor per bulan, riwayat, batalkan, hak. Jalankan: .venv/bin/python -m tests.test_surat
Data karangan, template CONTOH buatan tes. PDF sungguhan hanya dicek bila LibreOffice (soffice) terpasang."""
from tests import pg  # noqa: F401  (database uji, sebelum backend)

import os
import zipfile
from datetime import date
from io import BytesIO

os.environ.setdefault("PANTAU_SECRET_KEY", "kunci-uji")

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
row = {"jenis": "riktor", "nomor_urut": 12, "tanggal_surat": date(2026, 1, 5), "batas_kirim": date(2026, 1, 20), "kode_bu": "00000001",
       "nama_bu": "PT A & B <C>", "tanggal": date(2026, 1, 14), "jam_mulai": "10:00", "jam_selesai": "12:00"}
values = surat.values(row)
assert values["hari_tanggal"] == "Rabu, 14 Januari 2026" and values["waktu"] == "10.00 - 12.00" and values["nomor"] == "12/V-03/0126", values
assert surat.values({**row, "jenis": "riklap"})["waktu"] == ""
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
        "jenis": "riktor", "tanggal_surat": "2026-01-05", "batas_kirim": "2026-01-20",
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
    # Validasi: aktivitas bukan kantor, nomor ganda di permintaan, nomor < 1.
    bad = buat([(tiga, 1), (satu, 2), (dua, 2), (empat, 0)]).json()["detail"]
    assert any("bukan Panggilan" in e for e in bad) and any("2/V-03/0126 sudah dipakai" in e for e in bad) and any("bilangan bulat" in e for e in bad), bad
    assert "tahun 2000" in buat([(satu, 1)], tanggal_surat="1900-01-05", batas_kirim="1900-01-20").json()["detail"][0]
    assert "tahun 2000" in buat([(satu, 1)], batas_kirim="2101-01-01").json()["detail"][0]
    assert "sebelum Tanggal surat" in buat([(satu, 1)], batas_kirim="2026-01-04").json()["detail"][0]
    assert all(any("1–9999" in e for e in buat([(satu, n)]).json()["detail"]) for n in (10000, 2**31, 2**70))   # dulu 500 di query

    # Buat 2 surat -> zip berisi PDF per BU; 1 surat -> PDF.
    made = buat([(satu, 12), (dua, 13)], pembuat)
    assert made.headers["content-type"] == "application/zip" and "Surat%20Riktor%2005%20Januari%202026.zip" in made.headers["content-disposition"]
    with zipfile.ZipFile(BytesIO(made.content)) as book:
        assert book.namelist() == ["12. Panggilan Pemeriksaan Kantor_PT SATU.pdf", "13. Panggilan Pemeriksaan Kantor_PT DUA.pdf"]
        assert "Nomor: 12/V-03/0126" in book.read(book.namelist()[0]).decode()
    # Nomor yang sama di bulan yang sama ditolak (Riktor dan Riklap berbagi urutan); bulan lain boleh.
    client.put("/api/admin/surat/template?jenis=riklap", headers=root, files={"file": ("Riklap.docx", surat.sample("riklap"), surat.DOCX)})
    riklap = client.post("/api/surat", headers=root, json={"jenis": "riklap", "tanggal_surat": "2026-01-31", "batas_kirim": "2026-02-10",
                                                          "items": [{"aktivitas_id": tiga, "nomor_urut": 12}]})
    assert riklap.status_code == 422 and "12/V-03/0126 sudah dipakai" in riklap.json()["detail"][0], riklap.text
    one = buat([(empat, 12)], tanggal_surat="2026-02-02", batas_kirim="2026-02-16")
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
    assert history[2]["tanggal_pemeriksaan"] == "2026-01-14" and history[2]["tanggal_surat"] == "2026-01-05"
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

print("ok")
