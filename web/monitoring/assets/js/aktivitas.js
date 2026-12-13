// Badan Usaha → Aktivitas (Pemeriksaan Lapangan, Pemeriksaan Kantor, SKK, Lapse). Daftar dikelompokkan dan dipaging di server.
const AKT = {
    lapangan: {title: "Pemeriksaan Lapangan", desc: "Petugas datang ke kantor BU untuk memeriksa kepatuhannya.", hasil: ["Ya", "Tidak"], hasilLabel: "Ditemukan", surat: true},
    kantor: {title: "Pemeriksaan Kantor", desc: "BU diundang ke kantor BPJS Kesehatan untuk diperiksa kepatuhannya.", hasil: ["Hadir", "Tidak hadir"], hasilLabel: "Kehadiran", surat: true, jam: true},
    skk: {title: "SKK", desc: "BU diundang ke kegiatan khusus bersama kejaksaan.", hasil: ["Hadir", "Tidak hadir"], hasilLabel: "Kehadiran"},
    lapse: {title: "Lapse", desc: "Pengajuan penutupan BU. Satu BU bisa diajukan lebih dari sekali dalam setahun."},
};
// Pilihan jam per 30 menit (Pemeriksaan Kantor).
const JAM = Array.from({length: 25}, (_, i) => `${String(6 + Math.floor(i / 2)).padStart(2, "0")}:${i % 2 ? "30" : "00"}`);
const AktState = {bulan: {}};
// Bulan bawaan: bulan ini (WIB) untuk tahun berjalan, selain itu Desember.
function aktBulanDefault() {
    const now = new Date(new Date().toLocaleString("en-US", {timeZone: "Asia/Jakarta"}));
    return Number(App.year) === now.getFullYear() ? MONTHS[now.getMonth()] : MONTHS[11];
}
const waktuText = r => r.jam_mulai ? `${r.jam_mulai.replace(":", ".")} - ${(r.jam_selesai || "").replace(":", ".")}` : "-";

function renderAktivitas(jenis) {
    return (content, params) => {
        const A = AKT[jenis];
        let bulan = AktState.bulan[App.year] || aktBulanDefault(), q = params.q || "";
        const bulanSel = selectField({label: "Bulan", options: MONTHS.map(m => ({value: m, label: `${m} ${App.year}`})), value: bulan, onChange: v => { bulan = AktState.bulan[App.year] = v; table.reload(); }});
        const head = pageHead(A.title, A.desc, [
            bulanSel,
            Session.user.jenis === "superadmin" && button("Catatan perubahan", {kind: "secondary", iconName: "history", onClick: () => aktLogModal()}),
            Session.can("aktivitas", "tambah") && button("Tambah aktivitas", {onClick: () => aktForm(jenis, null, () => table.reload(false))}),
        ]);
        const reload = () => table.reload(false);
        const canU = Session.can("aktivitas", "ubah"), canH = Session.can("aktivitas", "hapus");
        const grouped = jenis === "lapangan" || jenis === "kantor";
        const lapseActs = r => [
            {label: "Lihat", onClick: () => aktDetailModal(jenis, r)},
            canU && {label: "Ubah", onClick: () => aktForm(jenis, r, reload)},
            canH && {label: "Hapus", danger: true, onClick: () => aktDelete(r, reload)},
        ];
        const lihat = r => [{label: "Lihat rincian", icon: "eye", onClick: () => aktRincianModal(jenis, r, reload)}];
        const base = [
            {key: "kode_bu", label: "Kode BU", width: 110},
            {key: "nama_bu", label: "Nama BU", strong: true},
            {key: "kategori", label: "Kategori", width: 120, sortable: false, render: r => kategoriBadges(r.kategori)},
        ];
        const cols = grouped ? [...base,
            {key: "jumlah", label: "Jumlah Pemeriksaan", num: true, width: 192, render: r => formatNumber(r.jumlah)},
            {key: "tanggal", label: "Tanggal Terakhir", width: 260, render: r => html`${formatDate(r.tanggal_terakhir)}${r.perlu_diisi ? html` <span class="p-badge p-badge-warning" title="Ada pemeriksaan yang hasilnya belum diisi">Perlu diisi</span>` : ""}`},
            {key: "_aksi", label: "Aksi", center: true, width: 72, sortable: false, render: r => rowActions(lihat(r)), mount: (td, r) => bindRowActions(td, lihat(r))},
        ] : jenis === "skk" ? [...base,
            {key: "semester", label: "Kegiatan", width: 120, sortable: false, render: r => `Semester ${r.semester}`},
            {key: "tanggal", label: "Tanggal Kegiatan", width: 172, render: r => formatDate(r.tanggal)},
            {key: "hasil", label: "Kehadiran", width: 130, sortable: false, render: r => hasilBadge(r)},
            {key: "_aksi", label: "Aksi", center: true, width: 72, sortable: false, render: r => rowActions(lihat(r)), mount: (td, r) => bindRowActions(td, lihat(r))},
        ] : [...base,
            {key: "tanggal", label: "Tanggal", width: 150, render: r => formatDate(r.tanggal)},
            {key: "catatan", label: "Catatan", sortable: false, render: r => html`<span class="p-truncate" title="${r.catatan || ""}">${r.catatan || "-"}</span>`},
            {key: "_aksi", label: "Aksi", center: true, width: 72, sortable: false, render: r => rowActions(lapseActs(r)), mount: (td, r) => bindRowActions(td, lapseActs(r))},
        ];
        const table = dataTable({columns: cols, sort: "tanggal", dir: "desc", lazy: true,
            emptyTitle: `Belum ada ${A.title} di bulan ini`, emptyDesc: "Pilih bulan lain atau ubah kata kunci.",
            fetch: ({page, size, sort, dir}) => api("/api/aktivitas", {query: {jenis, tahun: App.year, bulan, q, kategori, sort, dir, page, size}})});
        const search = searchField({placeholder: "Cari nama BU atau Kode BU", value: q, onInput: v => { q = v; table.reload(); }});
        let kategori = "";
        const katSel = selectField({label: "Kategori", options: ["L2", "L3", "Lainnya"], placeholder: "Semua kategori", onChange: v => { kategori = v; table.reload(); }});
        content.append(head, card({title: `Daftar ${A.title}`, desc: grouped ? "Satu baris per BU. Pilih Lihat untuk rincian, ubah, atau hapus." : "Terbaru di atas.", toolbar: toolbar([search, katSel]), body: table}));
        table.reload();
    };
}

// Modal rincian semua aktivitas jenis itu untuk satu BU di tahun berjalan (Lapangan, Kantor, SKK).
function aktRincianModal(jenis, bu, onChange) {
    const A = AKT[jenis];
    const canU = Session.can("aktivitas", "ubah"), canH = Session.can("aktivitas", "hapus");
    const info = document.createElement("div");
    const setInfo = n => { info.innerHTML = descGrid([["Kode BU", bu.kode_bu], ["Nama BU", bu.nama_bu], ["Kategori", kategoriText(bu.kategori)], [jenis === "skk" ? "Jumlah Kegiatan" : "Jumlah Pemeriksaan", `${formatNumber(n)} di ${App.year}`]]); };
    setInfo(bu.jumlah ?? 0);
    const acts = r => [
        r.surat && {label: "Unduh surat", onClick: () => apiDownload(`/api/surat/${r.surat.id}/unduh`, {}, `Surat ${r.surat.nomor}.pdf`).catch(e => toast(e.message, "error"))},
        canU && {label: "Ubah", onClick: () => aktForm(jenis, r, refresh)},
        canH && {label: "Hapus", danger: true, onClick: () => aktDelete(r, refresh)},
    ].filter(Boolean);
    const t = dataTable({pageSize: 10, sizes: [10], sort: "tanggal", columns: [
        {key: "tanggal", label: "Tanggal", width: 170, render: r => formatDate(r.tanggal)},
        jenis === "skk" && {key: "semester", label: "Kegiatan", width: 110, render: r => `Semester ${r.semester}`},
        A.jam && {key: "jam_mulai", label: "Waktu", width: 120, render: r => waktuText(r)},
        {key: "hasil", label: A.hasilLabel, width: 130, sortable: false, render: r => hasilBadge(r)},
        A.surat && {key: "surat", label: "Nomor Surat", width: 140, sortable: false, render: r => r.surat?.nomor || "-"},
        {key: "catatan", label: "Catatan", sortable: false, render: r => html`<span class="p-truncate" title="${r.catatan || ""}">${r.catatan || "-"}</span>`},
        {key: "_aksi", label: "Aksi", center: true, width: 64, sortable: false, render: r => acts(r).length ? html`<button type="button" class="p-icon-btn" title="Aksi" aria-label="Aksi" aria-haspopup="menu" aria-expanded="false">${icon("more-vertical")}</button>` : "-",
            mount: (td, r) => $("button", td)?.addEventListener("click", e => openMenu(e.currentTarget, acts(r)))},
    ].filter(Boolean), emptyTitle: "Tidak ada aktivitas lagi untuk BU ini"});
    const body = document.createElement("div");
    body.className = "p-form";
    body.append(info, card({body: t}));
    const note = !canU && !canH ? Object.assign(document.createElement("p"), {className: "p-hint", textContent: "Ubah dan Hapus tersedia untuk pengguna dengan hak akses terkait."}) : null;
    if (note) body.append(note);
    let changed = false;
    async function refresh() {
        changed = true;
        t.setLoading();
        try {
            const r = await api("/api/aktivitas/rincian", {query: {jenis, kode_bu: bu.kode_bu, tahun: App.year}});
            setInfo(r.rows.length);
            t.setRows(r.rows);
        } catch (e) { t.setError(e); }
    }
    openModal({title: `Rincian ${A.title}`, size: "lg", body, onClose: () => changed && onChange()});
    refresh().then(() => { changed = false; });
}

// Modal Lihat satu aktivitas (Lapse).
function aktDetailModal(jenis, r) {
    openModal({title: `Detail ${AKT[jenis].title}`, size: "md", body: descGrid([["Kode BU", r.kode_bu], ["Nama BU", r.nama_bu], ["Kategori", kategoriText(r.kategori)], ["Tanggal", formatDateShort(r.tanggal)], ["Catatan", r.catatan || "-", true]])});
}

async function aktDelete(r, done) {
    if (!await confirmDialog({title: "Hapus Aktivitas", message: `${jenisLabel(r.jenis)} ${r.nama_bu} tanggal ${formatDate(r.tanggal)} akan dihapus.`, confirmText: "Hapus", tone: "danger"})) return;
    try { await api(`/api/aktivitas/${r.id}`, {method: "DELETE"}); toast("Aktivitas dihapus."); done(); }
    catch (e) { toast(e.message, "error"); }
}

// Form Tambah/Ubah aktivitas. r = null untuk Tambah.
function aktForm(jenis, r, done) {
    const A = AKT[jenis];
    const opt = b => ({value: b.kode_bu, label: `${b.kode_bu} · ${b.nama_bu}`, kategori: b.kategori});
    let picked = r ? opt(r) : null;
    const kategori = textField("Kategori", r ? kategoriText(r.kategori) : "", {disabled: true});
    // Opsi BU dari server; kategori ikut BU terpilih.
    let lastOpts = picked ? [picked] : [];
    const origSearch = q => api("/api/aktivitas/bu", {query: {tahun: App.year, q}}).then(x => (lastOpts = x.rows.map(opt)));
    const buField = combobox({label: "BU", placeholder: "Pilih BU", allLabel: null, value: r?.kode_bu || "", options: lastOpts, search: origSearch,
        onChange: v => { picked = lastOpts.find(o => o.value === v) || null; kategori.input.value = picked ? kategoriText(picked.kategori) : ""; buErr(""); }});
    buField.insertAdjacentHTML("beforeend", '<p class="p-hint" role="alert" hidden></p>');
    const buErr = msg => { buField.classList.toggle("p-field-error", !!msg); const h = $(".p-hint", buField); h.hidden = !msg; h.textContent = msg; };
    const tanggal = textField("Tanggal", r?.tanggal || "", {type: "date"});
    const jamOpts = v => [...new Set([...JAM, ...(v ? [v] : [])])].sort();
    const mulai = A.jam && selectField({label: "Jam Mulai", options: jamOpts(r?.jam_mulai), placeholder: "Pilih jam", value: r?.jam_mulai || ""});
    const selesai = A.jam && selectField({label: "Jam Selesai", options: jamOpts(r?.jam_selesai), placeholder: "Pilih jam", value: r?.jam_selesai || ""});
    const hasil = A.hasil && radioField(A.hasilLabel, A.hasil, r?.hasil || "");
    const catatan = textareaField("Catatan", r?.catatan || "", {placeholder: "Tulis catatan di sini."});
    const jamErr = document.createElement("p");
    jamErr.className = "p-hint p-error-text"; jamErr.setAttribute("role", "alert"); jamErr.hidden = true;
    const setJamErr = msg => { jamErr.hidden = !msg; jamErr.textContent = msg || ""; [mulai, selesai].forEach(f => f && $(".p-control", f).classList.toggle("is-error", !!msg)); };
    const form = document.createElement("div");
    form.className = "p-form";
    const row = Object.assign(document.createElement("div"), {className: A.jam ? "p-form-grid p-form-grid-3" : "p-form-grid"});
    row.append(tanggal, ...(A.jam ? [mulai, selesai] : []));
    form.append(buField, kategori, row, ...(A.jam ? [jamErr] : []), ...(hasil ? [hasil] : []), catatan);
    openModal({title: `${r ? "Ubah" : "Tambah"} ${A.title}`, size: "md", body: form, footer: [
        {label: "Batal", kind: "secondary"},
        {label: "Simpan", onClick: async () => {
            buErr(""); tanggal.error(""); setJamErr(""); hasil?.error("");
            let bad = false;
            if (!buField.value) { buErr("Pilih BU."); bad = true; }
            if (!tanggal.input.value) { tanggal.error("Isi tanggal."); bad = true; }
            const jm = mulai && $("select", mulai).value, js = selesai && $("select", selesai).value;
            if (A.jam && (!jm || !js)) { setJamErr("Jam mulai dan Jam selesai wajib diisi."); bad = true; }
            else if (A.jam && js <= jm) { setJamErr("Jam selesai harus setelah Jam mulai."); bad = true; }
            if (bad) return false;
            const body = {kode_bu: buField.value, tanggal: tanggal.input.value, catatan: catatan.input.value.trim(),
                ...(A.jam ? {jam_mulai: jm, jam_selesai: js} : {}), ...(hasil ? {hasil: hasil.value || null} : {})};
            try { await api(r ? `/api/aktivitas/${r.id}` : "/api/aktivitas", {method: r ? "PUT" : "POST", body: r ? body : {jenis, ...body}}); }
            catch (e) {
                if (e.status !== 422) { toast(e.message, "error"); return false; }
                const list = Array.isArray(e.detail) ? e.detail.map(x => x?.msg ?? x) : [e.message];
                list.forEach(m => /^BU /.test(m) ? buErr(m) : /Jam/.test(m) ? setJamErr(m) : /hasil/i.test(m) && hasil ? hasil.error(m) : /tanggal/i.test(m) ? tanggal.error(m) : toast(m, "error"));
                return false;
            }
            toast(r ? "Aktivitas disimpan." : `${A.title} ditambahkan.`);
            if (!r) AktState.bulan[App.year] = MONTHS[Number(tanggal.input.value.slice(5, 7)) - 1] || AktState.bulan[App.year];
            done();
        }},
    ]});
}

// Catatan perubahan (superadmin): siapa menambah, mengubah, atau menghapus aktivitas dan BU.
function aktLogModal() {
    const objek = {aktivitas: "Aktivitas", bu_l2: "BU L2", bu_l3: "BU L3"};
    const t = dataTable({pageSize: 10, sizes: [10, 20, 50], sort: "waktu", columns: [
        {key: "waktu", label: "Waktu", width: 190, render: r => formatDateTime(r.waktu)},
        {key: "username", label: "Pengguna", width: 160},
        {key: "aksi", label: "Aksi", width: 100, render: r => r.aksi[0].toUpperCase() + r.aksi.slice(1)},
        {key: "objek", label: "Objek", width: 110, render: r => objek[r.objek] || r.objek},
        {key: "kode_bu", label: "Kode BU", width: 110, render: r => r.kode_bu || "-"},
        {key: "data", label: "Isi", sortable: false, render: r => { const d = r.data || {}; const s = [d.jenis && jenisLabel(d.jenis), d.nama_bu, d.tanggal && formatDate(d.tanggal), d.hasil, d.bulan && `Seluruh bulan ${d.bulan} ${d.tahun ?? ""}`.trim(), r.objek === "bu_l3" && !r.kode_bu && d.tahun && `Seluruh daftar L3 ${d.tahun}`, d.baris != null && `${formatNumber(d.baris)} baris`].filter(Boolean).join(" · "); return html`<span class="p-truncate" title="${s}">${s || "-"}</span>`; }},
    ], emptyTitle: "Belum ada catatan perubahan"});
    t.setLoading();
    openModal({title: "Catatan Perubahan", size: "lg", body: card({body: t})});
    api("/api/aktivitas/log").then(r => t.setRows(r.rows)).catch(e => t.setError(e));
}
