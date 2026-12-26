// PPU BU → Badan Usaha: daftar BU pada satu bulan (state "bulan-ppubu", terpisah dari rentang Monitoring), cari, dan popup Detail Badan Usaha.
async function renderBadanUsaha(content, params) {
    const head = pageHead("Badan Usaha", "Tagihan dan pembayaran per badan usaha pada bulan terpilih.");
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
    content.append(head, card({title: "Daftar Badan Usaha", right: search, body: table}));
    let all;
    try { all = await BuData.load(); } catch (e) { table.setError(e, () => { content.replaceChildren(); renderBadanUsaha(content, params); }); return; }
    const months = BuData.months(all);
    const last = months.at(-1) || BuData.defaultRange(all)[1];
    [from, to] = Period.get("bulan-ppubu", months, [last, last]);
    const draw = () => {
        Period.set("bulan-ppubu", from, to);
        const term = q.toLowerCase();
        rows = BuData.aggregate(all, from, to);
        table.setRows(rows.filter(r => !term || String(r.nama_bu).toLowerCase().includes(term) || String(r.kode_bu).includes(term)));
    };
    input.addEventListener("input", debounce(() => { q = input.value.trim(); draw(); }));
    head.append(monthFilter({months: months.length ? months : MONTHS, value: from, onChange: m => { from = to = m; draw(); }}));
    draw();
}

function openBusinessDetail(bu, _rows, from, to) {
    const all = BuData.cache[App.year];
    const body = document.createElement("div");
    body.style.cssText = "display:flex;flex-direction:column;gap:16px";
    const n = ppuBuNotes(from, to, App.year);
    body.innerHTML = descGrid([["Kode BU", bu.kode_bu], ["Nama BU", bu.nama_bu], ["Periode", periodLabel(from, to, App.year)]]);
    body.append(metricCards([
        {icon: "wallet", label: "Tagihan", value: formatRupiah(bu.tagihan), note: n.posisi},
        {icon: "payment", tone: "success", label: "Total Pembayaran", value: formatRupiah(bu.bayar), note: n.diterima},
        {icon: "hourglass", tone: "warning", label: "Sisa Tagihan", value: formatRupiah(bu.sisa), note: n.posisi},
    ]));
    const t = dataTable({pagination: false, pageSize: 12, sizes: [12], sort: "month", dir: "asc", columns: [
        {key: "month", label: "Periode", render: r => `${r.bulan} ${App.year}`},
        {key: "tagihan", label: "Tagihan", num: true, width: 170, render: r => formatRupiah(r.tagihan)},
        {key: "bayar", label: "Pembayaran", num: true, width: 170, render: r => formatRupiah(r.bayar)},
        {key: "sisa", label: "Sisa Tagihan", num: true, width: 170, render: r => formatRupiah(r.sisa)},
    ], emptyTitle: "Belum ada data pada periode ini"});
    body.append(card({body: t}));
    const load = () => Promise.resolve(all).then(rows => t.setRows(BuData.perMonth(rows, from, to, bu.kode_bu).filter(r => r.has))).catch(e => t.setError(e, load));
    load();
    openModal({title: "Detail Badan Usaha", size: "lg", body, footer: [
        {label: "Tutup", kind: "secondary"},
        App.allowed("ppu-bu/karyawan") && {label: "Lihat Karyawan", onClick: () => App.go("ppu-bu/karyawan", {bu: bu.nama_bu})},
    ].filter(Boolean)});
}
