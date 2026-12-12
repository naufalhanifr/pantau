// Kelola User: daftar akun, tambah akun pegawai (hak per menu × aksi), akun luar sekaligus dari daftar kandidat,
// ubah, reset kata sandi, nonaktifkan. Kata sandi awal/baru hanya tampil sekali di layar ini.
const HAK_MENUS = [["ppu_bu", "PPU BU"], ["ppu_pn", "PPU PN"], ["bu_l2", "BU L2"], ["bu_l3", "BU L3"], ["aktivitas", "Aktivitas"], ["surat", "Surat"], ["user", "Kelola User"]];
const HAK_AKSI = [["lihat", "Lihat"], ["tambah", "Tambah"], ["ubah", "Ubah"], ["hapus", "Hapus"]];
const JENIS_AKUN = {superadmin: "Superadmin", pegawai: "Internal", bu: "BU", skpd: "SKPD", satker: "Satker"};
const HAK_NOTE = "Tambah, Ubah, dan Hapus pada PPU BU dan PPU PN berarti upload Excel dan edit di Workspace. Pada BU L2 dan BU L3, Lihat berarti melihat menu di pantau; Tambah, Ubah, dan Hapus berarti upload Excel daftar L2 atau L3 di admin-pantau. Aktivitas: Lihat, Tambah, Ubah, Hapus aktivitas di Aktivitas, BU L2, dan BU L3. Menu Monitoring BU tampil bila akun punya hak Lihat BU L2 atau BU L3. Batas hak yang bisa diberikan pengelola user ditentukan superadmin.";

function hakSummary(u) {
    if (u.jenis === "superadmin") return "Semua menu";
    if (u.jenis === "bu") return "Monitoring dan Karyawan PPU BU milik BU";
    if (u.jenis === "skpd") return `Monitoring dan Karyawan PPU PN semua Satker di ${u.skpd || "SKPD"}`;
    if (u.jenis === "satker") return `Monitoring dan Karyawan PPU PN untuk Satker ${u.satker || ""}`;
    const parts = HAK_MENUS.map(([m, label]) => {
        const on = HAK_AKSI.filter(([a]) => u.hak?.[m]?.[a]).map(([, l]) => l);
        return on.length ? `${label}: ${on.join(", ")}` : "";
    }).filter(Boolean);
    return parts.join(" · ") || "Belum ada hak";
}

// Matriks hak: value = {menu: {aksi: bool}}. limit (batas_hak pengelola) menonaktifkan kotak di luar batas.
function hakMatrix(value, limit, label) {
    const wrap = document.createElement("table");
    wrap.className = "a-hak";
    wrap.innerHTML = html`<caption class="p-sr">${label}</caption><thead><tr><th scope="col" style="width:56px">No</th><th scope="col">Menu</th>${HAK_AKSI.map(([, l]) => html`<th scope="col" class="is-center" style="width:96px">${l}</th>`)}</tr></thead><tbody>${HAK_MENUS.map(([m, ml], i) => html`<tr><td>${i + 1}</td><th scope="row">${ml}</th>${HAK_AKSI.map(([a, al]) => {
        const blocked = limit && !limit[m]?.[a];
        return html`<td class="is-center"><input type="checkbox" class="p-check-input" data-m="${m}" data-a="${a}" aria-label="${al} ${ml}"${value?.[m]?.[a] ? raw(" checked") : ""}${blocked ? raw(' disabled title="Di luar batas hak Anda"') : ""}></td>`;
    })}</tr>`)}</tbody>`;
    Object.defineProperty(wrap, "value", {get: () => Object.fromEntries(HAK_MENUS.map(([m]) => [m, Object.fromEntries(HAK_AKSI.map(([a]) => [a, $(`[data-m="${m}"][data-a="${a}"]`, wrap).checked]))]))});
    return wrap;
}
function textField(label, value = "", {id, disabled, placeholder, autocomplete = "off", type = "text"} = {}) {
    const fid = id || "f" + Math.random().toString(36).slice(2, 8);
    const f = document.createElement("div");
    f.className = "p-field";
    f.innerHTML = html`<label class="p-label" for="${fid}">${label}</label><div class="p-control"><input id="${fid}" type="${type}" autocomplete="${autocomplete}" spellcheck="false" placeholder="${placeholder || ""}"${disabled ? raw(" disabled") : ""}></div><p class="p-hint" role="alert" hidden></p>`;
    $("input", f).value = value ?? "";
    f.input = $("input", f);
    f.error = msg => { f.classList.toggle("p-field-error", !!msg); const h = $(".p-hint", f); h.hidden = !msg; h.textContent = msg || ""; };
    return f;
}
function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }

// Kata sandi tampil sekali: salin, lalu kirim hanya ke WhatsApp PIC terdaftar.
function passwordResult(title, username, password, note) {
    const body = el("div", "a-section");
    body.style.padding = "0";
    body.innerHTML = html`<p>${note}</p><dl class="p-dl"><dt>Username</dt><dd>${username}</dd><dt>Kata sandi</dt><dd><code>${password}</code></dd></dl><p class="p-alert p-alert-warning">Kata sandi ini hanya tampil sekali. Akun wajib mengganti kata sandi saat login pertama.</p>`;
    openModal({title, body, footer: [
        {label: "Salin kata sandi", kind: "secondary", close: false, onClick: async () => { try { await navigator.clipboard.writeText(password); toast("Kata sandi disalin."); } catch { toast("Gagal menyalin. Salin manual dari layar.", "error"); } }},
        {label: "Selesai"},
    ]});
}

function renderUsers(content) {
    const me = Session.user, isSuper = me.jenis === "superadmin";
    const canAdd = Session.can("user", "tambah"), canEdit = Session.can("user", "ubah");
    const limit = isSuper ? null : me.batas_hak;
    let jenis = "", q = "";

    content.append(pageHead("Kelola User", "Kelola akun pegawai dan akun luar (BU, SKPD, Satker).", canAdd ? [
        button("Buat akun luar", {kind: "secondary", onClick: () => externalModal()}),
        button("Tambah akun internal", {onClick: () => internalModal()}),
    ] : []));
    const table = dataTable({sort: null, emptyDesc: "Ubah kata kunci atau jenis akun.", columns: [
        {key: "nama", label: "Nama / Username", render: u => html`<span class="is-strong">${u.nama || u.username}</span>${u.nama && u.nama !== u.username ? html`<br><span class="p-hint">${u.username}</span>` : ""}`},
        {key: "jenis", label: "Jenis", width: 140, render: u => html`<span class="p-badge p-badge-dot${["superadmin", "pegawai"].includes(u.jenis) ? " p-badge-brand" : ""}">${JENIS_AKUN[u.jenis] || u.jenis}</span>`},
        {key: "hak", label: "Hak akses", sortable: false, render: u => { const s = hakSummary(u); return html`<span class="p-truncate" title="${s}">${s}</span>`; }},
        {key: "aktif", label: "Status", width: 160, render: u => u.aktif ? statusBadge("Aktif", "success") : html`<span class="p-badge p-badge-dot">Nonaktif</span>`},
        {key: "_aksi", label: "Aksi", center: true, width: 80, sortable: false,
            render: u => rowActions(actionsFor(u)), mount: (td, u) => bindRowActions(td, actionsFor(u))},
    ]});
    const search = searchField({placeholder: "Cari nama atau username", onInput: v => { q = v; load(); }});
    const jenisSel = selectField({label: "Jenis akun", options: [{value: "", label: "Semua"}, ...Object.entries(JENIS_AKUN).map(([value, label]) => ({value, label: value === "pegawai" ? "Internal (pegawai)" : label}))], onChange: v => { jenis = v; load(); }});
    content.append(card({title: "Daftar akun", desc: "Akun luar tidak bisa masuk ke admin-pantau.", toolbar: toolbar([search, jenisSel]), body: table}));
    async function load() {
        table.setLoading();
        try { table.setRows((await api("/api/admin/users", {query: {jenis, q}})).rows); } catch (e) { table.setError(e); }
    }
    load();

    function actionsFor(u) {
        if (!canEdit || (u.jenis === "superadmin" && !isSuper)) return [{label: "Lihat akun", icon: "eye", onClick: () => detailModal(u, true)}];
        return [
            {label: "Ubah akun", onClick: () => detailModal(u)},
            {label: "Reset kata sandi", onClick: () => resetPassword(u)},
            u.id !== me.id && {label: u.aktif ? "Nonaktifkan akun" : "Aktifkan akun", danger: u.aktif, onClick: () => toggleActive(u)},
        ].filter(Boolean);
    }
    const save = (u, body) => api(`/api/admin/users/${u.id}`, {method: "PUT", body});

    async function resetPassword(u, after) {
        const wa = u.pic_wa ? ` Kirim hanya ke WhatsApp PIC terdaftar: ${u.pic_wa}.` : "";
        if (!(await confirmDialog({title: `Reset kata sandi ${u.username}?`, message: `Kata sandi lama langsung tidak berlaku. Kata sandi baru tampil sekali.${wa}`, confirmText: "Reset kata sandi", tone: "danger"}))) return;
        try {
            const r = await api(`/api/admin/users/${u.id}/reset`, {method: "POST"});
            after?.();
            passwordResult("Kata sandi baru", u.username, r.password, u.jenis === "pegawai" || u.jenis === "superadmin" ? "Berikan langsung ke pemilik akun." : `Kirim hanya ke nomor WhatsApp PIC terdaftar${u.pic_wa ? ` (${u.pic_wa})` : ""}, bukan ke nomor yang menghubungi.`);
            load();
        } catch (e) { toast(e.message, "error"); }
    }
    async function toggleActive(u, after) {
        const on = !u.aktif;
        if (!on && !(await confirmDialog({title: `Nonaktifkan ${u.username}?`, message: "Akun tidak bisa login sampai diaktifkan lagi. Sesi yang sedang berjalan langsung berhenti.", confirmText: "Nonaktifkan", tone: "danger"}))) return;
        try { await save(u, {aktif: on}); toast(`Akun ${u.username} ${on ? "diaktifkan" : "dinonaktifkan"}.`); after?.(); load(); }
        catch (e) { toast(e.message, "error"); }
    }

    function internalModal() {
        const nama = textField("Nama", "", {placeholder: "Nama pegawai"});
        const username = textField("Username", "", {placeholder: "mis. nama.pegawai atau email", autocomplete: "off"});
        const grid = el("div", "a-form-grid"); grid.append(nama, username);
        const hak = hakMatrix({}, limit, "Hak akses akun baru");
        const body = el("div", "a-section"); body.style.padding = "0";
        body.append(el("p", "", "Satu akun per orang. Hak akses diatur per menu."), grid, hak);
        const batas = isSuper ? batasSection(null) : null;
        if (batas) body.append(batas);
        body.append(el("p", "p-hint", HAK_NOTE));
        openModal({title: "Tambah akun internal", size: "md", body, footer: [
            {label: "Batal", kind: "secondary"},
            {label: "Simpan akun", onClick: async () => {
                const n = nama.input.value.trim(), un = username.input.value.trim();
                nama.error(n ? "" : "Nama wajib diisi."); username.error(!un ? "Username wajib diisi." : /\s/.test(un) ? "Username tanpa spasi." : "");
                if (!n || !un || /\s/.test(un)) return false;
                try {
                    const r = await api("/api/admin/users", {method: "POST", body: {username: un, nama: n, hak: hak.value, ...(batas ? {batas_hak: batas.value} : {})}});
                    load();
                    passwordResult("Akun dibuat", r.user.username, r.password, "Berikan kata sandi awal langsung ke pegawai pemilik akun.");
                } catch (e) { /username/i.test(e.message) ? username.error(e.message) : toast(e.message, "error"); return false; }
            }},
        ]});
        nama.input.focus();
    }
    // Batas hak (hanya superadmin): "Tanpa batas" = null.
    function batasSection(value) {
        const sec = el("div", "a-section"); sec.style.padding = "0";
        sec.innerHTML = html`<div><p class="p-label">Hak yang boleh diberikan</p><p class="p-hint">Untuk akun yang memegang Kelola User. Pengelola hanya bisa memberi hak sampai batas ini.</p></div><label class="p-check"><input type="checkbox" data-nolimit${value ? "" : raw(" checked")}><span>Tanpa batas</span></label>`;
        const m = hakMatrix(value || {}, null, "Batas hak yang boleh diberikan");
        m.hidden = !value; sec.append(m);
        $("[data-nolimit]", sec).addEventListener("change", e => { m.hidden = e.target.checked; });
        Object.defineProperty(sec, "value", {get: () => $("[data-nolimit]", sec).checked ? null : m.value});
        return sec;
    }

    function detailModal(u, readOnly = false) {
        const luar = ["bu", "skpd", "satker"].includes(u.jenis);
        const body = el("div", "a-section"); body.style.padding = "0";
        let nama, pic, wa, hak, batas;
        if (luar) {
            const who = u.jenis === "bu" ? `${u.nama || u.kode_bu} · akun dipakai bersama oleh BU ini.` : u.jenis === "skpd" ? `${u.skpd} · melihat semua Satker di SKPD ini.` : `${u.satker} (${u.skpd}) · melihat Satker ini saja.`;
            pic = textField("Nama PIC", u.pic_nama, {disabled: readOnly}); wa = textField("Nomor WhatsApp PIC", u.pic_wa, {disabled: readOnly, type: "tel", placeholder: "08xx-xxxx-xxxx"});
            body.append(el("p", "", who), pic, wa);
        } else {
            nama = textField("Nama", u.nama, {disabled: readOnly}); const un = textField("Username", u.username, {disabled: true});
            const grid = el("div", "a-form-grid"); grid.append(nama, un); body.append(grid);
            if (u.jenis === "pegawai") {
                hak = hakMatrix(u.hak, limit, `Hak akses ${u.username}`);
                if (readOnly) $$("input", hak).forEach(i => { i.disabled = true; });
                body.append(hak);
                if (isSuper && !readOnly) { batas = batasSection(u.batas_hak); body.append(batas); }
                body.append(el("p", "p-hint", HAK_NOTE));
            } else body.append(el("p", "p-hint", "Superadmin memegang semua hak."));
        }
        const st = el("div", "a-row");
        st.innerHTML = html`<span class="p-label">Status akun</span>${u.aktif ? statusBadge("Aktif", "success") : raw('<span class="p-badge p-badge-dot">Nonaktif</span>')}${u.must_change_password ? raw('<span class="p-badge">Wajib ganti kata sandi</span>') : ""}`;
        body.append(st);
        let m;
        if (!readOnly) {
            const acts = el("div", "a-row");
            acts.append(button("Reset kata sandi", {kind: "secondary", onClick: () => resetPassword(u, () => m.close())}));
            if (u.id !== me.id) acts.append(button(u.aktif ? "Nonaktifkan akun" : "Aktifkan akun", {kind: "secondary", onClick: () => toggleActive(u, () => m.close())}));
            body.append(acts);
        }
        const title = luar ? `Akun ${JENIS_AKUN[u.jenis]} ${u.username}` : `Akun ${u.nama || u.username}`;
        m = openModal({title, size: luar ? "sm" : "md", body, footer: readOnly ? undefined : [
            {label: "Batal", kind: "secondary"},
            {label: "Simpan", onClick: async () => {
                const change = luar ? {pic_nama: pic.input.value.trim(), pic_wa: wa.input.value.trim()} : {nama: nama.input.value.trim(), ...(hak ? {hak: hak.value} : {}), ...(batas ? {batas_hak: batas.value} : {})};
                if (!luar && !change.nama) { nama.error("Nama wajib diisi."); return false; }
                try { await save(u, change); toast("Perubahan akun tersimpan."); load(); }
                catch (e) { toast(e.message, "error"); return false; }
            }},
        ]});
    }

    function externalModal() {
        let kind = "bu", rows = [], filterText = "";
        const chosen = new Map();   // kunci kandidat -> item bulk
        const keyOf = r => kind === "bu" ? r.kode_bu : kind === "skpd" ? r.skpd : `${r.skpd}|${r.satker}`;
        const labelOf = r => kind === "bu" ? `${r.kode_bu} · ${r.nama_bu || ""}` : kind === "skpd" ? r.skpd : `${r.satker} · ${r.skpd}`;
        // Usulan username SKPD/Satker (boleh diubah): huruf kecil, kata dipisah titik.
        const suggest = r => (kind === "skpd" ? r.skpd : r.satker).toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, ".").replace(/^\.|\.$/g, "").slice(0, 40);
        const body = el("div", "a-section"); body.style.padding = "0";
        body.append(el("p", "", "Akun dibuat sekaligus dari daftar. Kata sandi awal acak dan wajib diganti saat login pertama."));
        const kindSel = selectField({label: "Jenis akun", options: [{value: "bu", label: "BU"}, {value: "skpd", label: "SKPD"}, {value: "satker", label: "Satker"}], value: kind, onChange: v => { kind = v; chosen.clear(); fetchRows(); }});
        const search = searchField({label: "Cari kandidat", placeholder: "Cari badan usaha atau kode BU", onInput: v => { filterText = v.toLowerCase(); draw(); }});
        const list = el("div", "a-pick"); list.setAttribute("role", "group"); list.setAttribute("aria-label", "Kandidat akun");
        const info = el("p", "p-hint"); info.setAttribute("aria-live", "polite");
        body.append(kindSel, search, list, info);
        const m = openModal({title: "Buat akun luar", size: "md", body, footer: [
            {label: "Batal", kind: "secondary"},
            {label: "Buat akun dan unduh daftar", id: "bulkSubmit", onClick: submit},
        ]});
        async function fetchRows() {
            $("input", search).placeholder = kind === "bu" ? "Cari badan usaha atau kode BU" : kind === "skpd" ? "Cari SKPD" : "Cari Satker atau SKPD";
            list.replaceChildren(el("p", "p-hint", "Memuat kandidat..."));
            try { rows = (await api("/api/admin/users/kandidat", {query: {jenis: kind, tahun: App.year}})).rows; draw(); }
            catch (e) { list.replaceChildren(errorState(e, fetchRows)); }
        }
        function draw() {
            const shown = rows.filter(r => !filterText || labelOf(r).toLowerCase().includes(filterText)).slice(0, 200);
            if (!rows.length) list.replaceChildren(emptyState({title: "Tidak ada kandidat", desc: `Semua ${kind === "bu" ? "BU" : kind.toUpperCase()} di data ${App.year} sudah punya akun.`}));
            else if (!shown.length) list.replaceChildren(emptyState({}));
            else list.innerHTML = shown.map(r => { const k = keyOf(r), c = chosen.get(k); return html`<label><input type="checkbox" class="p-check-input" data-k="${k}"${c ? raw(" checked") : ""}><span class="a-pick-name">${labelOf(r)}</span>${kind !== "bu" && c ? html`<span class="p-control"><input data-u="${k}" value="${c.username}" aria-label="Username untuk ${labelOf(r)}" spellcheck="false"></span>` : ""}</label>`; }).join("");
            const more = rows.filter(r => !filterText || labelOf(r).toLowerCase().includes(filterText)).length - shown.length;
            info.textContent = `${chosen.size} ${kind === "bu" ? "BU" : kind === "skpd" ? "SKPD" : "Satker"} dipilih.${more > 0 ? ` ${more} kandidat lain, ketik untuk mempersempit.` : ""} Daftar kata sandi diunduh sekali saat akun dibuat dan tidak bisa diunduh lagi.${kind === "bu" ? " Satu akun per BU; username = Kode BU." : " Username wajib, tanpa spasi."}`;
            $("#bulkSubmit").disabled = !chosen.size;
        }
        list.addEventListener("change", e => {
            const c = e.target.closest("[data-k]"); if (!c) return;
            const r = rows.find(x => keyOf(x) === c.dataset.k);
            if (c.checked) chosen.set(c.dataset.k, kind === "bu" ? {kode_bu: r.kode_bu, nama: r.nama_bu || ""} : kind === "skpd" ? {skpd: r.skpd, username: suggest(r)} : {skpd: r.skpd, satker: r.satker, username: suggest(r)});
            else chosen.delete(c.dataset.k);
            draw();
            if (c.checked && kind !== "bu") $(`[data-u="${CSS.escape(c.dataset.k)}"]`, list)?.focus();
        });
        list.addEventListener("input", e => { const u = e.target.closest("[data-u]"); if (u) chosen.get(u.dataset.u).username = u.value.trim(); });
        async function submit() {
            const items = [...chosen.values()];
            const bad = items.find(i => kind !== "bu" && (!i.username || /\s/.test(i.username)));
            if (bad) { toast(`Username untuk ${bad.satker || bad.skpd} wajib diisi dan tanpa spasi.`, "error"); return false; }
            try {
                const r = await api("/api/admin/users/bulk", {method: "POST", body: {jenis: kind, items}});
                downloadAccounts(kind, r.akun);
                toast(`${r.akun.length} akun dibuat. Daftar kata sandi sudah diunduh.`);
                load();
            } catch (e) { toast(uploadError(e), "error"); return false; }
        }
        fetchRows();
        return m;
    }
}

// Daftar akun + kata sandi awal sebagai CSV (dibuka Excel). Hanya dibuat sekali, saat akun dibuat.
function downloadAccounts(kind, akun) {
    const cell = v => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const csv = ["Username;Nama;Kata sandi awal", ...akun.map(a => [a.username, a.nama, a.password].map(cell).join(";"))].join("\r\n");
    const stamp = new Date().toLocaleDateString("sv-SE", {timeZone: "Asia/Jakarta"});
    saveBlob(new Blob(["﻿" + csv], {type: "text/csv;charset=utf-8"}), `Akun ${JENIS_AKUN[kind]} ${stamp}.csv`);
}
