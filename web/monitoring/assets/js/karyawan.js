// PPU BU → Karyawan: Bulan tagih di Page head; Toolbar Cari, Badan Usaha (bisa dicari), Status Peserta, Status Bayar. Data dihitung server.
const STATUS_PESERTA = ["Peserta", "Istri", "Suami", "Anak", "Keluarga Tambahan"];
const BAYAR = {lunas: ["Lunas", "success"], nyicil: ["Nyicil", "warning"], belum: ["Belum Bayar", "error"]};

function monthSelect(months, value, onChange) {
    const f = selectField({label: "Bulan Tagih", options: months, value, onChange});
    f.style.width = "180px";
    const wrap = Object.assign(document.createElement("div"), {className: "p-page-actions"});
    wrap.append(f);
    return wrap;
}

async function renderKaryawanBu(content, params) {
    const isBu = Session.user.jenis === "bu";
    const head = pageHead("Karyawan PPU BU", "Status pembayaran peserta dan keluarga per bulan tagih.");
    const metrics = document.createElement("div");
    metrics.append(metricCards([{icon: "check-circle", tone: "success", label: "Total Peserta Bayar"}, {icon: "progress", tone: "warning", label: "Total Peserta Nyicil"}, {icon: "x-circle", tone: "error", label: "Total Peserta Belum Bayar"}]));
    const f = {bulan: params.bulan || "", q: params.q || "", bu: params.bu || "", status: "", bayar: ""};
    const table = dataTable({pageSize: 10, sort: "", lazy: true, fetch: ({page, size, sort, dir}) => api("/api/karyawan/search", {method: "POST", body: {tahun: App.year, bulan: f.bulan, q: f.q, status: f.status, bu: isBu ? "" : f.bu, bayar: f.bayar, sort: sort || "", dir, page, size}}),
        columns: [
            !isBu && {key: "nama_bu", label: "Nama Badan Usaha", min: 190},
            {key: "nama_peserta", label: "Nama Peserta", width: 150},
            {key: "nama_keluarga", label: "Nama Peserta/Keluarga", strong: true, ...(isBu ? {min: 212} : {width: 212})},
            {key: "status", label: "Status Peserta", width: 152},
            {key: "bulan_menunggak", label: "Bulan Menunggak", num: true, width: 172, render: r => formatNumber(r.bulan_menunggak)},
            {key: "nominal_tagihan", label: "Tagihan", num: true, width: 130, render: r => formatRupiah(r.nominal_tagihan)},
            {key: "jumlah_bayar", label: "Nominal Pembayaran", num: true, width: 196, render: r => r.tanggal_bayar || r.jumlah_bayar ? formatRupiah(r.jumlah_bayar) : "-"},
            {key: "tanggal_bayar", label: "Terakhir Pembayaran", width: 196, render: r => formatDate(r.tanggal_bayar)},
            {key: "status_bayar", label: "Status Bayar", width: 140, render: r => statusBadge(...(BAYAR[r.status_bayar] || [r.status_bayar, "brand"]))},
            {key: "_aksi", label: "Aksi", center: true, width: 64, sortable: false, render: () => rowActions([{label: "Lihat detail", icon: "eye"}]), mount: (td, r) => bindRowActions(td, [{label: "Lihat detail", onClick: () => karyawanBuDetail(r, f.bulan)}])},
        ].filter(Boolean)});
    const reload = () => table.reload();
    const buField = !isBu && combobox({label: "Badan Usaha", value: f.bu, allLabel: "Semua badan usaha", placeholder: "Semua badan usaha", onChange: v => { f.bu = v; reload(); }});
    const filters = toolbar([
        searchField({label: "Cari", placeholder: "Cari nama peserta atau keluarga", value: f.q, onInput: v => { f.q = v; reload(); }}),
        buField,
        selectField({label: "Status Peserta", options: STATUS_PESERTA, placeholder: "Semua status", onChange: v => { f.status = v; reload(); }}),
        selectField({label: "Status Bayar", options: Object.entries(BAYAR).map(([value, [label]]) => ({value, label})), placeholder: "Semua status bayar", onChange: v => { f.bayar = v; reload(); }}),
    ]);
    content.append(head, metrics, card({title: "Daftar Karyawan", desc: "Peserta dan keluarga pada bulan tagih terpilih.", toolbar: filters, body: table}));
    const loadMeta = async () => {
        try {
            const meta = await api("/api/karyawan/meta", {query: {tahun: App.year, bulan: f.bulan}});
            const months = (meta.months || []).map(m => m.bulan ?? m);
            f.bulan = meta.bulan;
            if (!months.length) {
                metrics.replaceChildren(emptyState({title: "Belum ada data Karyawan", desc: `Data Karyawan PPU BU tahun ${App.year} belum diupload.`}));
                table.setRows([]); return;
            }
            $(".p-page-actions", head)?.remove();
            head.append(monthSelect(months, f.bulan, v => { f.bulan = v; loadMeta(); }));
            const s = meta.summary || {};
            metrics.replaceChildren(metricCards([
                {icon: "check-circle", tone: "success", label: "Total Peserta Bayar", value: formatNumber(s.lunas), note: `Lunas, ${f.bulan} ${App.year}`},
                {icon: "progress", tone: "warning", label: "Total Peserta Nyicil", value: formatNumber(s.nyicil), note: `Bayar sebagian, ${f.bulan} ${App.year}`},
                {icon: "x-circle", tone: "error", label: "Total Peserta Belum Bayar", value: formatNumber(s.belum), note: `Belum ada pembayaran, ${f.bulan} ${App.year}`},
            ]));
            if (buField) { buField.setOptions((meta.businesses || []).map(n => ({value: n, label: n}))); buField.setValue(f.bu); }
            reload();
        } catch (e) { metrics.replaceChildren(errorState(e, loadMeta)); table.setError(e); }
    };
    table.setLoading();
    loadMeta();
}

function karyawanBuDetail(r, bulan) {
    const body = document.createElement("div");
    body.style.cssText = "display:flex;flex-direction:column;gap:16px";
    body.innerHTML = html`<p class="p-modal-sub">${r.status} · ${r.nama_bu} · Bulan tagih ${bulan} ${App.year}</p><dl class="p-dl"><dt>Peserta</dt><dd>${r.nama_peserta}</dd><dt>Peserta/Keluarga</dt><dd>${r.nama_keluarga}</dd><dt>Kode BU</dt><dd>${r.kode_bu}</dd><dt>Bulan Menunggak</dt><dd>${formatNumber(r.bulan_menunggak)}</dd><dt>Tagihan</dt><dd>${formatRupiah(r.nominal_tagihan)}</dd><dt>Status Bayar</dt><dd>${statusBadge(...(BAYAR[r.status_bayar] || [r.status_bayar, "brand"]))}</dd></dl>`;
    const t = dataTable({pagination: false, rowNo: true, pageSize: 12, sizes: [12], columns: [
        {key: "bulan", label: "Bulan", strong: true, sortable: false},
        {key: "bulan_menunggak", label: "Bulan Menunggak", num: true, sortable: false, render: h => formatNumber(h.bulan_menunggak)},
        {key: "nominal_tagihan", label: "Tagihan", num: true, sortable: false, render: h => formatRupiah(h.nominal_tagihan)},
        {key: "tanggal_bayar", label: "Tanggal Bayar", sortable: false, render: h => formatDate(h.tanggal_bayar)},
        {key: "jumlah_bayar", label: "Nominal Bayar", num: true, sortable: false, render: h => h.jumlah_bayar == null ? "-" : formatRupiah(h.jumlah_bayar)},
    ], emptyTitle: "Belum ada riwayat"});
    t.setLoading();
    body.append(card({title: "Riwayat Pembayaran", desc: `Januari s.d. ${bulan} ${App.year}.`, body: t}));
    api("/api/karyawan/riwayat", {method: "POST", body: {tahun: App.year, noka: r.noka_keluarga, bulan}}).then(d => t.setRows(d.rows)).catch(e => t.setError(e));
    openModal({title: r.nama_keluarga, size: "md", body});
}
