// Badan Usaha → Aktivitas (Pemeriksaan Kantor, Pemeriksaan Lapangan, SKK, Lapse). Daftar dikelompokkan dan dipaging di server.
const AKT = {
    kantor: {title: "Pemeriksaan Kantor", desc: "BU diundang ke kantor BPJS Kesehatan untuk diperiksa kepatuhannya.", hasil: ["Hadir", "Tidak hadir"], hasilLabel: "Kehadiran", filter: [["hadir", "Hadir"], ["tidak_hadir", "Tidak hadir"]], surat: true, jam: true},
    lapangan: {title: "Pemeriksaan Lapangan", desc: "Petugas datang ke kantor BU untuk memeriksa kepatuhannya.", hasil: ["Ditemukan", "Tidak ditemukan"], hasilLabel: "Ditemukan", filter: [["ya", "Ditemukan"], ["tidak", "Tidak ditemukan"]], surat: true},
    skk: {title: "SKK", desc: "BU diundang ke kegiatan khusus bersama kejaksaan.", hasil: ["Hadir", "Tidak hadir"], hasilLabel: "Kehadiran"},
    lapse: {title: "Lapse", desc: "Pengajuan penutupan BU. Satu BU bisa diajukan lebih dari sekali dalam setahun."},
};
// Ikon per jenis aktivitas: menu pantau dan kartu Monitoring Aktivitas.
const AKT_ICON = {lapangan: "map-pin", kantor: "briefcase", skk: "building-skk", lapse: "building-lapse"};
// Pilihan jam per 30 menit (Pemeriksaan Kantor).
const JAM = Array.from({length: 25}, (_, i) => `${String(6 + Math.floor(i / 2)).padStart(2, "0")}:${i % 2 ? "30" : "00"}`);
// bulan: pilihan untuk Bulan Rencana per tahun; aktif: filter Bulan halaman Aktivitas yang sedang tampil (dibawa saat ganti Tahun).
const AktState = {bulan: {}, aktif: null};
// Bulan bawaan Rencana (bila belum ada bulan dipilih): bulan ini (WIB) untuk tahun berjalan, selain itu Desember.
function aktBulanDefault() {
    const now = new Date(new Date().toLocaleString("en-US", {timeZone: "Asia/Jakarta"}));
    return Number(App.year) === now.getFullYear() ? MONTHS[now.getMonth()] : MONTHS[11];
}
const waktuText = r => r.jam_mulai ? `${r.jam_mulai.replace(":", ".")} - ${(r.jam_selesai || "").replace(":", ".")}` : "-";

function renderAktivitas(jenis) {
    return (content, params) => {
        const A = AKT[jenis];
        const keep = App.yearSwitch && AktState.aktif?.jenis === jenis ? AktState.aktif.bulan : "";
        let bulan = keep, cek = !!keep, q = params.q || "", hasil = "", rows = [];
        // Cari/bulan/filter hanya kembali ke halaman 1; centang (per aktivitas_terakhir_id) bertahan: lepas hanya setelah aksi berhasil, "Hapus pilihan", atau pindah Tahun/jenis (render ulang).
        const refilter = () => table.reload();
        // Buka halaman selalu "Semua bulan" (value ""), tidak disimpan ke AktState.bulan; bulan yang dipilih disimpan untuk Bulan Rencana.
        AktState.aktif = {jenis, bulan};
        const bulanSel = selectField({label: "Bulan", options: [{value: "", label: "Semua bulan"}, ...MONTHS], value: bulan, onChange: v => { bulan = AktState.aktif.bulan = v; if (v) AktState.bulan[App.year] = v; refilter(); }});
        const canU = Session.can("aktivitas", "ubah"), canH = Session.can("aktivitas", "hapus");
        const grouped = jenis === "lapangan" || jenis === "kantor";
        const bulk = grouped && canU;
        const afterBulk = () => { sel.clear(); table.reload(false); };
        // Selalu tampil (item nonaktif bila belum ada centang) supaya halaman tidak bergeser saat mencentang.
        const aksi = bulk && aksiButton(() => {
            const n = sel.size, c = t => n ? `${t} (${n})` : t;
            return [
                {label: c(`Isi ${A.hasilLabel}`), disabled: !n, onClick: () => aktBulanModal(jenis, "hasil", sel.keys.map(Number), afterBulk)},
                {label: c("Ubah Jadwal"), disabled: !n, onClick: () => aktBulanModal(jenis, "jadwal", sel.keys.map(Number), afterBulk)},
                {label: "Hapus pilihan", disabled: !n, onClick: () => sel.clear()},
            ];
        });
        const head = pageHead(A.title, A.desc, [
            Session.user.jenis === "superadmin" && button("Catatan perubahan", {kind: "secondary", iconName: "history", onClick: () => aktLogModal()}),
            Session.can("aktivitas", "tambah") && button("Tambah aktivitas", {onClick: () => aktForm(jenis, null, reload)}),
        ]);
        // Tambah/ubah/hapus aktivitas bisa mengganti "pemeriksaan terakhir" sebuah BU, jadi id yang tersimpan tidak lagi valid: pilihan dilepas.
        const reload = () => { sel?.clear(); table.reload(false); };
        const lapseActs = r => [
            {label: "Lihat", onClick: () => aktDetailModal(jenis, r)},
            canU && {label: "Ubah", onClick: () => aktForm(jenis, r, reload)},
            canH && {label: "Hapus", danger: true, onClick: () => aktDelete(r, reload)},
        ];
        const lihat = r => [{label: "Lihat rincian", icon: "eye", onClick: () => aktRincianModal(jenis, r, reload)}];
        const base = [
            {key: "kode_bu", label: "Kode BU", width: 110},
            {key: "nama_bu", label: "Nama BU"},
            {key: "kategori", label: "Kategori", width: 100, sortable: false, render: r => kategoriBadges(r.kategori)},
        ];
        const check = r => html`<input type="checkbox" class="p-check-input" data-id="${r.aktivitas_terakhir_id}" aria-label="Pilih ${r.nama_bu}"${sel?.has(r) ? raw(" checked") : ""}>`;
        const cols = grouped ? [
            bulk && {key: "_pick", label: raw('<input type="checkbox" class="p-check-input" data-all aria-label="Pilih semua di halaman ini">'), width: 44, sortable: false, render: check},
            ...base.map(c => c.key === "kode_bu" ? {...c, width: 104} : c.key === "kategori" ? {...c, width: 100} : c), // sempit: kolom centang + tanggal panjang + "Perlu diisi" harus muat di 1280
            {key: "hasil", label: A.hasilLabel, width: 136, render: r => hasilBadge({jenis, hasil: r.hasil_terakhir, perlu_diisi: r.perlu_diisi})},
            {key: "tanggal", label: "Tanggal Terakhir", width: 300, render: r => html`${formatDateLong(r.tanggal_terakhir)}${r.perlu_diisi ? html` <span class="p-badge p-badge-warning" title="Ada pemeriksaan yang hasilnya belum diisi">Perlu diisi</span>` : ""}`},
            {key: "_aksi", label: "Aksi", center: true, width: 56, sortable: false, render: r => rowActions(lihat(r)), mount: (td, r) => bindRowActions(td, lihat(r))},
        ].filter(Boolean) : jenis === "skk" ? [...base,
            {key: "semester", label: "Kegiatan", width: 112, sortable: false, render: r => `Semester ${r.semester}`},
            {key: "tanggal", label: "Tanggal Kegiatan", width: 224, render: r => formatDateLong(r.tanggal)},
            {key: "hasil", label: "Kehadiran", width: 130, sortable: false, render: r => hasilBadge(r)},
            {key: "_aksi", label: "Aksi", center: true, width: 72, sortable: false, render: r => rowActions(lihat(r)), mount: (td, r) => bindRowActions(td, lihat(r))},
        ] : [...base,
            {key: "tanggal", label: "Tanggal", width: 224, render: r => formatDateLong(r.tanggal)},
            {key: "catatan", label: "Catatan", sortable: false, render: r => html`<span class="p-truncate" title="${r.catatan || ""}">${r.catatan || "-"}</span>`},
            {key: "_aksi", label: "Aksi", center: true, width: 72, sortable: false, render: r => rowActions(lapseActs(r)), mount: (td, r) => bindRowActions(td, lapseActs(r))},
        ];
        const table = dataTable({columns: cols, noWidth: 52, sort: "tanggal", dir: "desc", lazy: true,
            emptyTitle: () => q || kategori || hasil ? "Tidak ada data yang cocok" : `Belum ada ${A.title} ${bulan ? "di bulan ini" : `di ${App.year}`}`,
            emptyDesc: () => q || kategori || hasil ? "Ubah kata kunci atau filter." : "Pilih bulan lain atau ubah kata kunci.",
            fetch: async ({page, size, sort, dir, signal}) => {
                // Bulan dibawa dari Tahun sebelumnya tapi belum ada aktivitas jenis ini di bulan itu: kembali ke Semua bulan.
                if (cek) {
                    const t = await api("/api/aktivitas", {signal, query: {jenis, tahun: App.year, bulan, size: 1}});
                    cek = false;
                    if (!t.total) { bulan = AktState.aktif.bulan = ""; $("select", bulanSel).value = ""; }
                }
                const r = await api("/api/aktivitas", {signal, query: {jenis, tahun: App.year, bulan, q, kategori, hasil, sort, dir, page, size}});
                rows = r.rows || [];
                return r;
            }});
        if (grouped) $(".p-table", table).classList.add("p-table-tight");
        const sel = bulk ? rowSelection({root: table, rows: () => rows, keyOf: r => r.aktivitas_terakhir_id}) : null;
        const search = searchField({placeholder: "Cari nama BU atau Kode BU", value: q, onInput: v => { q = v; refilter(); }});
        let kategori = "";
        const katSel = selectField({label: "Kategori", options: ["L2", "L3", "Lainnya"], placeholder: "Semua kategori", onChange: v => { kategori = v; refilter(); }});
        // Filter hasil terakhir tiap BU (Lapangan: Ditemukan, Kantor: Kehadiran).
        const hasilSel = grouped && selectField({label: A.hasilLabel, options: [...A.filter, ["belum", "Belum diisi"]].map(([value, label]) => ({value, label})), placeholder: "Semua", onChange: v => { hasil = v; refilter(); }});
        const bar = toolbar([search, bulanSel, katSel, hasilSel], bulk ? [aksi] : []);
        if (bulk) bar.classList.add("p-toolbar-aksi");
        content.append(head, card({title: `Daftar ${A.title}`, toolbar: bar, body: table}));
        sel?.sync();
        table.reload();
    };
}

// Ubah massal pemeriksaan terakhir tiap BU yang dicentang (PUT /api/aktivitas/bulk). mode: "hasil" (Isi Ditemukan/Kehadiran) atau "jadwal" (Ubah Jadwal).
function aktBulanModal(jenis, mode, ids, done) {
    const A = AKT[jenis], jadwal = mode === "jadwal";
    const hasil = jadwal ? null : radioField(A.hasilLabel, [...A.hasil, "Belum diisi"]);
    const tanggal = jadwal ? textField("Tanggal", "", {type: "date"}) : null;
    const mulai = jadwal && A.jam ? selectField({label: "Jam Mulai", options: JAM, placeholder: "Pilih jam"}) : null;
    const selesai = jadwal && A.jam ? selectField({label: "Jam Selesai", options: JAM, placeholder: "Pilih jam"}) : null;
    const jamErr = Object.assign(document.createElement("p"), {className: "p-hint p-error-text", role: "alert", hidden: true});
    const setJamErr = msg => { jamErr.hidden = !msg; jamErr.textContent = msg || ""; [mulai, selesai].forEach(f => f && $(".p-control", f).classList.toggle("is-error", !!msg)); };
    [mulai, selesai].forEach(f => f?.addEventListener("change", () => setJamErr("")));
    const info = document.createElement("div");
    info.innerHTML = String(html`<p>${formatNumber(ids.length)} BU dipilih. Perubahan berlaku untuk pemeriksaan terakhir tiap BU.</p>${jadwal ? html`<p class="p-hint">Surat yang sudah dibuat tidak ikut berubah.</p>` : ""}`);
    const box = errBox();
    const body = document.createElement("div");
    body.className = "p-form";
    if (jadwal && A.jam) { const g = Object.assign(document.createElement("div"), {className: "p-form-grid p-form-grid-3"}); g.append(tanggal, mulai, selesai); body.append(info, g, jamErr, box); }
    else body.append(info, hasil || tanggal, box);
    openModal({title: `${jadwal ? "Ubah Jadwal" : `Isi ${A.hasilLabel}`} ${formatNumber(ids.length)} BU`, size: "md", body, footer: [
        {label: "Batal", kind: "secondary"},
        {label: "Simpan", onClick: async () => {
            box.set(""); hasil?.error(""); tanggal?.error(""); setJamErr("");
            const payload = {ids}, tgl = tanggal?.input.value, jm = mulai && $("select", mulai).value, js = selesai && $("select", selesai).value;
            let bad = false;
            if (hasil) { if (!hasil.value) { hasil.error(`Pilih ${A.hasilLabel.toLowerCase()}.`); bad = true; } else payload.hasil = hasil.value === "Belum diisi" ? null : hasil.value; }
            if (jadwal) {
                if (!tgl && !jm && !js) { tanggal.error("Isi tanggal."); bad = true; }
                if (tgl) payload.tanggal = tgl;
                if (jm || js) {
                    if (!jm || !js) { setJamErr("Jam mulai dan Jam selesai diisi bersama."); bad = true; }
                    else if (js <= jm) { setJamErr("Jam selesai harus setelah Jam mulai."); bad = true; }
                    else Object.assign(payload, {jam_mulai: jm, jam_selesai: js});
                }
            }
            if (bad) return false;
            try {
                const r = await api("/api/aktivitas/bulk", {method: "PUT", body: payload});
                toast(`${formatNumber(r.diubah)} aktivitas diperbarui.`);
            } catch (e) {
                if (e.status !== 422) { toast(e.message, "error"); return false; }
                box.set("Belum bisa disimpan. Tidak ada yang berubah.", errMessages(e)); return false;
            }
            done();
        }},
    ]});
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
        {key: "tanggal", label: "Tanggal", width: 224, render: r => formatDateLong(r.tanggal)},
        jenis === "skk" && {key: "semester", label: "Kegiatan", width: 110, render: r => `Semester ${r.semester}`},
        A.jam && {key: "jam_mulai", label: "Waktu", width: 120, render: r => waktuText(r)},
        {key: "hasil", label: A.hasilLabel, width: 144, sortable: false, render: r => hasilBadge(r)},
        A.surat && {key: "surat", label: "Nomor Surat", width: 140, sortable: false, render: r => r.surat?.nomor || "-"},
        {key: "catatan", label: "Catatan", sortable: false, render: r => html`<span class="p-truncate" title="${r.catatan || ""}">${r.catatan || "-"}</span>`},
        {key: "_aksi", label: "Aksi", center: true, width: 64, sortable: false, render: r => acts(r).length ? html`<button type="button" class="p-icon-btn" title="Aksi" aria-label="Aksi" aria-haspopup="menu" aria-expanded="false">${icon("more-vertical")}</button>` : "-",
            mount: (td, r) => $("button", td)?.addEventListener("click", e => openMenu(e.currentTarget, acts(r)))},
    ].filter(Boolean), emptyTitle: "Tidak ada aktivitas lagi untuk BU ini"});
    const body = document.createElement("div");
    body.className = "p-form";
    body.append(info, card({body: t}));
    let changed = false;
    async function refresh() {
        changed = true;
        t.setLoading();
        try {
            const r = await api("/api/aktivitas/rincian", {query: {jenis, kode_bu: bu.kode_bu, tahun: App.year}});
            setInfo(r.rows.length);
            t.setRows(r.rows);
        } catch (e) { t.setError(e, refresh); }
    }
    const modal = openModal({title: `Rincian ${A.title}`, size: "lg", body, onClose: () => changed && onChange()});
    refresh().then(() => { changed = false; });
    return modal;
}

// Modal Lihat satu aktivitas (Lapse).
function aktDetailModal(jenis, r) {
    return openModal({title: `Detail ${AKT[jenis].title}`, size: "md", body: descGrid([["Kode BU", r.kode_bu], ["Nama BU", r.nama_bu], ["Kategori", kategoriText(r.kategori)], ["Tanggal", formatDateLong(r.tanggal)], ["Catatan", r.catatan || "-", true]])});
}

async function aktDelete(r, done) {
    if (!await confirmDialog({title: "Hapus Aktivitas", message: `${jenisLabel(r.jenis)} ${r.nama_bu} tanggal ${formatDateLong(r.tanggal)} akan dihapus.`, confirmText: "Hapus"})) return;
    try { await api(`/api/aktivitas/${r.id}`, {method: "DELETE"}); toast("Aktivitas dihapus."); done(); }
    catch (e) { toast(e.message, "error"); }
}

// Form Tambah/Ubah aktivitas. r = null untuk Tambah.
// Kategori Badan Usaha dan Bulan Tagih hanya penyaring daftar BU; tidak ikut dikirim ke server.
const AKT_KATEGORI = [{value: "l2", label: "L2"}, {value: "l3", label: "L3"}, {value: "ppu_bu", label: "PPU BU"}];
// Ganti isi Select yang sudah dibungkus enhanceSelect, lalu sinkronkan tampilannya.
function resetSelect(field, options, {value = "", placeholder, disabled = false} = {}) {
    const sel = $("select", field);
    sel.replaceChildren(...(placeholder !== undefined ? [new Option(placeholder, "")] : []), ...options.map(o => new Option(o.label ?? o, o.value ?? o)));
    sel.dataset.placeholder = "";
    sel.disabled = disabled; sel.value = value;
}
async function aktForm(jenis, r, done) {
    const A = AKT[jenis];
    // Ubah: kategori dan bulan asal BU dari server; null bila tak ada, BU tetap terpilih agar masih bisa disimpan.
    let asal = null;
    if (r) { try { asal = await api("/api/aktivitas/bu/asal", {query: {tahun: App.year, kode_bu: r.kode_bu}}); } catch { asal = null; } }
    const legacy = () => !!r && !asal?.kategori && buField.value === r.kode_bu;
    let kat = asal?.kategori || "", bln = asal?.bulan || "";
    const kategoriF = selectField({label: "Kategori Badan Usaha", options: AKT_KATEGORI, placeholder: "Pilih kategori", value: kat, onChange: v => { kat = v; bln = ""; clearBu(); loadBulan(); katErr(""); blnErr(""); }});
    const bulanF = selectField({label: "Bulan Tagih", options: [], placeholder: "Pilih bulan", onChange: v => { bln = v; clearBu(); blnErr(""); }});
    const katErr = kategoriF.error, blnErr = bulanF.error;
    const getBulan = latestRequest();
    async function loadBulan(keep = "") {
        if (kat === "l3") { resetSelect(bulanF, [{value: "", label: "-"}], {disabled: true}); syncBu(); return; }
        if (!kat) { resetSelect(bulanF, [], {placeholder: "Pilih bulan", disabled: true}); syncBu(); return; }
        resetSelect(bulanF, [], {placeholder: "Pilih bulan", disabled: true}); syncBu();
        try {
            const x = await getBulan("/api/aktivitas/bulan", {query: {tahun: App.year, kategori: kat}});
            const list = (Array.isArray(x) ? x : x.rows ?? x.bulan ?? []).map(m => typeof m === "string" ? m : m.bulan ?? m.value);
            if (keep && !list.includes(keep)) list.push(keep);
            resetSelect(bulanF, list, {placeholder: "Pilih bulan", value: keep});
            bln = keep;
        } catch (e) { if (!isAbort(e)) toast(e.message, "error"); }
        syncBu();
    }
    const opt = b => ({value: b.kode_bu, label: `${b.kode_bu} · ${b.nama_bu}`});
    const buSearch = q => api("/api/aktivitas/bu", {query: {tahun: App.year, kategori: kat, bulan: kat === "l3" ? "" : bln, q}}).then(x => x.rows.map(opt));
    const buField = combobox({label: "Badan Usaha", placeholder: "Pilih Badan Usaha", allLabel: null, value: r?.kode_bu || "", options: r ? [opt(r)] : [], search: buSearch, onChange: () => buErr("")});
    const buErr = buField.error;
    const clearBu = () => { buField.setValue(""); buField.setOptions([]); buErr(""); syncBu(); };
    const syncBu = () => buField.setDisabled(!kat || (kat !== "l3" && !bln));
    loadBulan(bln);
    syncBu();
    const tanggal = textField("Tanggal", r?.tanggal || "", {type: "date"});
    const jamOpts = v => [...new Set([...JAM, ...(v ? [v] : [])])].sort();
    const mulai = A.jam && selectField({label: "Jam Mulai", options: jamOpts(r?.jam_mulai), placeholder: "Pilih jam", value: r?.jam_mulai || ""});
    const selesai = A.jam && selectField({label: "Jam Selesai", options: jamOpts(r?.jam_selesai), placeholder: "Pilih jam", value: r?.jam_selesai || ""});
    const hasil = A.hasil && radioField(A.hasilLabel, A.hasil, r?.hasil || "");
    const catatan = textareaField("Catatan", r?.catatan || "", {placeholder: "Tulis catatan di sini."});
    const jamErr = document.createElement("p");
    jamErr.className = "p-hint p-error-text"; jamErr.setAttribute("role", "alert"); jamErr.hidden = true;
    const setJamErr = msg => { jamErr.hidden = !msg; jamErr.textContent = msg || ""; [mulai, selesai].forEach(f => f && $(".p-control", f).classList.toggle("is-error", !!msg)); };
    [mulai, selesai].forEach(f => f?.addEventListener("change", () => setJamErr("")));
    const form = document.createElement("div");
    form.className = "p-form";
    const asalRow = Object.assign(document.createElement("div"), {className: "p-form-grid"});
    asalRow.append(kategoriF, bulanF);
    // Tanggal selebar form; hanya Kantor memakai satu baris Tanggal | Jam Mulai | Jam Selesai.
    const waktu = A.jam ? Object.assign(document.createElement("div"), {className: "p-form-grid p-form-grid-3"}) : tanggal;
    if (A.jam) waktu.append(tanggal, mulai, selesai);
    form.append(asalRow, buField, waktu, ...(A.jam ? [jamErr] : []), ...(hasil ? [hasil] : []), catatan);
    openModal({title: `${r ? "Ubah" : "Tambah"} ${A.title}`, size: "md", body: form, footer: [
        {label: "Batal", kind: "secondary"},
        {label: "Simpan", onClick: async () => {
            katErr(""); blnErr(""); buErr(""); tanggal.error(""); setJamErr(""); hasil?.error("");
            let bad = false;
            if (!legacy()) {
                if (!kat) { katErr("Pilih kategori."); bad = true; }
                if (kat !== "l3" && !bln) { blnErr("Pilih bulan tagih."); bad = true; }
            }
            if (!buField.value) { buErr("Pilih Badan Usaha."); bad = true; }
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
    const load = () => api("/api/aktivitas/log").then(r => t.setRows(r.rows)).catch(e => t.setError(e, load));
    load();
}

// ---------- Monitoring Aktivitas (GET /api/aktivitas/monitoring) ----------
const AKT_MON_COLOR = {lapangan: "--pantau-chart-tagihan", kantor: "--pantau-chart-pembayaran", skk: "--pantau-chart-sisa", lapse: "--pantau-chart-lapse"};

function renderAktivitasMonitoring(content) {
    let from, to, data, chart;
    const head = pageHead("Monitoring Aktivitas", "Jumlah aktivitas per jenis, hasil pemeriksaan, dan rencana pemeriksaan pada rentang bulan.");
    const body = Object.assign(document.createElement("div"), {style: "display:flex;flex-direction:column;gap:24px"});
    content.append(head, body);
    const clean = () => { chart?.destroy(); chart = null; };
    const get = latestRequest();
    async function load() {
        clean();
        body.replaceChildren(metricCards(Object.keys(AKT).map(j => ({icon: AKT_ICON[j], label: ""}))), skeletonCard(""));
        try { data = await get("/api/aktivitas/monitoring", {query: {tahun: App.year, dari: from, sampai: to}}); }
        catch (e) { if (!isAbort(e)) body.replaceChildren(errorState(e, load)); return; }
        if (!from) {
            [from, to] = Period.get("aktivitas", data.months || [], [data.dari, data.sampai]);
            if (from !== data.dari || to !== data.sampai) return load();
        }
        if (!$(".p-page-actions", head)) {
            head.append(periodFilter({months: data.months?.length ? data.months : MONTHS, from, to, onChange: (a, b) => { from = a; to = b; Period.set("aktivitas", a, b); load(); }}));
        }
        draw();
    }
    const group = (title, items) => {
        const el = Object.assign(document.createElement("div"), {className: "p-section"});
        el.append(Object.assign(document.createElement("h4"), {className: "p-label", textContent: title}), metricCards(items.map(([ic, label, v, tone]) => ({icon: ic, tone, label, value: formatNumber(v)}))));
        return el;
    };
    function draw() {
        clean();
        const note = `Rentang ${periodShort(from, to, App.year)}`, jenis = Object.keys(AKT);
        const section = (title, ...kids) => { const el = Object.assign(document.createElement("section"), {className: "p-section"}); el.append(Object.assign(document.createElement("h3"), {className: "p-section-title", textContent: title}), ...kids); return el; };
        body.replaceChildren(metricCards(jenis.map(j => ({icon: AKT_ICON[j], label: AKT[j].title, value: formatNumber(data.per_jenis?.[j]), note}))));
        const h = data.hasil || {}, L = h.lapangan || {}, K = h.kantor || {}, R = data.rencana || {};
        body.append(
            section("Hasil Pemeriksaan",
                group("Pemeriksaan Kantor", [["user-check", "Hadir", K.hadir, "success"], ["user-alert", "Tidak hadir", K.tidak_hadir], ["hourglass", "Belum diisi", K.belum, "warning"]]),
                group("Pemeriksaan Lapangan", [["check-circle", "Ditemukan", L.ya, "success"], ["x-circle", "Tidak ditemukan", L.tidak], ["hourglass", "Belum diisi", L.belum, "warning"]])),
            section("Rencana vs Realisasi", metricCards([
                {icon: "calendar", label: "Total Rencana", value: formatNumber(R.total), note},
                {icon: "check-circle", tone: "success", label: "Sudah Diperiksa", value: formatNumber(R.sudah), note: "Punya minimal satu aktivitas"},
                {icon: "hourglass", tone: "warning", label: "Belum Diperiksa", value: formatNumber(R.belum), note: "Belum punya aktivitas"}])));
        // Grafik paling bawah: semua kartu angka di atas.
        const canvas = document.createElement("canvas");
        canvas.setAttribute("role", "img"); canvas.setAttribute("aria-label", "Jumlah Aktivitas per Bulan");
        const box = Object.assign(document.createElement("div"), {className: "p-chart"}), cb = Object.assign(document.createElement("div"), {className: "p-card-body"});
        cb.style.cssText = "display:flex;flex-direction:column;gap:8px";
        const rows = data.per_bulan || [];
        body.append(card({title: "Jumlah Aktivitas per Bulan", body: cb}));
        if (!rows.some(r => jenis.some(j => r[j]))) cb.append(emptyState({title: "Belum ada aktivitas pada periode ini", desc: "Ubah rentang bulan di atas."}));
        else {
            box.append(canvas); cb.append(box);
            const series = jenis.map(j => ({label: AKT[j].title, color: AKT_MON_COLOR[j], data: rows.map(r => r[j] || 0)}));
            chart = lineChart(canvas, {labels: rows.map(r => r.bulan.slice(0, 3)), series, money: false});
            cb.append(chartLegend(chart, series));
        }
    }
    load();
    return clean;
}
