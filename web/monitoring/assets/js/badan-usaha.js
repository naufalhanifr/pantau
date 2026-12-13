// PPU BU → Badan Usaha: daftar BU pada rentang bulan, cari, dan popup Detail Badan Usaha.
async function renderBadanUsaha(content, params) {
    const head = pageHead("Badan Usaha", "Tagihan dan pembayaran per badan usaha pada rentang bulan terpilih.");
    let q = params.q || "";
    const search = Object.assign(document.createElement("div"), {className: "p-control"});
    search.innerHTML = html`${icon("search")}<input type="search" aria-label="Cari badan usaha atau kode BU" placeholder="Cari badan usaha atau kode BU">`;
    const input = $("input", search); input.value = q;
    let rows = [], from, to;
    const table = dataTable({pageSize: 10, sort: "kode_bu", dir: "asc", columns: [
        ...BU_COLUMNS,
        {key: "_aksi", label: "Detail", center: true, width: 72, sortable: false, render: () => rowActions([{label: "Lihat detail", icon: "eye"}]),
            mount: (td, r) => bindRowActions(td, [{label: "Lihat detail", onClick: () => openBusinessDetail(r, rows, from, to)}])},
    ]});
    table.setLoading();
    content.append(head, card({title: "Daftar Badan Usaha", desc: "Urut kode BU. Tekan Detail untuk riwayat per periode.", right: search, body: table}));
    let all;
    try { all = await BuData.load(); } catch (e) { table.setError(e); return; }
    const months = BuData.months(all);
    [from, to] = Period.get("bu", months, BuData.defaultRange(all));
    const draw = () => {
        Period.set("bu", from, to);
        const term = q.toLowerCase();
        rows = BuData.aggregate(all, from, to);
        table.setRows(rows.filter(r => !term || String(r.nama_bu).toLowerCase().includes(term) || String(r.kode_bu).includes(term)));
    };
    input.addEventListener("input", debounce(() => { q = input.value.trim(); draw(); }));
    head.append(periodFilter({months: months.length ? months : MONTHS, from, to, onChange: (a, b) => { from = a; to = b; draw(); }}));
    draw();
}

function openBusinessDetail(bu, _rows, from, to) {
    const all = BuData.cache[App.year];
    const body = document.createElement("div");
    body.style.cssText = "display:flex;flex-direction:column;gap:16px";
    const note = `Periode ${periodShort(from, to, App.year)}`;
    body.innerHTML = descGrid([["Kode BU", bu.kode_bu], ["Nama BU", bu.nama_bu], ["Periode", periodLabel(from, to, App.year)]]);
    body.append(metricCards([
        {icon: "wallet", label: "Tagihan", value: formatRupiah(bu.tagihan), note},
        {icon: "payment", tone: "success", label: "Total Pembayaran", value: formatRupiah(bu.bayar), note},
        {icon: "hourglass", tone: "warning", label: "Sisa Tagihan", value: formatRupiah(bu.sisa), note},
    ]));
    const t = dataTable({pagination: false, pageSize: 12, sizes: [12], sort: "month", dir: "asc", columns: [
        {key: "month", label: "Periode", strong: true, render: r => `${r.bulan} ${App.year}`},
        {key: "tagihan", label: "Tagihan", num: true, width: 170, render: r => formatRupiah(r.tagihan)},
        {key: "bayar", label: "Pembayaran", num: true, width: 170, render: r => formatRupiah(r.bayar)},
        {key: "sisa", label: "Sisa Tagihan", num: true, width: 170, render: r => formatRupiah(r.sisa)},
    ], emptyTitle: "Belum ada data pada periode ini"});
    body.append(card({title: "Riwayat per Periode", desc: "Tagihan, pembayaran, dan sisa tagihan tiap bulan.", body: t}));
    Promise.resolve(all).then(rows => t.setRows(BuData.perMonth(rows, from, to, bu.kode_bu).filter(r => r.has))).catch(e => t.setError(e));
    openModal({title: "Detail Badan Usaha", size: "lg", body, footer: [
        {label: "Tutup", kind: "secondary"},
        App.allowed("ppu-bu/karyawan") && {label: "Lihat Karyawan", onClick: () => App.go("ppu-bu/karyawan", {bu: bu.nama_bu})},
    ].filter(Boolean)});
}
