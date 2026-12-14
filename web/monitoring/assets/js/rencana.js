// Badan Usaha → Aktivitas → Rencana Pemeriksaan: BU yang direncanakan diperiksa per Bulan Rencana (API /api/rencana).
// Satu baris = satu BU di satu Bulan Rencana; Periksa mengubahnya menjadi draft atau langsung membuat aktivitas.
const RENCANA_KAT = Object.fromEntries(AKT_KATEGORI.map(k => [k.value, k.label]));
const RENCANA_JENIS = [
    {value: "lapangan", label: "Pemeriksaan Lapangan"},
    {value: "kantor", label: "Pemeriksaan Kantor"},
    {value: "skk", label: "SKK"},
    {value: "lapse", label: "Lapse"},
];
const RENCANA_TAMPIL = 200; // baris yang digambar di modal Tambah; sisanya lewat Cari
const jenisPendek = v => ({lapangan: "Lapangan", kantor: "Kantor", skk: "SKK", lapse: "Lapse"}[v] || v);
const bulanTagihText = r => r.kategori === "l3" || !r.bulan_tagih?.length ? "-" : r.bulan_tagih.map(b => MONTHS_SHORT[MONTHS.indexOf(b)] || b).join(", ");
const errMessages = e => Array.isArray(e.detail) ? e.detail.map(x => x?.msg ?? x) : [e.message];

// Kotak galat di dalam modal: ringkasan + daftar (satu pesan per BU/baris).
function errBox() {
    const el = document.createElement("div");
    el.className = "p-alert p-alert-error"; el.setAttribute("role", "alert"); el.hidden = true;
    el.set = (summary, list = []) => {
        el.hidden = !summary;
        el.innerHTML = summary ? String(html`<div><p>${summary}</p>${list.length ? html`<ul class="p-alert-list">${list.map(m => html`<li>${m}</li>`)}</ul>` : ""}</div>`) : "";
    };
    return el;
}

// Kolom Pemeriksaan: jenis tanpa tanggal (tanggal ada di Detail Rencana); satu lencana per aktivitas.
function rencanaStatus(r) {
    if (r.status === "dijadwalkan") return html`<span class="p-badges p-badges-stack">${r.aktivitas.map(a => statusBadge(jenisPendek(a.jenis), "success"))}</span>`;
    if (r.status === "draft") return statusBadge(`Draft · ${jenisPendek(r.jenis)}`, "warning");
    return html`<span class="p-badge">Belum direncanakan</span>`;
}
// Tanggal tiap aktivitas + jenisnya ("18 Des 2026 · Lapangan"); draft memakai tanggal draft; kosong = [].
const rencanaTanggal = r => (r.status === "dijadwalkan" ? r.aktivitas : r.tanggal ? [{tanggal: r.tanggal, jenis: r.jenis}] : []).map(a => [formatDateLong(a.tanggal), a.jenis && jenisPendek(a.jenis)].filter(Boolean).join(" · "));
// Kolom Tanggal Pemeriksaan: tanggal tiap aktivitas (format panjang) satu per baris sejajar lencananya di kolom Pemeriksaan; draft memakai tanggal draft; "-" bila tidak ada.
const rencanaTanggalCell = r => {
    const list = (r.status === "dijadwalkan" ? r.aktivitas.map(a => a.tanggal) : r.tanggal ? [r.tanggal] : []).map(formatDateLong);
    return list.length < 2 ? list[0] || "-" : html`<span class="p-badges p-badges-stack">${list.map(t => html`<span class="p-stack-line">${t}</span>`)}</span>`;
};
const rupiahOrDash = v => v == null ? "-" : formatRupiah(v);

function renderRencana(content, params) {
    const canT = Session.can("aktivitas", "tambah"), canU = Session.can("aktivitas", "ubah"), canH = Session.can("aktivitas", "hapus");
    let bulan = AktState.bulan[App.year] || aktBulanDefault(), q = params.q || "", kategori = "", status = "", rows = [];
    const picked = new Set();
    const get = latestRequest();

    const periksaBtn = button("Periksa terpilih", {kind: "secondary", onClick: () => rencanaPeriksa(rows.filter(r => picked.has(r.id)), load)});
    const head = pageHead("Rencana Pemeriksaan", "BU yang direncanakan diperiksa pada Bulan Rencana, sebelum jenis pemeriksaan dan tanggalnya pasti.", [
        (canT || canU) && periksaBtn,
        canT && button("Tambah BU", {onClick: () => rencanaTambah(bulan, load)}),
    ]);
    const syncPick = () => {
        const all = $("[data-all]", table);
        if (all) { all.checked = rows.length > 0 && rows.every(r => picked.has(r.id)); all.indeterminate = !all.checked && rows.some(r => picked.has(r.id)); all.disabled = !rows.length; }
        periksaBtn.disabled = !picked.size;
        $("span", periksaBtn).textContent = picked.size ? `Periksa terpilih (${picked.size})` : "Periksa terpilih";
    };
    const acts = r => [
        {label: "Lihat", onClick: () => rencanaLihat(r, load)},
        (canT || canU) && {label: "Periksa", onClick: () => rencanaPeriksa([r], load)},
        canU && {label: "Ubah", onClick: () => rencanaUbah(r, load)},
        canH && {label: "Hapus", danger: true, onClick: () => rencanaHapus(r, load)},
    ].filter(Boolean);
    const check = r => html`<input type="checkbox" class="p-check-input" data-id="${r.id}" aria-label="Pilih ${r.nama_bu}"${picked.has(r.id) ? raw(" checked") : ""}>`;
    const table = dataTable({pageSize: 20, sizes: [20, 50, 100], sort: "nama_bu", dir: "asc", columns: [
        (canT || canU) && {key: "_pick", label: raw('<input type="checkbox" class="p-check-input" data-all aria-label="Pilih semua rencana">'), width: 44, sortable: false, render: check},
        {key: "kode_bu", label: "Kode BU", width: 100},
        {key: "nama_bu", label: "Nama BU", min: 100, render: r => html`<span class="p-truncate" title="${r.nama_bu}">${r.nama_bu}</span>`},
        {key: "kategori", label: "Kategori", width: 88, render: r => html`<span class="p-badge">${RENCANA_KAT[r.kategori]}</span>`},
        {key: "sisa_piutang", label: "Sisa Piutang", num: true, width: 152, render: r => rupiahOrDash(r.sisa_piutang)},
        {key: "tanggal", label: "Tanggal Pemeriksaan", width: 216, sortable: false, render: rencanaTanggalCell},
        {key: "status", label: "Pemeriksaan", width: 164, sortable: false, render: rencanaStatus},
        {key: "_aksi", label: "Aksi", center: true, width: 56, sortable: false, render: r => rowActions(acts(r)), mount: (td, r) => bindRowActions(td, acts(r))},
    ].filter(Boolean), emptyTitle: () => q || kategori || status ? "Tidak ada data yang cocok" : "Belum ada rencana di bulan ini", emptyDesc: () => q || kategori || status ? "Ubah kata cari, Kategori, atau Status." : "Pilih bulan lain atau tambah BU ke rencana."});
    $(".p-table", table).classList.add("p-table-tight"); // 12px sisi sel: tujuh kolom + tanggal panjang harus muat di 1280 tanpa gulir
    shiftSelect(table, "input[data-id]");
    table.addEventListener("change", e => {
        const t = e.target;
        if (t.matches("[data-all]")) { rows.forEach(r => t.checked ? picked.add(r.id) : picked.delete(r.id)); table.setRows(rows); }
        else if (t.dataset.id) t.checked ? picked.add(Number(t.dataset.id)) : picked.delete(Number(t.dataset.id));
        else return;
        syncPick();
    });

    async function load() {
        table.setLoading();
        try { rows = (await get("/api/rencana", {query: {tahun: App.year, bulan, q, kategori, status}})).rows; }
        catch (e) { if (!isAbort(e)) table.setError(e, load); return; }
        [...picked].forEach(id => { if (!rows.some(r => r.id === id)) picked.delete(id); });
        table.setRows(rows); syncPick();
    }
    const search = searchField({placeholder: "Cari nama BU atau Kode BU", value: q, onInput: v => { q = v; load(); }});
    const bulanSel = selectField({label: "Bulan Rencana", options: MONTHS, value: bulan, onChange: v => { bulan = AktState.bulan[App.year] = v; picked.clear(); load(); }});
    const katSel = selectField({label: "Kategori", options: AKT_KATEGORI, placeholder: "Semua kategori", onChange: v => { kategori = v; load(); }});
    const statusSel = selectField({label: "Status", options: [{value: "belum", label: "Belum Direncanakan"}, {value: "draft", label: "Draft"}, {value: "dijadwalkan", label: "Dijadwalkan"}], placeholder: "Semua status", onChange: v => { status = v; load(); }});
    content.append(head, card({title: "Daftar Rencana Pemeriksaan", toolbar: toolbar([search, bulanSel, katSel, statusSel]), body: table}));
    syncPick();
    load();
}

// ---------- Tambah BU ke rencana ----------
function rencanaTambah(bulan, done) {
    let kat = "", cand = [], state = "kosong", err = null, q = "";
    const picked = new Set();
    const getCand = latestRequest();
    const katF = selectField({label: "Kategori Badan Usaha", options: AKT_KATEGORI, placeholder: "Pilih kategori", onChange: v => { kat = v; picked.clear(); dariF.error(""); sampaiF.error(""); loadMonths(); }});
    const dariF = selectField({label: "Dari Bulan Tagih", options: [], placeholder: "-", onChange: () => loadCand()});
    const sampaiF = selectField({label: "Sampai Dengan", options: [], placeholder: "-", onChange: () => loadCand()});
    [dariF, sampaiF].forEach(f => { $("select", f).disabled = true; });
    const getMonths = latestRequest();
    const search = searchField({placeholder: "Cari nama BU atau Kode BU", onInput: v => { q = v.toLowerCase(); draw(); }});
    const countEl = Object.assign(document.createElement("p"), {className: "p-hint"});
    const allBtn = button("Centang semua", {kind: "secondary", onClick: () => {
        const list = filtered().filter(r => !r.sudah), every = list.every(r => picked.has(r.kode_bu));
        list.forEach(r => every ? picked.delete(r.kode_bu) : picked.add(r.kode_bu));
        $$("[data-k]", area).forEach(c => { if (!c.disabled) c.checked = picked.has(c.dataset.k); });
        counts();
    }});
    const area = document.createElement("div");
    const err_ = errBox();
    const filtered = () => cand.filter(r => !q || r.nama_bu.toLowerCase().includes(q) || r.kode_bu.toLowerCase().includes(q));
    // Penghitung dan teks tombol mengikuti seluruh hasil saring, bukan hanya baris yang digambar.
    function counts() {
        const free = state === "ok" ? filtered().filter(r => !r.sudah) : [];
        countEl.textContent = `${picked.size} BU dipilih`;
        $("span", allBtn).textContent = `${free.length > 0 && free.every(r => picked.has(r.kode_bu)) ? "Batal centang semua" : "Centang semua"} (${formatNumber(free.length)})`;
        allBtn.disabled = !free.length;
    }
    function draw() {
        const list = filtered();
        counts();
        if (state !== "ok") {
            area.replaceChildren(state === "error" ? errorState(err, loadMonths)
                : state === "rentang" ? emptyState({title: "Rentang bulan tidak valid", desc: "Dari Bulan Tagih tidak boleh setelah Sampai Dengan."})
                : state === "tanpa-data" ? emptyState({title: "Belum ada data bulan tagih", desc: `Kategori ini belum punya data pada ${App.year}.`})
                : emptyState({title: state === "memuat" ? "Memuat BU..." : "Pilih kategori dulu", desc: state === "memuat" ? "" : "Daftar BU muncul setelah Kategori dipilih."}));
            return;
        }
        if (!list.length) { area.replaceChildren(emptyState({title: cand.length ? "Tidak ada BU yang cocok" : "Tidak ada BU untuk rentang ini", desc: cand.length ? "Ubah kata cari." : "Ubah Kategori atau rentang bulan tagih."})); return; }
        const shown = list.slice(0, RENCANA_TAMPIL);
        const wrap = document.createElement("div");
        wrap.className = "p-pick-scroll";
        wrap.innerHTML = html`<table class="p-table p-pick-table"><colgroup><col style="width:48px"><col style="width:120px"><col><col style="width:170px"><col style="width:170px"></colgroup><thead><tr><th></th><th>Kode BU</th><th>Nama BU</th><th>Bulan Tagih</th><th>Keterangan</th></tr></thead><tbody>${shown.map(r => html`<tr><td class="is-center"><input type="checkbox" class="p-check-input" data-k="${r.kode_bu}" aria-label="Pilih ${r.nama_bu}"${r.sudah || picked.has(r.kode_bu) ? raw(" checked") : ""}${r.sudah ? raw(" disabled") : ""}></td><td>${r.kode_bu}</td><td title="${r.nama_bu}">${r.nama_bu}</td><td>${bulanTagihText({...r, kategori: kat})}</td><td>${r.sudah ? html`<span class="p-badge">Sudah di rencana</span>` : ""}</td></tr>`)}</tbody></table>`;
        area.replaceChildren(wrap);
        if (list.length > shown.length) area.append(Object.assign(document.createElement("p"), {className: "p-hint", textContent: `Menampilkan ${shown.length} dari ${formatNumber(list.length)} BU. Ketik untuk mencari BU lain.`}));
    }
    shiftSelect(area, "input[data-k]");
    area.addEventListener("change", e => { const k = e.target.dataset.k; if (!k) return; e.target.checked ? picked.add(k) : picked.delete(k); err_.set(""); counts(); });
    let seq = 0; // hasil request usang diabaikan (termasuk saat rentang jadi tidak valid)
    // Pilihan bulan = bulan yang punya data kategori itu (endpoint yang sama dengan form Aktivitas); bawaan: bulan pertama sampai terakhir. L3 tanpa rentang.
    async function loadMonths() {
        const my = ++seq, mine = kat;
        const blank = (opts, disabled, value) => [dariF, sampaiF].forEach((f, i) => resetSelect(f, opts, {placeholder: opts.length ? undefined : "-", disabled, value: value?.[i] ?? ""}));
        if (!kat || kat === "l3") { blank([], true); loadCand(); return; }
        blank([], true); state = "memuat"; cand = []; draw();
        let list;
        try { list = (await getMonths("/api/aktivitas/bulan", {query: {tahun: App.year, kategori: kat}})).rows.map(m => typeof m === "string" ? m : m.bulan ?? m.value).sort((a, b) => MONTHS.indexOf(a) - MONTHS.indexOf(b)); }
        catch (e) { if (isAbort(e) || my !== seq) return; err = e; state = "error"; draw(); return; }
        if (my !== seq || mine !== kat) return;
        if (!list.length) { state = "tanpa-data"; draw(); return; }
        blank(list, false, [list[0], list[list.length - 1]]);
        loadCand();
    }
    async function loadCand() {
        const my = ++seq;
        if (!kat) { state = "kosong"; cand = []; draw(); return; }
        if (kat !== "l3" && MONTHS.indexOf($("select", dariF).value) > MONTHS.indexOf($("select", sampaiF).value)) { setTimeout(() => sampaiF.error("Sampai Dengan tidak boleh sebelum Dari Bulan Tagih.")); state = "rentang"; cand = []; draw(); return; } // ditunda: error field dihapus oleh event change yang sama
        sampaiF.error(""); state = "memuat"; draw();
        try { const rows = (await getCand("/api/rencana/kandidat", {query: {tahun: App.year, bulan, kategori: kat, ...(kat === "l3" ? {} : {dari: $("select", dariF).value, sampai: $("select", sampaiF).value})}})).rows; if (my !== seq) return; cand = rows; state = "ok"; }
        catch (e) { if (isAbort(e) || my !== seq) return; err = e; state = "error"; }
        const keep = new Set(cand.filter(r => !r.sudah).map(r => r.kode_bu));
        [...picked].forEach(k => { if (!keep.has(k)) picked.delete(k); });
        draw();
    }
    const body = document.createElement("div");
    body.className = "p-form";
    const rentang = Object.assign(document.createElement("div"), {className: "p-form-grid p-form-grid-3"});
    rentang.append(katF, dariF, sampaiF);
    const bar = Object.assign(document.createElement("div"), {className: "p-pick-bar"});
    bar.append(search, allBtn, countEl);
    body.append(rentang, bar, area, err_);
    // Bar dan header tabel menempel di atas saat body modal digulir; header tabel menempel tepat di bawah bar.
    new ResizeObserver(() => body.style.setProperty("--pick-top", bar.offsetHeight - 16 + "px")).observe(bar);
    draw();
    openModal({title: `Tambah Rencana Pemeriksaan ${bulan} ${App.year}`, size: "lg", body, footer: [
        {label: "Batal", kind: "secondary"},
        {label: "Simpan", onClick: async () => {
            err_.set("");
            if (!kat) { katF.error("Pilih kategori."); return false; }
            if (!picked.size) { err_.set("Pilih minimal satu BU."); return false; }
            const byKode = new Map(cand.map(r => [r.kode_bu, r]));
            const items = [...picked].map(k => ({kode_bu: k, bulan_tagih: kat === "l3" ? [] : byKode.get(k)?.bulan_tagih || []}));
            try {
                const r = await api("/api/rencana", {method: "POST", body: {tahun: App.year, bulan, kategori: kat, items}});
                toast(`${formatNumber(r.ditambah)} BU ditambahkan ke rencana${r.dilewati ? `, ${formatNumber(r.dilewati)} sudah ada dan dilewati` : ""}.`);
            } catch (e) {
                if (e.status !== 422) { toast(e.message, "error"); return false; }
                err_.set("BU belum bisa ditambahkan. Tidak ada yang tersimpan.", errMessages(e)); return false;
            }
            done();
        }},
    ]});
}

// ---------- Periksa (satu atau banyak rencana) ----------
function rencanaPeriksa(targets, done) {
    if (!targets.length) return;
    const canT = Session.can("aktivitas", "tambah"), canU = Session.can("aktivitas", "ubah");
    const first = targets.length === 1 ? targets[0] : null;
    const followUp = !!first?.aktivitas_terakhir; // sudah punya aktivitas: Periksa selalu membuat aktivitas baru, jadi form mulai kosong
    const one = followUp ? null : first;
    const jenisF = selectField({label: "Jenis", options: RENCANA_JENIS, placeholder: "Pilih jenis", value: one?.jenis || "", onChange: () => syncJam()});
    const tanggal = textField("Tanggal", one?.tanggal || "", {type: "date"});
    const jamOpts = v => [...new Set([...JAM, ...(v ? [v] : [])])].sort();
    const mulai = selectField({label: "Jam Mulai", options: jamOpts(one?.jam_mulai), placeholder: "Pilih jam", value: one?.jam_mulai || ""});
    const selesai = selectField({label: "Jam Selesai", options: jamOpts(one?.jam_selesai), placeholder: "Pilih jam", value: one?.jam_selesai || ""});
    const jamRow = Object.assign(document.createElement("div"), {className: "p-form-grid"});
    jamRow.append(mulai, selesai);
    const jamErr = Object.assign(document.createElement("p"), {className: "p-hint p-error-text", role: "alert", hidden: true});
    const setJamErr = msg => { jamErr.hidden = !msg; jamErr.textContent = msg || ""; [mulai, selesai].forEach(f => $(".p-control", f).classList.toggle("is-error", !!msg)); };
    [mulai, selesai].forEach(f => f.addEventListener("change", () => setJamErr("")));
    const kantor = () => $("select", jenisF).value === "kantor";
    const syncJam = () => { jamRow.hidden = !kantor(); if (!kantor()) setJamErr(""); };
    const info = document.createElement("div");
    info.innerHTML = first ? descGrid([["Kode BU", first.kode_bu], ["Nama BU", first.nama_bu]]) + (followUp ? String(html`<p class="p-hint">Membuat aktivitas baru (tindak lanjut).</p>`) : "")
        : String(html`<p>${formatNumber(targets.length)} BU dipilih. Jenis, tanggal, dan jam yang sama dipakai untuk semuanya.</p>`);
    const box = errBox();
    const body = document.createElement("div");
    body.className = "p-form";
    body.append(info, jenisF, tanggal, jamRow, jamErr, box);
    syncJam();
    const save = mode => async () => {
        box.set(""); jenisF.error(""); tanggal.error(""); setJamErr("");
        const jenis = $("select", jenisF).value, tgl = tanggal.input.value, jm = $("select", mulai).value, js = $("select", selesai).value;
        let bad = false;
        if (!jenis) { jenisF.error("Pilih jenis."); bad = true; }
        if (mode === "simpan" && !tgl) { tanggal.error("Isi tanggal."); bad = true; }
        if (jenis === "kantor") {
            if (mode === "simpan" && (!jm || !js)) { setJamErr("Jam mulai dan Jam selesai wajib diisi."); bad = true; }
            else if (jm && js && js <= jm) { setJamErr("Jam selesai harus setelah Jam mulai."); bad = true; }
        }
        if (bad) return false;
        const kirim = {ids: targets.map(r => r.id), jenis, tanggal: tgl || null, jam_mulai: jenis === "kantor" ? jm || null : null, jam_selesai: jenis === "kantor" ? js || null : null, mode};
        try {
            const r = await api("/api/rencana/periksa", {method: "POST", body: kirim});
            toast(mode === "simpan" ? `${formatNumber(r.aktivitas_dibuat)} aktivitas dibuat.` : "Draft disimpan.");
        } catch (e) {
            if (e.status !== 422) { toast(e.message, "error"); return false; }
            box.set("Belum bisa disimpan. Tidak ada yang tersimpan.", errMessages(e)); return false;
        }
        done();
    };
    openModal({title: first ? "Periksa BU" : `Periksa ${formatNumber(targets.length)} BU`, size: "md", body, footer: [
        {label: "Batal", kind: "secondary"},
        canU && {label: "Simpan sebagai draft", kind: "secondary", onClick: save("draft")},
        canT && {label: "Simpan", onClick: save("simpan")},
    ].filter(Boolean)});
}

// ---------- Ubah ----------
function rencanaUbah(r, done) {
    const canT = Session.can("aktivitas", "tambah");
    const locked = r.aktivitas?.length > 0; // sudah punya aktivitas: BU dikunci
    // Sudah punya aktivitas: Jenis/Tanggal/Jam berasal dari aktivitas terakhir dan Simpan mengubah aktivitas itu (bukan membuat baru); draft rencana sudah dikosongkan.
    const act = r.aktivitas_terakhir || null, src = act || r;
    let kat = r.kategori, cand = [], bu = r.kode_bu;
    const bulanF = selectField({label: "Bulan Rencana", options: MONTHS, value: r.bulan});
    const katF = selectField({label: "Kategori Badan Usaha", options: AKT_KATEGORI, value: r.kategori, onChange: v => { kat = v; if (!locked) { bu = ""; buF.setValue(""); } buF.setOptions([]); loadCand(); }});
    const buF = combobox({label: "Badan Usaha", placeholder: "Pilih Badan Usaha", allLabel: null, value: r.kode_bu, options: [{value: r.kode_bu, label: `${r.kode_bu} · ${r.nama_bu}`}], onChange: v => { bu = v; drawTagih(); }});
    if (locked) { buF.setDisabled(true); $("select", katF).disabled = true; }
    // Bulan Tagih = kotak centang bulan yang ada datanya untuk BU itu (L3: tidak ada).
    const tagihF = document.createElement("fieldset");
    tagihF.className = "p-field p-radio-group";
    tagihF.innerHTML = '<legend class="p-label">Bulan Tagih</legend><div class="p-radio-row"></div><p class="p-hint" role="alert" hidden></p>';
    const tagihRow = $(".p-radio-row", tagihF);
    const picked = new Set(r.bulan_tagih);
    const drawTagih = () => {
        const c = cand.find(x => x.kode_bu === bu);
        const months = kat === "l3" ? [] : [...new Set([...(c?.bulan_tagih || []), ...(bu === r.kode_bu && kat === r.kategori ? r.bulan_tagih : [])])].sort((a, b) => MONTHS.indexOf(a) - MONTHS.indexOf(b));
        [...picked].forEach(m => { if (!months.includes(m)) picked.delete(m); });
        tagihRow.innerHTML = kat === "l3" ? "<span>L3 tidak punya bulan tagih.</span>" : !months.length ? "<span>Pilih Badan Usaha dulu.</span>"
            : months.map(m => html`<label class="p-check"><input type="checkbox" value="${m}"${picked.has(m) ? raw(" checked") : ""}><span>${MONTHS_SHORT[MONTHS.indexOf(m)]}</span></label>`).join("");
    };
    withError(tagihF);
    tagihF.addEventListener("change", e => { e.target.checked ? picked.add(e.target.value) : picked.delete(e.target.value); });
    const getCand = latestRequest();
    async function loadCand() {
        try { cand = (await getCand("/api/rencana/kandidat", {query: {tahun: App.year, bulan: r.bulan, kategori: kat, dari: MONTHS[0], sampai: MONTHS[11]}})).rows; }
        catch (e) { if (!isAbort(e)) toast(e.message, "error"); }
        buF.setOptions(cand.map(c => ({value: c.kode_bu, label: `${c.kode_bu} · ${c.nama_bu}`})));
        drawTagih();
    }
    drawTagih(); loadCand();
    const jenisF = selectField({label: "Jenis", options: RENCANA_JENIS, placeholder: "Belum dipilih", value: src.jenis || "", onChange: () => syncJam()});
    if (act) $("select", jenisF).disabled = true;
    const jenisHint = act && Object.assign(document.createElement("p"), {className: "p-hint", textContent: "Untuk ganti jenis, hapus aktivitas lalu Periksa ulang."});
    if (jenisHint) jenisHint.style.marginTop = "-8px"; // rapat ke field Jenis (jarak antar-field form 16px)
    const tanggal = textField("Tanggal", src.tanggal || "", {type: "date", disabled: !(act || canT)});
    const jamOpts = v => [...new Set([...JAM, ...(v ? [v] : [])])].sort();
    const mulai = selectField({label: "Jam Mulai", options: jamOpts(src.jam_mulai), placeholder: "Pilih jam", value: src.jam_mulai || ""});
    const selesai = selectField({label: "Jam Selesai", options: jamOpts(src.jam_selesai), placeholder: "Pilih jam", value: src.jam_selesai || ""});
    const jamRow = Object.assign(document.createElement("div"), {className: "p-form-grid"});
    jamRow.append(mulai, selesai);
    const jamErr = Object.assign(document.createElement("p"), {className: "p-hint p-error-text", role: "alert", hidden: true});
    const setJamErr = msg => { jamErr.hidden = !msg; jamErr.textContent = msg || ""; [mulai, selesai].forEach(f => $(".p-control", f).classList.toggle("is-error", !!msg)); };
    [mulai, selesai].forEach(f => f.addEventListener("change", () => setJamErr("")));
    const kantor = () => $("select", jenisF).value === "kantor";
    const syncJam = () => { jamRow.hidden = !kantor(); if (!kantor()) setJamErr(""); };
    syncJam();
    const asal = Object.assign(document.createElement("div"), {className: "p-form-grid"});
    asal.append(bulanF, katF);
    const box = errBox();
    const body = document.createElement("div");
    body.className = "p-form";
    body.append(asal, buF, tagihF, jenisF, ...(jenisHint ? [jenisHint] : []), tanggal, jamRow, jamErr, box);
    openModal({title: "Ubah Rencana", size: "md", body, footer: [
        {label: "Batal", kind: "secondary"},
        {label: "Simpan", onClick: async () => {
            box.set(""); buF.error(""); tagihF.error(""); jenisF.error(""); tanggal.error(""); setJamErr("");
            const jenis = $("select", jenisF).value, tgl = tanggal.input.value, jm = $("select", mulai).value, js = $("select", selesai).value;
            let bad = false;
            if (!bu) { buF.error("Pilih Badan Usaha."); bad = true; }
            if (kat !== "l3" && !picked.size) { tagihF.error("Pilih bulan tagih."); bad = true; }
            if (act && !tgl) { tanggal.error("Isi tanggal."); bad = true; }
            if (tgl && !jenis) { jenisF.error("Pilih jenis."); bad = true; }
            if ((tgl || act) && jenis === "kantor") {
                if (!jm || !js) { setJamErr("Jam mulai dan Jam selesai wajib diisi."); bad = true; }
                else if (js <= jm) { setJamErr("Jam selesai harus setelah Jam mulai."); bad = true; }
            }
            if (bad) return false;
            const kirim = {bulan: $("select", bulanF).value, kategori: kat, bulan_tagih: kat === "l3" ? [] : MONTHS.filter(m => picked.has(m)), kode_bu: bu,
                jenis: jenis || null, tanggal: tgl || null, jam_mulai: jenis === "kantor" ? jm || null : null, jam_selesai: jenis === "kantor" ? js || null : null, ...(act ? {aktivitas_id: act.id} : {})};
            try {
                const x = await api(`/api/rencana/${r.id}`, {method: "PUT", body: kirim});
                toast(x.aktivitas_diubah ? "Aktivitas diperbarui." : x.aktivitas_dibuat ? `Rencana disimpan, ${formatNumber(x.aktivitas_dibuat)} aktivitas dibuat.` : "Rencana disimpan.");
            } catch (e) {
                if (e.status !== 422) { toast(e.message, "error"); return false; }
                box.set("Rencana belum bisa disimpan.", errMessages(e)); return false;
            }
            done();
        }},
    ]});
}

async function rencanaHapus(r, done) {
    if (!await confirmDialog({title: "Hapus Rencana", message: `${r.nama_bu} (${r.kode_bu}) akan dihapus dari rencana ${r.bulan} ${r.tahun}. Aktivitas yang sudah dibuat tetap ada.`, confirmText: "Hapus"})) return;
    try { await api(`/api/rencana/${r.id}`, {method: "DELETE"}); toast("Rencana dihapus."); done(); }
    catch (e) { toast(e.message, "error"); }
}

// ---------- Detail Rencana: ringkasan + rincian BU sesuai kategori (grid label–nilai) + riwayat semua aktivitas BU ----------
const num = v => v == null ? "-" : formatNumber(v);
const RINCIAN = {
    l2: x => [["Jml Bulan Menunggak", num(x.jml_bulan_menunggak)], ["Total Piutang", rupiahOrDash(x.total_piutang)], ["Jumlah Bayar", rupiahOrDash(x.jumlah_bayar)], ["Sisa Piutang", rupiahOrDash(x.sisa_piutang)], ["Tanggal Bayar", formatDateShort(x.tanggal_bayar)], ["Status", x.status || "-"]],
    l3: x => [["Jml Bulan Menunggak", num(x.jml_bulan_menunggak)], ["Nilai Piutang", rupiahOrDash(x.nilai_piutang)], ["Piutang Terbayar", rupiahOrDash(x.piutang_terbayar)], ["Sisa Piutang", rupiahOrDash(x.sisa_piutang)], ["Tgl Terakhir Bayar", formatDateShort(x.tanggal_terakhir_bayar)], ["Status Kepatuhan", x.status_kepatuhan || "-"], ["Kondisi BU", x.kondisi_bu || "-"]],
    // Server hanya mengirim tagihan dan bayar; sisa dihitung di sini (kosong bila keduanya kosong) agar total sama dengan Sisa Piutang di atas.
    ppu_bu: x => [["Tagihan", rupiahOrDash(x.tagihan)], ["Pembayaran", rupiahOrDash(x.bayar)], ["Sisa Tagihan", rupiahOrDash(x.tagihan == null && x.bayar == null ? null : (x.tagihan ?? 0) - (x.bayar ?? 0))]],
};
// Satu grid per bulan (subjudul bulan bila lebih dari satu), urut bulan; L3 satu grid.
function rincianBody(rincian, tahun) {
    const el = document.createElement("div");
    el.className = "p-rincian";
    const rows = [...rincian.rows].sort((a, b) => MONTHS.indexOf(a.bulan) - MONTHS.indexOf(b.bulan));
    if (!rows.length) { el.append(emptyState({title: "Belum ada data untuk BU ini"})); return el; }
    const fields = RINCIAN[rincian.kategori] || (() => []);
    el.innerHTML = rows.map(x => html`${rows.length > 1 ? html`<h4 class="p-subhead">${x.bulan} ${tahun}</h4>` : ""}${descGrid(fields(x))}`).join("");
    return el;
}

// done = muat ulang tabel Rencana di belakang modal setelah satu aktivitas diubah/dihapus dari Riwayat Pemeriksaan.
function rencanaLihat(r, done) {
    const infoGrid = x => descGrid([["Kode BU", x.kode_bu], ["Nama BU", x.nama_bu], ["Kategori", RENCANA_KAT[x.kategori]], ["Bulan Rencana", `${x.bulan} ${x.tahun}`], ["Bulan Tagih", bulanTagihText(x)], ["Sisa Piutang", rupiahOrDash(x.sisa_piutang)], ["Tanggal Pemeriksaan", rencanaTanggal(x).join("\n") || "-", true]]);
    const body = document.createElement("div");
    body.className = "p-form";
    const info = document.createElement("div");
    info.innerHTML = infoGrid(r);
    body.append(info);
    // Aktivitas dari Riwayat Pemeriksaan memakai form/modal aktivitas yang sama; baris riwayat belum membawa kode/nama BU.
    const canL = Session.can("aktivitas", "lihat"), canU = Session.can("aktivitas", "ubah"), canH = Session.can("aktivitas", "hapus");
    const kategori = [{l2: "L2", l3: "L3"}[r.kategori] || "Lainnya"];
    const acts = x => {
        const a = {...x, kode_bu: r.kode_bu, nama_bu: r.nama_bu, kategori};
        return [
            canL && {label: "Lihat", onClick: () => { const m = a.jenis === "lapse" ? aktDetailModal("lapse", a) : aktRincianModal(a.jenis, a, refresh); m.dialog.addEventListener("close", () => setTimeout(restoreFocus, 0)); }},
            canU && {label: "Ubah", onClick: () => aktForm(a.jenis, a, refresh)},
            canH && {label: "Hapus", danger: true, onClick: () => aktDelete(a, refresh)},
        ].filter(Boolean);
    };
    const riwayat = dataTable({pageSize: 10, sizes: [10], sort: "tanggal", columns: [
        {key: "tanggal", label: "Tanggal", width: 216, render: x => formatDateLong(x.tanggal)},
        {key: "jenis", label: "Jenis", width: 190, render: x => jenisLabel(x.jenis)},
        {key: "hasil", label: "Hasil", width: 130, sortable: false, render: x => hasilBadge(x)},
        {key: "catatan", label: "Catatan", sortable: false, render: x => html`<span class="p-truncate" title="${x.catatan || ""}">${x.catatan || "-"}</span>`},
        (canL || canU || canH) && {key: "_aksi", label: "Aksi", center: true, width: 64, sortable: false, render: x => rowActions(acts(x)), mount: (td, x) => bindRowActions(td, acts(x))},
    ].filter(Boolean), emptyTitle: "Belum ada aktivitas untuk BU ini"});
    const modal = openModal({title: "Detail Rencana", size: "lg", body});
    // Pertama kali: seluruh isi; berikutnya (setelah Ubah/Hapus): ringkasan atas dan Riwayat saja, lalu tabel Rencana di belakang.
    let first = true;
    const load = async () => {
        riwayat.setLoading();
        try {
            const x = await api(`/api/rencana/${r.id}`);
            info.innerHTML = infoGrid({...r, ...x.row});
            if (first) { first = false; body.append(sectionBlock({title: "Rincian BU", body: rincianBody(x.rincian, r.tahun)}), sectionBlock({title: "Riwayat Pemeriksaan", body: riwayat})); }
            riwayat.setRows(x.aktivitas);
        } catch (e) {
            if (!first) { toast(e.message, "error"); riwayat.setError(e, load); return; }
            body.append(errorState(e, () => { $(".p-empty", body).remove(); load(); }));
        }
    };
    // Baris tabel digambar ulang, jadi pemicu menu hilang dan fokus jatuh ke body saat modal Ubah/Hapus tertutup (120ms): kembalikan ke Detail.
    const restoreFocus = () => { const open = [...document.querySelectorAll("dialog[open]")]; if (open.at(-1) === modal.dialog && !modal.dialog.contains(document.activeElement)) $(".p-modal-close", modal.dialog)?.focus(); };
    const refresh = async () => { await load(); done?.(); setTimeout(restoreFocus, 160); };
    load();
}
