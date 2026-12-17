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
    const table = dataTable({pageSize: 10, sort: "", lazy: true, noWidth: 52, fetch: ({page, size, sort, dir, signal}) => api("/api/karyawan/search", {signal, method: "POST", body: {tahun: App.year, bulan: f.bulan, q: f.q, status: f.status, bu: isBu ? "" : f.bu, bayar: f.bayar, sort: sort || "", dir, page, size}}),
        columns: [
            !isBu && {key: "nama_bu", label: "Badan Usaha", min: 120},
            {key: "nama_keluarga", label: "Peserta", min: 120},
            {key: "status", label: "Status Peserta", width: 154},
            {key: "nominal_tagihan", label: "Tagihan", num: true, width: 166, render: r => formatRupiah(r.nominal_tagihan)},
            {key: "jumlah_bayar", label: "Dibayar", num: true, width: 166, render: r => r.tanggal_bayar || r.jumlah_bayar ? formatRupiah(r.jumlah_bayar) : "-"},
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
    content.append(head, metrics, card({title: "Daftar Karyawan", toolbar: filters, body: table}));
    const get = latestRequest();
    const loadMeta = async () => {
        try {
            const meta = await get("/api/karyawan/meta", {query: {tahun: App.year, bulan: f.bulan}});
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
        } catch (e) { if (isAbort(e)) return; metrics.replaceChildren(errorState(e, loadMeta)); table.setError(e, loadMeta); }
    };
    table.setLoading();
    loadMeta();
}

function karyawanBuDetail(r, bulan) {
    const body = document.createElement("div");
    body.style.cssText = "display:flex;flex-direction:column;gap:16px";
    body.innerHTML = descGrid([["Badan Usaha", r.nama_bu], ["Nama Peserta", r.nama_peserta], ["Peserta/Keluarga", r.nama_keluarga], ["Status Peserta", r.status],
        ["Bulan Menunggak", formatNumber(r.bulan_menunggak)], ["Terakhir Pembayaran", formatDateShort(r.tanggal_bayar)]]);
    const t = dataTable({pagination: false, rowNo: true, pageSize: 12, sizes: [12], columns: [
        {key: "bulan", label: "Bulan", sortable: false, min: 100},
        {key: "bulan_menunggak", label: "Bulan Menunggak", num: true, width: 172, sortable: false, render: h => formatNumber(h.bulan_menunggak)},
        {key: "nominal_tagihan", label: "Tagihan", num: true, width: 166, sortable: false, render: h => formatRupiah(h.nominal_tagihan)},
        {key: "tanggal_bayar", label: "Tanggal Bayar", width: 150, sortable: false, render: h => formatDateShort(h.tanggal_bayar)},
        {key: "jumlah_bayar", label: "Nominal Bayar", num: true, width: 166, sortable: false, render: h => h.jumlah_bayar == null ? "-" : formatRupiah(h.jumlah_bayar)},
    ], emptyTitle: "Belum ada riwayat"});
    t.setLoading();
    body.append(card({body: t}));
    const load = () => api("/api/karyawan/riwayat", {method: "POST", body: {tahun: App.year, noka: r.noka_keluarga, bulan}}).then(d => t.setRows(d.rows)).catch(e => t.setError(e, load));
    load();
    openModal({title: r.nama_keluarga, size: "lg", body});
}
