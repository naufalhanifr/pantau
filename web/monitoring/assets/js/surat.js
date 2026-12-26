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
// Batas nomor urut sama dengan server (backend/routers/surat.py): 1-9999 (4 digit di nomor surat).
const NOMOR_MAKS = 9999;
const nomorError = n => !Number.isInteger(n) ? "Isi bilangan bulat." : n < 1 ? "Minimal 1." : n > NOMOR_MAKS ? `Maksimal ${NOMOR_MAKS}.` : "";
// 422 server per baris (loc: body.items.N.nomor_urut) -> {aktivitas_id: pesan}; kosong bila bukan galat nomor.
function suratRowErrors(e, picked) {
    const out = {};
    for (const d of Array.isArray(e.detail) ? e.detail : []) { const l = d?.loc || []; if (l[1] === "items" && l[3] === "nomor_urut" && picked[l[2]]) out[picked[l[2]].aktivitas_id] = d.msg; }
    return out;
}
const suratDownload = (path, opts, name) => apiDownload(path, opts, name).catch(e => toast(suratError(e), "error"));

function renderSurat(jenis) {
    return (content, params) => {
        const S = SURAT[jenis];
        const st = SuratState[jenis] ||= {};
        if (st.year !== App.year) Object.assign(st, {year: App.year, from: MONTHS[0], to: MONTHS[11]});
        const canBuat = Session.can("surat", "tambah");
        const list = [canBuat && {value: "buat", label: "Buat Surat"}, {value: "riwayat", label: "Riwayat Surat"}].filter(Boolean);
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
    body.append(skeletonCard(`Aktivitas ${S.sumber}`, {rows: 20, cols: 5, pagination: true}), skeletonCard("Nomor Surat", {fields: 3, desc: "\u00a0\u00a0"}), skeletonCard("Pratinjau Nomor Surat", {height: 257}));
    let tpl;
    try { tpl = await api("/api/surat/template", {query: {jenis}}); }
    catch (e) { body.replaceChildren(errorState(e, () => { body.innerHTML = ""; suratBuat(body, jenis, st); })); return; }
    if (!tpl.ada) {
        body.replaceChildren(card({title: `Aktivitas ${S.sumber}`, body: emptyState({title: "Template belum ada", desc: `Template surat ${S.title} belum diupload. Minta pengelola mengupload template di admin-pantau → Surat → ${S.title}.`})}));
        return;
    }
    const nomor = new Map();
    let rows = [];
    const check = (r) => html`<input type="checkbox" class="p-check-input" data-id="${r.aktivitas_id}" aria-label="Pilih ${r.nama_bu} ${formatDate(r.tanggal)}"${r.surat ? raw(' disabled title="Surat untuk aktivitas ini masih aktif."') : ""}${sel.has(r) ? raw(" checked") : ""}>`;
    const table = dataTable({pageSize: 20, sizes: [20, 50, 100], sort: "tanggal", dir: "asc", rowNo: true, noWidth: 52, columns: [
        {key: "_pick", label: raw('<input type="checkbox" class="p-check-input" data-all aria-label="Pilih semua aktivitas yang belum punya surat">'), width: 48, sortable: false, render: check},
        {key: "tanggal", label: "Tgl Pemeriksaan", width: 164, render: r => formatDateShort(r.tanggal)},
        jenis === "riktor" && {key: "jam_mulai", label: "Waktu", width: 130, render: r => waktuText(r)},
        {key: "kode_bu", label: "Kode BU", width: 110},
        {key: "nama_bu", label: "Nama BU"},
        {key: "surat", label: "Status Surat", width: 242, sortable: false, render: r => r.surat ? html`<span class="p-badge p-badge-success" title="${r.surat.nomor}">Sudah dibuat · ${r.surat.nomor}</span>` : html`<span class="p-badge">Belum dibuat</span>`},
    ].filter(Boolean), emptyTitle: `Belum ada ${S.sumber} pada rentang ini`, emptyDesc: `Jadwalkan dulu lewat Aktivitas → ${S.sumber} → Tambah aktivitas, atau ubah rentang bulan.`});
    // Centang bertahan saat urut/halaman berganti; lepas hanya setelah surat dibuat atau lewat "Hapus pilihan". Header hanya mengubah baris di halaman yang tampil.
    const clearBtn = button("Hapus pilihan", {kind: "secondary", onClick: () => sel.clear()});
    const kandidat = card({title: `Aktivitas ${S.sumber}`, right: clearBtn, body: table});
    const sel = rowSelection({root: table, rows: () => rows, keyOf: r => r.aktivitas_id, onChange: s => { clearBtn.disabled = !s.size; drawPreview(); }});

    const tglSurat = textField("Tanggal Surat", st.tanggal || todayWib(), {type: "date"});
    const awal = textField("Nomor Awal", "", {type: "number", placeholder: "Contoh: 76"}); awal.input.min = "1"; awal.input.max = String(NOMOR_MAKS);
    const isi = button("Isi otomatis +1", {kind: "secondary", onClick: () => {
        const n = Number(awal.input.value);
        const pilih = selected(), salah = awal.input.value.trim() === "" ? "Isi nomor awal." : nomorError(n);
        if (salah) { awal.error(salah); return; }
        if (n + pilih.length - 1 > NOMOR_MAKS) { awal.error(`${pilih.length} surat mulai dari ${n} melewati ${NOMOR_MAKS}. Nomor awal maksimal ${NOMOR_MAKS - pilih.length + 1}.`); return; }
        awal.error("");
        pilih.forEach((r, i) => nomor.set(r.aktivitas_id, String(n + i)));
        drawPreview();
    }});
    const form = Object.assign(document.createElement("div"), {className: "p-inline-form"});
    form.append(tglSurat, awal, isi);
    const nomorCard = card({title: "Nomor Surat", desc: "Atur tanggal surat dan nomor awal. Isi otomatis mengisi nomor aktivitas terpilih berurutan; tiap nomor tetap bisa diubah.", body: Object.assign(document.createElement("div"), {className: "p-card-body"})});
    $(".p-card-body", nomorCard).append(form);

    const prevBody = document.createElement("div");
    const prevFoot = Object.assign(document.createElement("div"), {className: "p-card-body p-surat-foot"});
    const errLine = Object.assign(document.createElement("p"), {className: "p-error-text p-pre", role: "alert"});
    const buat = button("Buat surat", {onClick: () => submit()});
    prevFoot.append(errLine, buat);
    const preview = card({title: "Pratinjau Nomor Surat", body: [prevBody, prevFoot]});
    body.replaceChildren(kandidat, nomorCard, preview);

    const selected = () => sel.rows.sort((a, b) => (a.tanggal + (a.jam_mulai || "")).localeCompare(b.tanggal + (b.jam_mulai || "")) || a.aktivitas_id - b.aktivitas_id);
    function drawPreview(errors = {}) {
        const picked = selected(), tgl = tglSurat.input.value;
        $("span", buat).textContent = `Buat surat (${picked.length})`;
        buat.disabled = !picked.length;
        if (!picked.length) { prevBody.replaceChildren(emptyState({title: "Belum ada aktivitas dipilih", desc: "Centang aktivitas di tabel di atas."})); return; }
        prevBody.innerHTML = html`<div class="p-table-wrap"><table class="p-table" style="min-width:914px"><colgroup><col style="width:64px"><col><col style="width:150px"><col style="width:360px"><col style="width:160px"></colgroup><thead><tr><th scope="col">No</th><th scope="col">Nama BU</th><th scope="col">Tgl Pemeriksaan</th><th scope="col">Nomor Urut</th><th scope="col">Nomor Lengkap</th></tr></thead><tbody>${picked.map((r, i) => html`<tr><td>${i + 1}</td><td><span class="p-truncate" title="${r.nama_bu}">${r.nama_bu}</span></td><td>${formatDateShort(r.tanggal)}</td><td><div class="p-field${errors[r.aktivitas_id] ? " p-field-error" : ""}" style="flex-direction:row;align-items:center;gap:8px"><div class="p-control" style="width:112px;flex:none"><input type="number" min="1" step="1" inputmode="numeric" data-nomor="${r.aktivitas_id}" aria-label="Nomor urut ${r.nama_bu}" value="${nomor.get(r.aktivitas_id) || ""}" placeholder="Isi nomor"></div>${errors[r.aktivitas_id] ? html`<p class="p-hint p-truncate" role="alert" title="${errors[r.aktivitas_id]}">${errors[r.aktivitas_id]}</p>` : ""}</div></td><td data-lengkap="${r.aktivitas_id}">${nomorLengkap(nomor.get(r.aktivitas_id), tgl)}</td></tr>`)}</tbody></table></div>`;
    }
    prevBody.addEventListener("input", e => {
        const id = Number(e.target.dataset.nomor); if (!id) return;
        nomor.set(id, e.target.value.trim());
        const field = e.target.closest(".p-field"); field.classList.remove("p-field-error"); $("[role=alert]", field)?.remove();
        if (!$("[role=alert]", prevBody) && errLine.textContent.includes("isian perlu diperbaiki")) errLine.textContent = "";
        $(`[data-lengkap="${id}"]`, prevBody).textContent = nomorLengkap(nomor.get(id), tglSurat.input.value);
    });
    tglSurat.input.addEventListener("change", () => { st.tanggal = tglSurat.input.value; drawPreview(); });

    const get = latestRequest();
    async function load() {
        table.setLoading();
        const [dari, sampai] = monthRange(st.from, st.to);
        try { rows = (await get("/api/surat/kandidat", {query: {jenis, dari, sampai}})).rows; }
        catch (e) { if (!isAbort(e)) table.setError(e, load); return; }
        sel.refresh(rows, {dropMissing: true, selectable: r => !r.surat});
        table.setRows(rows); drawPreview();
    }

    async function submit() {
        const picked = selected(), errors = {};
        tglSurat.error("");
        errLine.textContent = "";
        let bad = 0;
        if (!tglSurat.input.value) { tglSurat.error("Tanggal surat wajib diisi."); bad++; }
        const seen = new Map();
        picked.forEach(r => {
            const v = nomor.get(r.aktivitas_id) || "", n = Number(v);
            if (!v) errors[r.aktivitas_id] = "Nomor urut wajib diisi.";
            else if (nomorError(n)) errors[r.aktivitas_id] = nomorError(n);
            else if (seen.has(n)) errors[r.aktivitas_id] = `Nomor ${n} dipakai dua kali.`;
            seen.set(n, true);
        });
        bad += Object.keys(errors).length;
        if (bad) { drawPreview(errors); errLine.textContent = `${bad} isian perlu diperbaiki sebelum surat dibuat.`; return; }
        const req = {jenis, tanggal_surat: tglSurat.input.value, items: picked.map(r => ({aktivitas_id: r.aktivitas_id, nomor_urut: Number(nomor.get(r.aktivitas_id))}))};
        buat.disabled = true;
        const gagal = e => {
            const rowErr = suratRowErrors(e, picked), n = Object.keys(rowErr).length;
            if (n) { drawPreview(rowErr); errLine.textContent = `${n} isian perlu diperbaiki sebelum surat dibuat.`; } else errLine.textContent = suratError(e);
        };
        try {
            let cek;
            try { cek = await api("/api/surat", {method: "POST", body: {...req, cek: true}}); }
            catch (e) { gagal(e); return; }
            const ok = await confirmDialog({title: `Buat ${cek.items.length} surat ${SURAT[jenis].title}`,
                message: `${cek.items.map(i => `${i.nomor} · ${i.nama_bu}`).join("\n")}\n\nTanggal surat ${formatDate(req.tanggal_surat)}. ${cek.items.length > 1 ? "File .zip" : "File PDF"} langsung diunduh.`, confirmText: "Buat surat"});
            if (!ok) return;
            try { await apiDownload("/api/surat", {method: "POST", body: {...req, cek: false}}, cek.items.length > 1 ? `Surat ${SURAT[jenis].title}.zip` : cek.items[0].nama_file); }
            catch (e) { gagal(e); return; }
            toast(`${cek.items.length} surat ${SURAT[jenis].title} dibuat dan diunduh.`);
            sel.clear(); nomor.clear(); awal.input.value = "";
            load();
        } finally { buat.disabled = !selected().length; }
    }
    load();
}

async function suratRiwayat(body, jenis, st) {
    const S = SURAT[jenis];
    const canBatal = Session.can("surat", "hapus");
    let rows = [], q = "";
    const acts = r => [
        r.status === "aktif" && {label: "Unduh ulang", onClick: () => suratDownload(`/api/surat/${r.id}/unduh`, {}, `${r.nomor}.pdf`)},
        r.status === "aktif" && canBatal && {label: "Batalkan", danger: true, onClick: () => batal(r)},
    ].filter(Boolean);
    const table = dataTable({sort: "dibuat_at", dir: "desc", noWidth: 52, columns: [
        {key: "_pick", label: raw('<input type="checkbox" class="p-check-input" data-all aria-label="Pilih semua surat aktif">'), width: 40, sortable: false,
            render: r => html`<input type="checkbox" class="p-check-input" data-id="${r.id}" aria-label="Pilih surat ${r.nomor}"${r.status !== "aktif" ? raw(" disabled") : ""}${sel.has(r) ? raw(" checked") : ""}>`},
        {key: "dibuat_at", label: "Tgl Dibuat", width: 114, render: r => formatDateShort(String(r.dibuat_at).slice(0, 10))},
        {key: "nomor", label: "Nomor", width: 148},
        {key: "nama_bu", label: "BU", min: 170, render: r => html`<span class="p-truncate" title="${r.kode_bu} · ${r.nama_bu}">${r.nama_bu}</span>`},
        {key: "tanggal_pemeriksaan", label: "Tgl Pemeriksaan", width: 156, render: r => formatDateShort(r.tanggal_pemeriksaan)},
        {key: "dibuat_oleh", label: "Dibuat oleh", width: 130, render: r => html`<span class="p-truncate" title="${r.dibuat_oleh}">${r.dibuat_oleh}</span>`},
        {key: "status", label: "Status", width: 102, render: r => r.status === "aktif" ? statusBadge("Aktif", "success") : html`<span class="p-badge p-badge-error" title="Dibatalkan ${r.dibatalkan_oleh || ""} ${r.dibatalkan_at ? formatDateTime(r.dibatalkan_at) : ""}">Dibatalkan</span>`},
        {key: "_aksi", label: "Aksi", center: true, width: 56, sortable: false,
            render: r => acts(r).length ? html`<button type="button" class="p-icon-btn" title="Aksi" aria-label="Aksi surat ${r.nomor}" aria-haspopup="menu" aria-expanded="false">${icon("more-vertical")}</button>` : "-",
            mount: (td, r) => $("button", td)?.addEventListener("click", e => openMenu(e.currentTarget, acts(r)))},
    ], emptyTitle: "Belum ada surat pada rentang ini", emptyDesc: "Riwayat memakai tanggal surat dibuat."});
    $(".p-table", table).classList.add("p-table-tight"); // sembilan kolom harus muat di 1280 (sidebar terbuka) tanpa gulir
    const unduh = button("Unduh terpilih (.zip)", {kind: "secondary", iconName: "download", onClick: () => suratDownload("/api/surat/unduh", {method: "POST", body: {ids: sel.keys.map(Number)}}, "Surat terpilih.zip")});
    const clearBtn = button("Hapus pilihan", {kind: "secondary", onClick: () => sel.clear()});
    const search = searchField({placeholder: "Cari nomor surat atau nama BU", onInput: v => { q = v.toLowerCase(); draw(); }});
    body.append(card({title: `Riwayat Surat ${S.title}`, toolbar: toolbar([search], [unduh, clearBtn]), body: table}));
    const draw = () => {
        table.setRows(rows.filter(r => !q || r.nomor.toLowerCase().includes(q) || String(r.nama_bu).toLowerCase().includes(q) || String(r.kode_bu).includes(q)));
    };
    // Centang bertahan saat cari/urut/halaman berganti; header hanya mengubah baris yang tampil. Lepas hanya lewat "Hapus pilihan" atau bila surat dibatalkan.
    const sel = rowSelection({root: table, rows: () => rows, keyOf: r => r.id, onChange: s => {
        unduh.disabled = !s.size; clearBtn.disabled = !s.size;
        $("span", unduh).textContent = s.size ? `Unduh terpilih (${s.size}, .zip)` : "Unduh terpilih (.zip)";
    }});
    const get = latestRequest();
    async function load() {
        table.setLoading();
        const [dari, sampai] = monthRange(st.from, st.to);
        try { rows = (await get("/api/surat/riwayat", {query: {jenis, dari, sampai}})).rows; }
        catch (e) { if (!isAbort(e)) table.setError(e, load); return; }
        sel.refresh(rows, {dropMissing: true, selectable: r => r.status === "aktif"});
        draw();
    }
    async function batal(r) {
        if (!await confirmDialog({title: "Batalkan Surat", message: `Surat ${r.nomor} untuk ${r.nama_bu} dibatalkan.\nNomor dilepas dari aktivitas, jadi aktivitas itu bisa dibuatkan surat lagi. Baris riwayat tetap ada dengan status Dibatalkan.`, confirmText: "Batalkan surat"})) return;
        try { await api(`/api/surat/${r.id}/batalkan`, {method: "POST"}); toast(`Surat ${r.nomor} dibatalkan.`); load(); }
        catch (e) { toast(suratError(e), "error"); }
    }
    load();
}

function renderLphp(content) {
    content.append(pageHead("LPHP", "Laporan Hasil Pemeriksaan."), card({title: "LPHP", body: emptyState({title: "Template belum ada", desc: "Surat LPHP menyusul setelah contoh surat dan sumber datanya tersedia."})}));
}
