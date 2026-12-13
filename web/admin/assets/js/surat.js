// Surat → Riktor, Riklap: kelola template .docx (lihat template aktif, unduh, upload/ganti, daftar isian). LPHP menyusul.
const SURAT_ADMIN = {
    riktor: {title: "Riktor", desc: "Template surat Panggilan Pemeriksaan Kantor."},
    riklap: {title: "Riklap", desc: "Template surat Pemberitahuan Pemeriksaan Lapangan."},
};
const ISIAN_INFO = {
    nomor: ["Urut/V-03/BBTT (V-03 kode KC Bekasi, BBTT bulan dan 2 digit tahun Tanggal surat)", "76/V-03/1226"],
    tanggal_surat: ["Tanggal surat", "12 Desember 2026"],
    kode_bu: ["Kode BU", "10000004"],
    nama_bu: ["Nama BU", "PT Contoh Empat"],
    hari_tanggal: ["Hari dan tanggal pemeriksaan", "Rabu, 23 Desember 2026"],
    waktu: ["Waktu pemeriksaan (hanya Riktor; kosong di Riklap)", "10.00 - 12.00"],
    batas_kirim: ["Diisi saat Buat surat (sama untuk semua BU)", "22 Desember 2026"],
};

function renderSuratTemplate(jenis) {
    return content => {
        const S = SURAT_ADMIN[jenis];
        const canUbah = Session.can("surat", "ubah");
        const actions = document.createElement("div"); actions.className = "p-page-actions";
        content.append(pageHead(S.title, S.desc, [actions]));
        const info = card({title: "Template Aktif", desc: `Template .docx yang dipakai saat pegawai membuat surat ${S.title}.`});
        const infoBody = Object.assign(document.createElement("div"), {className: "p-card-body"});
        info.append(infoBody);
        const isian = dataTable({pagination: false, rowNo: false, pageSize: 20, sizes: [20], columns: [
            {key: "nama", label: "Isian", width: 200, sortable: false, render: r => html`<code title="{${r.nama}}">{${r.nama}}</code>${r.hilang ? html` <span class="p-badge p-badge-warning" title="Isian ini tidak ditemukan di template terpasang">Tidak ada di template</span>` : ""}`},
            {key: "ket", label: "Keterangan", sortable: false},
            {key: "contoh", label: "Contoh Nilai", width: 260, sortable: false},
        ]});
        content.append(info, card({title: "Daftar Isian", desc: "Tulis isian persis seperti di bawah pada file template. Sistem menggantinya saat surat dibuat.", body: isian}));
        const picker = Object.assign(document.createElement("input"), {type: "file", accept: ".docx", hidden: true});
        content.append(picker);
        picker.addEventListener("change", () => { const f = picker.files[0]; picker.value = ""; if (f) upload(f); });

        async function load() {
            infoBody.innerHTML = '<span class="p-skeleton" style="width:40%"></span>';
            isian.setLoading();
            let t;
            try { t = await api("/api/surat/template", {query: {jenis}}); }
            catch (e) { infoBody.replaceChildren(errorState(e, load)); isian.setRows([]); return; }
            actions.replaceChildren(
                button(t.ada ? "Unduh template" : "Unduh contoh template", {kind: "secondary", iconName: "download", onClick: () => apiDownload("/api/admin/surat/template/file", {query: {jenis}}, `Template ${S.title}.docx`).catch(e => toast(e.message, "error"))}),
                ...(canUbah ? [button(t.ada ? "Ganti template" : "Upload template", {iconName: "upload", onClick: () => picker.click()})] : []));
            if (t.ada) infoBody.innerHTML = html`<dl class="p-dl-row"><div><dt>Nama File</dt><dd>${t.nama_file}</dd></div><div><dt>Diunggah oleh</dt><dd>${t.diupload_oleh || "-"}</dd></div><div><dt>Waktu Unggah</dt><dd>${formatDateTime(t.diupload_at)}</dd></div></dl>`;
            else infoBody.replaceChildren(emptyState({title: "Template belum ada", desc: `Pegawai belum bisa membuat surat ${S.title}. Unduh contoh template, sesuaikan isinya di Word, lalu upload.${canUbah ? "" : " Akun Anda tidak punya hak Ubah menu Surat."}`}));
            isian.setRows((t.isian || []).map(n => ({nama: n, ket: ISIAN_INFO[n]?.[0] || "", contoh: ISIAN_INFO[n]?.[1] || "", hilang: t.ada && !(t.dipakai || []).includes(n)})));
        }
        async function upload(file) {
            toast(`Mengupload ${file.name}...`, "info");
            const form = new FormData(); form.append("file", file);
            let r;
            try { r = await api("/api/admin/surat/template", {method: "PUT", form, query: {jenis}}); }
            catch (e) { toast(`Template ditolak: ${e.message}`, "error"); return; }
            load();
            if (r.tidak_dikenal?.length) openModal({title: "Template terpasang, periksa isian", body: html`<div class="p-form"><div class="p-alert p-alert-warning" role="status">Teks berikut di template mirip isian tetapi tidak dikenali, kemungkinan salah ketik. Teks ini akan tercetak apa adanya di surat.</div><p>${r.tidak_dikenal.map(x => `{${x}}`).join(", ")}</p><p class="p-hint">Perbaiki di Word sesuai Daftar isian, lalu Ganti template.</p></div>`});
            else toast(`Template ${S.title} terpasang: ${r.nama_file}.`);
        }
        load();
    };
}

function renderLphpAdmin(content) {
    content.append(pageHead("LPHP", "Template Laporan Hasil Pemeriksaan."), card({title: "Template Aktif", body: emptyState({title: "Template belum ada", desc: "LPHP menyusul setelah contoh surat dan sumber datanya tersedia."})}));
}
