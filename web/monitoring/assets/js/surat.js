// Badan Usaha → Surat: Riktor (dari Pemeriksaan Kantor) dan Riklap (dari Pemeriksaan Lapangan). Tab Buat surat dan Riwayat surat.
// PDF dibuat server dari template .docx; nomor <urut>/V-03/<BBTT> mengikuti bulan Tanggal surat.
const SURAT = {
    riktor: {title: "Riktor", desc: "Surat Panggilan Pemeriksaan Kantor untuk BU yang dijadwalkan.", sumber: "Pemeriksaan Kantor", aktivitas: "kantor"},
    riklap: {title: "Riklap", desc: "Surat Pemberitahuan Pemeriksaan Lapangan untuk BU yang dijadwalkan.", sumber: "Pemeriksaan Lapangan", aktivitas: "lapangan"},
};
const SuratState = {};
const isoDate = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const todayWib = () => isoDate(new Date(new Date().toLocaleString("en-US", {timeZone: "Asia/Jakarta"})));
// Rentang tanggal dari filter bulan (tahun dari filter Tahun global).
const monthRange = (from, to) => [`${App.year}-${String(MONTHS.indexOf(from) + 1).padStart(2, "0")}-01`, isoDate(new Date(Number(App.year), MONTHS.indexOf(to) + 1, 0))];
const nomorLengkap = (urut, tanggal) => urut && tanggal ? `${urut}/V-03/${tanggal.slice(5, 7)}${tanggal.slice(2, 4)}` : "—";
function suratError(e) {
    if (e.status === 503) return "PDF tidak bisa dibuat karena LibreOffice belum terpasang di server. Hubungi admin PANTAU; surat belum tersimpan.";
    return Array.isArray(e.detail) ? e.detail.map(x => x?.msg ?? x).join("\n") : e.message;
}
const suratDownload = (path, opts, name) => apiDownload(path, opts, name).catch(e => toast(suratError(e), "error"));

function renderSurat(jenis) {
    return (content, params) => {
        const S = SURAT[jenis];
        const st = SuratState[jenis] ||= {};
        if (st.year !== App.year) Object.assign(st, {year: App.year, from: MONTHS[0], to: MONTHS[11]});
        const canBuat = Session.can("surat", "tambah");
        const list = [canBuat && {value: "buat", label: "Buat surat"}, {value: "riwayat", label: "Riwayat surat"}].filter(Boolean);
        let tab = list.some(t => t.value === params.tab) ? params.tab : list[0].value;
        const head = pageHead(S.title, S.desc, [periodFilter({months: MONTHS, from: st.from, to: st.to, onChange: (a, b) => { st.from = a; st.to = b; show(); }})]);
        const body = Object.assign(document.createElement("div"), {style: "display:flex;flex-direction:column;gap:24px"});
        content.append(head, tabs(list, tab, t => { tab = t; history.replaceState(null, "", `#/surat/${jenis}?tab=${t}`); show(); }), body);
        const show = () => { body.innerHTML = ""; (tab === "buat" ? suratBuat : suratRiwayat)(body, jenis, st); };
        show();
    };
}

async function suratBuat(body, jenis, st) {
    const S = SURAT[jenis];
    body.append(Object.assign(document.createElement("div"), {className: "p-card", innerHTML: '<div class="p-card-body"><span class="p-skeleton" style="width:40%"></span></div>'}));
    let tpl;
    try { tpl = await api("/api/surat/template", {query: {jenis}}); }
    catch (e) { body.replaceChildren(errorState(e, () => { body.innerHTML = ""; suratBuat(body, jenis, st); })); return; }
    if (!tpl.ada) {
        body.replaceChildren(card({title: `Aktivitas ${S.sumber.toLowerCase()}`, body: emptyState({title: "Template belum ada", desc: `Template surat ${S.title} belum diupload. Minta pengelola mengupload template di admin-pantau → Surat → ${S.title}.`})}));
        return;
    }
    const picked = new Set(), nomor = new Map();
    let rows = [];
    const check = (r) => html`<input type="checkbox" class="p-check-input" data-id="${r.aktivitas_id}" aria-label="Pilih ${r.nama_bu} ${formatDate(r.tanggal)}"${r.surat ? raw(" disabled") : ""}${picked.has(r.aktivitas_id) ? raw(" checked") : ""}>`;
    const table = dataTable({pageSize: 20, sizes: [20, 50, 100], sort: "tanggal", dir: "asc", rowNo: true, columns: [
        {key: "_pick", label: raw('<input type="checkbox" class="p-check-input" data-all aria-label="Pilih semua aktivitas yang belum punya surat">'), width: 48, sortable: false, render: check},
        {key: "tanggal", label: "Tanggal pemeriksaan", width: 190, render: r => formatDate(r.tanggal)},
        jenis === "riktor" && {key: "jam_mulai", label: "Waktu", width: 130, render: r => waktuText(r)},
        {key: "kode_bu", label: "Kode BU", width: 110},
        {key: "nama_bu", label: "Nama BU", strong: true},
        {key: "surat", label: "Status surat", width: 200, sortable: false, render: r => r.surat ? html`<span class="p-badge p-badge-success" title="${r.surat.nomor}">Sudah dibuat · ${r.surat.nomor}</span>` : html`<span class="p-badge">Belum dibuat</span>`},
    ].filter(Boolean), emptyTitle: `Belum ada ${S.sumber} pada rentang ini`, emptyDesc: `Jadwalkan dulu lewat Aktivitas → ${S.sumber} → Tambah aktivitas, atau ubah rentang bulan.`});
    const kandidat = card({title: `Aktivitas ${S.sumber.toLowerCase()}`, desc: "Pilih aktivitas yang akan dibuatkan surat. Aktivitas yang suratnya masih aktif tidak dapat dipilih lagi.", body: table});

    const tglSurat = textField("Tanggal surat", st.tanggal || todayWib(), {type: "date"});
    const batas = textField("Batas kirim dokumen", st.batas || "", {type: "date"});
    const awal = textField("Nomor awal", "", {type: "number", placeholder: "Contoh: 76"}); awal.input.min = "1";
    const isi = button("Isi otomatis +1", {kind: "secondary", onClick: () => {
        const n = Number(awal.input.value);
        if (!Number.isInteger(n) || n < 1) { awal.error("Isi bilangan bulat 1 atau lebih."); return; }
        awal.error("");
        selected().forEach((r, i) => nomor.set(r.aktivitas_id, String(n + i)));
        drawPreview();
    }});
    const form = Object.assign(document.createElement("div"), {className: "p-inline-form"});
    form.append(tglSurat, batas, awal, isi);
    const nomorCard = card({title: "Nomor surat", desc: "Atur tanggal surat dan nomor awal. Isi otomatis mengisi nomor aktivitas terpilih berurutan; tiap nomor tetap bisa diubah.", body: Object.assign(document.createElement("div"), {className: "p-card-body"})});
    $(".p-card-body", nomorCard).append(form);

    const prevBody = document.createElement("div");
    const prevFoot = Object.assign(document.createElement("div"), {className: "p-card-body p-surat-foot"});
    const errLine = Object.assign(document.createElement("p"), {className: "p-error-text p-pre", role: "alert"});
    const buat = button("Buat surat", {onClick: () => submit()});
    prevFoot.append(errLine, buat);
    const preview = card({title: "Pratinjau nomor surat", desc: "Nomor urut dapat diubah per baris. Nomor lengkap mengikuti bulan Tanggal surat.", body: [prevBody, prevFoot]});
    body.replaceChildren(kandidat, nomorCard, preview);

    const selected = () => rows.filter(r => picked.has(r.aktivitas_id)).sort((a, b) => (a.tanggal + (a.jam_mulai || "")).localeCompare(b.tanggal + (b.jam_mulai || "")) || a.aktivitas_id - b.aktivitas_id);
    function drawPreview(errors = {}) {
        const sel = selected(), tgl = tglSurat.input.value;
        $("span", buat).textContent = `Buat surat (${sel.length})`;
        buat.disabled = !sel.length;
        if (!sel.length) { prevBody.replaceChildren(emptyState({title: "Belum ada aktivitas dipilih", desc: "Centang aktivitas di tabel di atas."})); return; }
        prevBody.innerHTML = html`<div class="p-table-wrap"><table class="p-table"><colgroup><col style="width:64px"><col><col style="width:240px"><col style="width:200px"></colgroup><thead><tr><th scope="col">No</th><th scope="col">Nama BU</th><th scope="col">Nomor urut</th><th scope="col">Nomor lengkap</th></tr></thead><tbody>${sel.map((r, i) => html`<tr><td>${i + 1}</td><td class="is-strong">${r.nama_bu}<span class="p-hint" style="display:block;font-weight:400">${formatDate(r.tanggal)}</span></td><td><div class="p-field${errors[r.aktivitas_id] ? " p-field-error" : ""}"><div class="p-control"><input type="number" min="1" step="1" inputmode="numeric" data-nomor="${r.aktivitas_id}" aria-label="Nomor urut ${r.nama_bu}" value="${nomor.get(r.aktivitas_id) || ""}" placeholder="Isi nomor urut"></div>${errors[r.aktivitas_id] ? html`<p class="p-hint" role="alert">${errors[r.aktivitas_id]}</p>` : ""}</div></td><td data-lengkap="${r.aktivitas_id}">${nomorLengkap(nomor.get(r.aktivitas_id), tgl)}</td></tr>`)}</tbody></table></div>`;
    }
    prevBody.addEventListener("input", e => {
        const id = Number(e.target.dataset.nomor); if (!id) return;
        nomor.set(id, e.target.value.trim());
        $(`[data-lengkap="${id}"]`, prevBody).textContent = nomorLengkap(nomor.get(id), tglSurat.input.value);
    });
    tglSurat.input.addEventListener("change", () => { st.tanggal = tglSurat.input.value; drawPreview(); });
    batas.input.addEventListener("change", () => { st.batas = batas.input.value; });

    table.addEventListener("change", e => {
        const t = e.target;
        if (t.matches("[data-all]")) { rows.filter(r => !r.surat).forEach(r => t.checked ? picked.add(r.aktivitas_id) : picked.delete(r.aktivitas_id)); table.setRows(rows); }
        else if (t.dataset.id) t.checked ? picked.add(Number(t.dataset.id)) : picked.delete(Number(t.dataset.id));
        else return;
        syncAll(); drawPreview();
    });
    const syncAll = () => {
        const all = $("[data-all]", table), free = rows.filter(r => !r.surat);
        all.checked = free.length > 0 && free.every(r => picked.has(r.aktivitas_id));
        all.indeterminate = !all.checked && free.some(r => picked.has(r.aktivitas_id));
        all.disabled = !free.length;
    };

    async function load() {
        table.setLoading();
        const [dari, sampai] = monthRange(st.from, st.to);
        try { rows = (await api("/api/surat/kandidat", {query: {jenis, dari, sampai}})).rows; }
        catch (e) { table.setError(e); return; }
        [...picked].forEach(id => { if (!rows.some(r => r.aktivitas_id === id && !r.surat)) picked.delete(id); });
        table.setRows(rows); syncAll(); drawPreview();
    }

    async function submit() {
        const sel = selected(), errors = {};
        [tglSurat, batas].forEach(f => f.error(""));
        errLine.textContent = "";
        let bad = 0;
        if (!tglSurat.input.value) { tglSurat.error("Tanggal surat wajib diisi."); bad++; }
        if (!batas.input.value) { batas.error("Batas kirim dokumen wajib diisi."); bad++; }
        const seen = new Map();
        sel.forEach(r => {
            const v = nomor.get(r.aktivitas_id) || "", n = Number(v);
            if (!v) errors[r.aktivitas_id] = "Nomor urut wajib diisi.";
            else if (!Number.isInteger(n) || n < 1) errors[r.aktivitas_id] = "Isi bilangan bulat 1 atau lebih.";
            else if (seen.has(n)) errors[r.aktivitas_id] = `Nomor ${n} dipakai dua kali.`;
            seen.set(n, true);
        });
        bad += Object.keys(errors).length;
        if (bad) { drawPreview(errors); errLine.textContent = `${bad} isian perlu diperbaiki sebelum surat dibuat.`; return; }
        const req = {jenis, tanggal_surat: tglSurat.input.value, batas_kirim: batas.input.value, items: sel.map(r => ({aktivitas_id: r.aktivitas_id, nomor_urut: Number(nomor.get(r.aktivitas_id))}))};
        buat.disabled = true;
        try {
            let cek;
            try { cek = await api("/api/surat", {method: "POST", body: {...req, cek: true}}); }
            catch (e) { errLine.textContent = suratError(e); return; }
            const ok = await confirmDialog({title: `Buat ${cek.items.length} surat ${SURAT[jenis].title}`,
                message: `${cek.items.map(i => `${i.nomor} · ${i.nama_bu}`).join("\n")}\n\nTanggal surat ${formatDate(req.tanggal_surat)}, batas kirim ${formatDate(req.batas_kirim)}. ${cek.items.length > 1 ? "File .zip" : "File PDF"} langsung diunduh.`, confirmText: "Buat surat"});
            if (!ok) return;
            try { await apiDownload("/api/surat", {method: "POST", body: {...req, cek: false}}, cek.items.length > 1 ? `Surat ${SURAT[jenis].title}.zip` : cek.items[0].nama_file); }
            catch (e) { errLine.textContent = suratError(e); return; }
            toast(`${cek.items.length} surat ${SURAT[jenis].title} dibuat dan diunduh.`);
            picked.clear(); nomor.clear(); awal.input.value = "";
            load();
        } finally { buat.disabled = !selected().length; }
    }
    load();
}

async function suratRiwayat(body, jenis, st) {
    const S = SURAT[jenis];
    const canBatal = Session.can("surat", "hapus");
    const picked = new Set();
    let rows = [], q = "";
    const acts = r => [
        r.status === "aktif" && {label: "Unduh ulang", onClick: () => suratDownload(`/api/surat/${r.id}/unduh`, {}, `${r.nomor}.pdf`)},
        r.status === "aktif" && canBatal && {label: "Batalkan", danger: true, onClick: () => batal(r)},
    ].filter(Boolean);
    const table = dataTable({sort: "dibuat_at", dir: "desc", columns: [
        {key: "_pick", label: raw('<input type="checkbox" class="p-check-input" data-all aria-label="Pilih semua surat aktif">'), width: 48, sortable: false,
            render: r => html`<input type="checkbox" class="p-check-input" data-id="${r.id}" aria-label="Pilih surat ${r.nomor}"${r.status !== "aktif" ? raw(" disabled") : ""}${picked.has(r.id) ? raw(" checked") : ""}>`},
        {key: "dibuat_at", label: "Tanggal dibuat", width: 180, render: r => formatDate(String(r.dibuat_at).slice(0, 10))},
        {key: "nomor", label: "Nomor", width: 140},
        {key: "nama_bu", label: "BU", strong: true, render: r => html`<span class="p-truncate" title="${r.kode_bu} · ${r.nama_bu}">${r.nama_bu}</span>`},
        {key: "tanggal_pemeriksaan", label: "Tanggal pemeriksaan", width: 180, render: r => formatDate(r.tanggal_pemeriksaan)},
        {key: "dibuat_oleh", label: "Dibuat oleh", width: 150},
        {key: "status", label: "Status", width: 130, render: r => r.status === "aktif" ? statusBadge("Aktif", "success") : html`<span class="p-badge p-badge-error" title="Dibatalkan ${r.dibatalkan_oleh || ""} ${r.dibatalkan_at ? formatDateTime(r.dibatalkan_at) : ""}">Dibatalkan</span>`},
        {key: "_aksi", label: "Aksi", center: true, width: 64, sortable: false,
            render: r => acts(r).length ? html`<button type="button" class="p-icon-btn" title="Aksi" aria-label="Aksi surat ${r.nomor}" aria-haspopup="menu" aria-expanded="false">${icon("more-vertical")}</button>` : "-",
            mount: (td, r) => $("button", td)?.addEventListener("click", e => openMenu(e.currentTarget, acts(r)))},
    ], emptyTitle: "Belum ada surat pada rentang ini", emptyDesc: "Riwayat memakai tanggal surat dibuat."});
    const unduh = button("Unduh terpilih (.zip)", {kind: "secondary", iconName: "download", onClick: () => suratDownload("/api/surat/unduh", {method: "POST", body: {ids: [...picked]}}, "Surat terpilih.zip")});
    const search = searchField({placeholder: "Cari nomor surat atau nama BU", onInput: v => { q = v.toLowerCase(); draw(); }});
    body.append(card({title: `Riwayat surat ${S.title}`, desc: "Surat yang dibuat pada rentang bulan terpilih. Centang beberapa surat aktif untuk mengunduh sekaligus.", toolbar: toolbar([search], [unduh]), body: table}));
    const draw = () => {
        table.setRows(rows.filter(r => !q || r.nomor.toLowerCase().includes(q) || String(r.nama_bu).toLowerCase().includes(q) || String(r.kode_bu).includes(q)));
        const all = $("[data-all]", table), free = rows.filter(r => r.status === "aktif");
        all.checked = free.length > 0 && free.every(r => picked.has(r.id)); all.indeterminate = !all.checked && free.some(r => picked.has(r.id)); all.disabled = !free.length;
        unduh.disabled = !picked.size;
        $("span", unduh).textContent = picked.size ? `Unduh terpilih (${picked.size}, .zip)` : "Unduh terpilih (.zip)";
    };
    table.addEventListener("change", e => {
        const t = e.target;
        if (t.matches("[data-all]")) rows.filter(r => r.status === "aktif").forEach(r => t.checked ? picked.add(r.id) : picked.delete(r.id));
        else if (t.dataset.id) t.checked ? picked.add(Number(t.dataset.id)) : picked.delete(Number(t.dataset.id));
        else return;
        draw();
    });
    async function load() {
        table.setLoading();
        const [dari, sampai] = monthRange(st.from, st.to);
        try { rows = (await api("/api/surat/riwayat", {query: {jenis, dari, sampai}})).rows; }
        catch (e) { table.setError(e); return; }
        [...picked].forEach(id => { if (!rows.some(r => r.id === id && r.status === "aktif")) picked.delete(id); });
        draw();
    }
    async function batal(r) {
        if (!await confirmDialog({title: "Batalkan surat", message: `Surat ${r.nomor} untuk ${r.nama_bu} dibatalkan.\nNomor dilepas dari aktivitas, jadi aktivitas itu bisa dibuatkan surat lagi. Baris riwayat tetap ada dengan status Dibatalkan.`, confirmText: "Batalkan surat", tone: "danger"})) return;
        try { await api(`/api/surat/${r.id}/batalkan`, {method: "POST"}); toast(`Surat ${r.nomor} dibatalkan.`); load(); }
        catch (e) { toast(suratError(e), "error"); }
    }
    load();
}

function renderLphp(content) {
    content.append(pageHead("LPHP", "Laporan Hasil Pemeriksaan."), card({title: "LPHP", body: emptyState({title: "Template belum ada", desc: "Surat LPHP menyusul setelah contoh surat dan sumber datanya tersedia."})}));
}
