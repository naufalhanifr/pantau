// PPU PN → SKPD, Satker, Karyawan. Angka = posisi bulan akhir rentang (saldo tunggakan sudah kumulatif).
async function pnPeriodPage(content, key, title, descFn, build) {
    const head = pageHead(title, "");
    const holder = document.createElement("div");
    holder.style.cssText = "display:flex;flex-direction:column;gap:24px";
    content.append(head, holder);
    let first;
    try { first = await PnData.satker(); } catch (e) { holder.append(errorState(e, () => App.route())); return; }
    const months = first.months || [];
    if (!months.length) { holder.append(emptyState({title: "Belum ada data PPU PN", desc: `Data PPU PN tahun ${App.year} belum diupload.`})); return; }
    let [from, to] = Period.get("pn", months, [months[0], months.at(-1)]);
    const draw = async () => {
        Period.set("pn", from, to);
        setHeadDesc(head, descFn(to));
        try { build(holder, await PnData.satker(to), to); } catch (e) { holder.replaceChildren(errorState(e, draw)); }
    };
    head.append(periodFilter({months, from, to, onChange: (a, b) => { from = a; to = b; draw(); }}));
    draw();
}

function pnSearchBox(placeholder, value, onInput) {
    const box = Object.assign(document.createElement("div"), {className: "p-control"});
    box.innerHTML = html`${icon("search")}<input type="search" aria-label="${placeholder}" placeholder="${placeholder}">`;
    const input = $("input", box); input.value = value || "";
    input.addEventListener("input", debounce(() => onInput(input.value.trim().toLowerCase())));
    return box;
}

function renderSkpd(content, params) {
    let q = (params.q || "").toLowerCase(), table;
    pnPeriodPage(content, "skpd", "SKPD", to => `Tunggakan iuran PPU PN per SKPD. Posisi ${to} ${App.year}.`, (holder, data, bulan) => {
        const rows = PnData.skpdRows(data);
        if (!table) {
            table = dataTable({pageSize: 10, sort: "tunggakan", columns: [
                {key: "skpd", label: "SKPD", strong: true, width: 260},
                {key: "daftar_satker", label: "Satker", width: 280},
                {key: "satker", label: "Jumlah Satker", num: true, width: 150, render: r => formatNumber(r.satker)},
                {key: "peserta", label: "Jumlah Peserta", num: true, width: 160, render: r => formatNumber(r.peserta)},
                {key: "tunggakan", label: "Total Tunggakan", num: true, width: 190, render: r => formatRupiah(r.tunggakan)},
                {key: "_aksi", label: "Aksi", center: true, width: 80, sortable: false, render: () => rowActions([{label: "Lihat detail", icon: "eye"}]), mount: (td, r) => bindRowActions(td, [{label: "Lihat detail", onClick: () => pnDetail(table.bulan, r.skpd, "")}])},
            ]});
            holder.append(card({title: "Daftar SKPD", desc: "Tekan ikon Lihat untuk rincian per jenis peserta dan Satker.", right: pnSearchBox("Cari nama SKPD", q, v => { q = v; table.draw(); }), body: table}));
        }
        table.bulan = bulan;
        table.draw = () => table.setRows(rows.filter(r => !q || r.skpd.toLowerCase().includes(q)));
        table.draw();
    });
}

function renderSatker(content, params) {
    let q = (params.satker || params.q || "").toLowerCase(), table, opened = false;
    pnPeriodPage(content, "satker", "Satker", to => `Tunggakan iuran PPU PN per Satker. Posisi ${to} ${App.year}.`, (holder, data, bulan) => {
        const rows = (data.rows || []).map(r => ({...r, peserta: Number(r.peserta) || 0, tunggakan: Number(r.tunggakan) || 0}));
        if (!table) {
            table = dataTable({pageSize: 10, sort: "tunggakan", columns: [
                {key: "satker", label: "Satker", strong: true},
                {key: "peserta", label: "Jumlah Peserta", num: true, width: 170, render: r => formatNumber(r.peserta)},
                {key: "tunggakan", label: "Total Tunggakan", num: true, width: 200, render: r => formatRupiah(r.tunggakan)},
                {key: "_aksi", label: "Aksi", center: true, width: 80, sortable: false, render: () => rowActions([{label: "Lihat detail", icon: "eye"}]), mount: (td, r) => bindRowActions(td, [{label: "Lihat detail", onClick: () => pnDetail(table.bulan, r.skpd, r.satker)}])},
            ]});
            holder.append(card({title: "Daftar Satker", desc: "Tekan ikon Lihat untuk rincian per jenis peserta.", right: pnSearchBox("Cari nama Satker", q, v => { q = v; table.draw(); }), body: table}));
        }
        table.bulan = bulan;
        table.draw = () => table.setRows(rows.filter(r => !q || r.satker.toLowerCase().includes(q)));
        table.draw();
        // Dibuka dari Detail SKPD: langsung tampilkan Detail Satker itu.
        if (params.satker && params.skpd && !opened) { opened = true; pnDetail(bulan, params.skpd, params.satker); }
    });
}

// Popup Detail SKPD (satker kosong) atau Detail Satker.
function pnDetail(bulan, skpd, satker) {
    const body = document.createElement("div");
    body.style.cssText = "display:flex;flex-direction:column;gap:16px";
    body.innerHTML = html`<p class="p-page-desc">${satker ? `${satker} · ${skpd}` : skpd} · Posisi ${bulan} ${App.year}</p>`;
    const metrics = document.createElement("div");
    metrics.append(metricCards([{icon: "users", tone: "brand", label: "Total Peserta"}, {icon: "wallet", label: "Total Tunggakan"}]));
    const jenis = dataTable({pagination: false, pageSize: 50, sizes: [50], sort: "tunggakan", columns: [
        {key: "label", label: "Jenis Peserta", strong: true},
        {key: "peserta", label: "Peserta", num: true, width: 140, render: r => formatNumber(r.peserta)},
        {key: "tunggakan", label: "Tunggakan", num: true, width: 200, render: r => formatRupiah(r.tunggakan)},
    ]});
    jenis.setLoading();
    body.append(metrics, card({title: "Rincian per Jenis Peserta", body: jenis}));
    let satkerTable;
    if (!satker) {
        satkerTable = dataTable({pagination: false, pageSize: 500, sizes: [500], sort: "tunggakan", columns: [
            {key: "satker", label: "Satker", strong: true, render: r => App.allowed("ppu-pn/satker") ? html`<a class="p-link" href="#/ppu-pn/satker?skpd=${encodeURIComponent(r.skpd)}&satker=${encodeURIComponent(r.satker)}">${r.satker}</a>` : r.satker},
            {key: "peserta", label: "Peserta", num: true, width: 140, render: r => formatNumber(r.peserta)},
            {key: "tunggakan", label: "Tunggakan", num: true, width: 200, render: r => formatRupiah(r.tunggakan)},
        ]});
        body.append(card({title: "Daftar Satker", desc: "Tekan nama Satker untuk membuka menu Satker dengan Satker itu.", body: satkerTable}));
        PnData.satker(bulan).then(d => satkerTable.setRows((d.rows || []).filter(r => r.skpd === skpd).map(r => ({...r, peserta: Number(r.peserta) || 0, tunggakan: Number(r.tunggakan) || 0})))).catch(e => satkerTable.setError(e));
    }
    api("/api/ppu-pn/detail", {query: {tahun: App.year, bulan, skpd, satker}}).then(d => {
        const extra = satker ? [] : [{icon: "building", label: "Jumlah Satker", value: formatNumber(d.jumlah_satker)}];
        metrics.replaceChildren(metricCards([...extra, {icon: "users", tone: "brand", label: "Total Peserta", value: formatNumber(d.peserta), note: "Peserta dan keluarga"}, {icon: "wallet", label: "Total Tunggakan", value: formatRupiah(d.tunggakan), note: `Posisi ${bulan} ${App.year}`}]));
        jenis.setRows((d.per_jenis || []).map(r => ({...r, peserta: Number(r.peserta) || 0, tunggakan: Number(r.tunggakan) || 0})));
    }).catch(e => { metrics.replaceChildren(errorState(e)); jenis.setError(e); });
    const m = openModal({title: satker ? "Detail Satker" : "Detail SKPD", size: "lg", body, footer: [
        {label: "Tutup", kind: "secondary"},
        App.allowed("ppu-pn/karyawan") && {label: "Lihat Karyawan", onClick: () => App.go("ppu-pn/karyawan", {skpd, satker, bulan})},
    ].filter(Boolean)});
    body.addEventListener("click", e => { if (e.target.closest(".p-link")) m.close(); });
}

// Karyawan PPU PN: Bulan tagih di Page head; Toolbar Cari, SKPD, Satker, Status Peserta. Tanpa Status Bayar.
async function renderKaryawanPn(content, params) {
    const jenis = Session.user.jenis;
    const head = pageHead("Karyawan PPU PN", "Peserta dan keluarga PPU PN yang menunggak per bulan tagih.");
    const f = {bulan: params.bulan || "", q: params.q || "", skpd: params.skpd || "", satker: params.satker || "", status: ""};
    const table = dataTable({pageSize: 10, sort: "", lazy: true, fetch: ({page, size, sort, dir}) => api("/api/ppu-pn/peserta", {method: "POST", body: {tahun: App.year, bulan: f.bulan, skpd: f.skpd, satker: f.satker, status: f.status, q: f.q, sort: sort || "", dir, page, size}}),
        columns: [
            {key: "nama_peserta", label: "Nama Peserta", strong: true, width: 240},
            {key: "status", label: "Status Peserta", width: 160},
            jenis !== "skpd" && jenis !== "satker" && {key: "skpd", label: "SKPD", width: 240},
            jenis !== "satker" && {key: "satker", label: "Satker", width: 240},
            {key: "_aksi", label: "Aksi", center: true, width: 80, sortable: false, render: () => rowActions([{label: "Lihat detail", icon: "eye"}]), mount: (td, r) => bindRowActions(td, [{label: "Lihat detail", onClick: () => karyawanPnDetail(r)}])},
        ].filter(Boolean)});
    const reload = () => table.reload();
    const skpdField = jenis === "pegawai" || jenis === "superadmin" ? combobox({label: "SKPD", value: f.skpd, allLabel: "Semua SKPD", placeholder: "Semua SKPD", onChange: v => { f.skpd = v; f.satker = ""; satkerOptions(); reload(); }}) : null;
    const satkerField = jenis !== "satker" ? combobox({label: "Satker", value: f.satker, allLabel: "Semua Satker", placeholder: "Semua Satker", onChange: v => { f.satker = v; reload(); }}) : null;
    let satkerRows = [];
    const satkerOptions = () => satkerField?.setOptions([...new Set(satkerRows.filter(r => !f.skpd || r.skpd === f.skpd).map(r => r.satker))].sort().map(s => ({value: s, label: s})));
    content.append(head, card({title: "Daftar Karyawan", desc: "Tekan ikon Lihat untuk riwayat tunggakan dan kontak peserta.", toolbar: toolbar([
        searchField({label: "Cari", placeholder: "Cari nama peserta atau keluarga", value: f.q, onInput: v => { f.q = v; reload(); }}),
        skpdField, satkerField,
        selectField({label: "Status Peserta", options: STATUS_PESERTA, placeholder: "Semua status", onChange: v => { f.status = v; reload(); }}),
    ]), body: table}));
    table.setLoading();
    const load = async () => {
        try {
            const data = await PnData.satker(f.bulan);
            const months = data.months || [];
            if (!months.length) { table.setRows([]); return; }
            f.bulan = data.bulan;
            satkerRows = data.rows || [];
            skpdField?.setOptions([...new Set(satkerRows.map(r => r.skpd))].sort().map(s => ({value: s, label: s})));
            skpdField?.setValue(f.skpd);
            satkerOptions(); satkerField?.setValue(f.satker);
            $(".p-page-actions", head)?.remove();
            head.append(monthSelect(months, f.bulan, v => { f.bulan = v; load(); }));
            reload();
        } catch (e) { table.setError(e); }
    };
    load();
}

function karyawanPnDetail(r) {
    const body = document.createElement("div");
    body.style.cssText = "display:flex;flex-direction:column;gap:16px";
    const info = document.createElement("dl");
    info.className = "p-dl";
    const fill = p => { info.innerHTML = html`<dt>Status Peserta</dt><dd>${p.status || "-"}</dd><dt>SKPD</dt><dd>${p.skpd || "-"}</dd><dt>Satker</dt><dd>${p.satker || "-"}</dd><dt>No HP</dt><dd>${p.nomor_hp || "-"}</dd><dt>Email</dt><dd>${p.email || "-"}</dd><dt>No HP Mobile JKN</dt><dd>${p.nohp_mobjkn || "-"}</dd><dt>Email Mobile JKN</dt><dd>${p.email_mobjkn || "-"}</dd>`; };
    fill(r);
    const t = dataTable({pagination: false, pageSize: 12, sizes: [12], columns: [
        {key: "bulan", label: "Bulan", strong: true, sortable: false},
        {key: "bulan_menunggak", label: "Bulan Menunggak", num: true, sortable: false, render: h => formatNumber(h.bulan_menunggak)},
        {key: "saldo", label: "Tunggakan", num: true, sortable: false, render: h => formatRupiah(h.saldo)},
    ], emptyTitle: "Belum ada riwayat"});
    t.setLoading();
    body.append(info, card({title: "Riwayat Tunggakan", desc: `Tunggakan per bulan tahun ${App.year}.`, body: t}));
    api("/api/ppu-pn/riwayat", {method: "POST", body: {tahun: App.year, id: r.id}}).then(d => { if (d.peserta) fill(d.peserta); t.setRows(d.rows); }).catch(e => t.setError(e));
    openModal({title: r.nama_peserta, size: "md", body});
}
