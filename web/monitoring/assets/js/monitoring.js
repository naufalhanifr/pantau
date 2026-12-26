// Alih Segmen → Monitoring. Pegawai: tab PPU BU dan PPU PN sesuai hak Lihat. Akun BU/SKPD/Satker: tanpa tab, hanya data sendiri.
const BU_COLUMNS = [
    {key: "kode_bu", label: "Kode BU", width: 112},
    {key: "nama_bu", label: "Nama Badan Usaha"},
    {key: "tagihan", label: "Tagihan", num: true, width: 160, render: r => formatRupiah(r.tagihan)},
    {key: "bayar", label: "Pembayaran", num: true, width: 160, render: r => formatRupiah(r.bayar)},
    {key: "sisa", label: "Sisa Tagihan", num: true, width: 160, render: r => formatRupiah(r.sisa)},
];
const TREND_SERIES = [
    {key: "tagihan", label: "Tagihan", color: "--pantau-chart-tagihan"},
    {key: "bayar", label: "Pembayaran", color: "--pantau-chart-pembayaran"},
    {key: "sisa", label: "Sisa Tagihan", color: "--pantau-chart-sisa"},
];

function renderMonitoring(content, params) {
    const u = Session.user;
    const tabsAllowed = [Session.can("ppu_bu") && {value: "bu", label: "PPU BU"}, Session.can("ppu_pn") && {value: "pn", label: "PPU PN"}].filter(Boolean);
    let tab = tabsAllowed.some(t => t.value === params.tab) ? params.tab : tabsAllowed[0]?.value;
    const head = pageHead("Monitoring", "");
    const body = document.createElement("div");
    body.style.cssText = "display:flex;flex-direction:column;gap:24px";
    content.append(head);
    if (Session.internal && tabsAllowed.length > 1) content.append(tabs(tabsAllowed, tab, t => { tab = t; history.replaceState(null, "", "#/monitoring?tab=" + t); show(); }));
    content.append(body);
    let charts = [];
    const show = () => {
        charts.forEach(c => c.destroy()); charts = [];
        $(".p-page-actions", head)?.remove();
        body.innerHTML = "";
        (tab === "bu" ? monitoringBu : monitoringPn)(head, body, c => charts.push(c));
    };
    show();
    return () => charts.forEach(c => c.destroy());
}

function setHeadActions(head, el) { $(".p-page-actions", head)?.remove(); head.append(el); }
function setHeadDesc(head, text) {
    let p = $(".p-page-desc", head);
    if (!p) { p = document.createElement("p"); p.className = "p-page-desc"; $("div", head).append(p); }
    p.textContent = text;
}

async function monitoringBu(head, body, keepChart) {
    const isBu = Session.user.jenis === "bu";
    const metrics = document.createElement("div");
    metrics.append(metricCards([{icon: "wallet", label: "Total Tagihan"}, {icon: "payment", tone: "success", label: "Total Pembayaran"}, {icon: "hourglass", tone: "warning", label: "Sisa Tagihan"}]));
    const ph = Object.assign(document.createElement("div"), {style: "display:flex;flex-direction:column;gap:24px"});
    ph.append(skeletonCard("Tren per Bulan"), ...(isBu ? [skeletonCard("Tagihan dan Pembayaran per Bulan", {rows: 12, cols: 4})] : [skeletonCard("Badan Usaha Pembayaran Tertinggi", {rows: 5, cols: 6, pagination: true}), skeletonCard("Badan Usaha Tagihan Tertinggi", {rows: 5, cols: 6, pagination: true})]));
    body.append(metrics, ph);
    let rows;
    try { rows = await BuData.load(); } catch (e) { ph.remove(); metrics.replaceWith(errorState(e, () => App.route())); return; }
    ph.remove();
    const months = BuData.months(rows);
    let [from, to] = Period.get("bu", months, BuData.defaultRange(rows));
    const nama = isBu ? (rows[0]?.nama_bu || Session.user.nama) : "";
    const chartCanvas = document.createElement("canvas");
    chartCanvas.setAttribute("role", "img"); chartCanvas.setAttribute("aria-label", "Grafik tren tagihan, pembayaran, dan sisa tagihan per bulan");
    const chartBox = Object.assign(document.createElement("div"), {className: "p-chart"});
    chartBox.append(chartCanvas);
    const chartBody = Object.assign(document.createElement("div"), {className: "p-card-body"});
    chartBody.style.cssText = "display:flex;flex-direction:column;gap:8px";
    const chartCard = card({title: "Tren per Bulan", desc: "Tagihan, pembayaran, dan sisa tagihan. Pilih seri untuk menampilkan atau menyembunyikan.", body: chartBody});
    let chart;
    body.append(chartCard);
    let topBayar, topSisa, perBulan;
    if (isBu) {
        perBulan = dataTable({pageSize: 12, sizes: [12], pagination: false, sort: "month", dir: "asc", columns: [
            {key: "month", label: "Bulan", render: r => `${r.bulan} ${App.year}`},
            {key: "tagihan", label: "Tagihan", num: true, width: 200, render: r => formatRupiah(r.tagihan)},
            {key: "bayar", label: "Pembayaran", num: true, width: 200, render: r => formatRupiah(r.bayar)},
            {key: "sisa", label: "Sisa Tagihan", num: true, width: 200, render: r => formatRupiah(r.sisa)},
        ], emptyTitle: "Belum ada data pada periode ini"});
        body.append(card({title: "Tagihan dan Pembayaran per Bulan", body: perBulan}));
    } else {
        const cols = [...BU_COLUMNS, ...lihatColumn("ppu_bu", r => openBusinessDetail(r, rows, from, to))];
        topBayar = dataTable({columns: cols, pageSize: 5, sizes: [5], sort: "bayar", emptyTitle: "Belum ada data pada periode ini"});
        topSisa = dataTable({columns: cols, pageSize: 5, sizes: [5], sort: "sisa", emptyTitle: "Belum ada data pada periode ini"});
        body.append(card({title: "Badan Usaha Pembayaran Tertinggi", body: topBayar}),
            card({title: "Badan Usaha Tagihan Tertinggi", body: topSisa}));
    }
    const draw = () => {
        Period.set("bu", from, to);
        setHeadDesc(head, isBu ? `Pembayaran iuran ${nama} (Kode BU ${Session.user.scope?.kode_bu || ""}). Periode ${periodLabel(from, to, App.year)}.` : `Pemantauan pembayaran iuran BPJS Kesehatan KC Bekasi. Periode ${periodLabel(from, to, App.year)}.`);
        const agg = BuData.aggregate(rows, from, to);
        const sum = k => agg.reduce((s, r) => s + r[k], 0);
        const n = ppuBuNotes(from, to, App.year);
        metrics.replaceChildren(metricCards([
            {icon: "wallet", label: "Total Tagihan", value: formatRupiah(sum("tagihan")), note: n.posisi},
            {icon: "payment", tone: "success", label: "Total Pembayaran", value: formatRupiah(sum("bayar")), note: n.diterima},
            {icon: "hourglass", tone: "warning", label: "Sisa Tagihan", value: formatRupiah(sum("sisa")), note: n.posisi},
        ]));
        const trend = BuData.perMonth(rows, from, to);
        const series = TREND_SERIES.map(s => ({...s, data: trend.map(t => t.has ? t[s.key] : null), hidden: chart?.data.datasets.find(d => d.label === s.label)?.hidden}));
        chart?.destroy();
        chartBody.innerHTML = "";
        if (!trend.some(t => t.has)) chartBody.append(emptyState({title: "Belum ada data pada periode ini", desc: "Ubah rentang bulan di atas."}));
        else {
            chartBody.append(chartBox);
            chart = lineChart(chartCanvas, {labels: trend.map(t => MONTHS_SHORT[t.month - 1]), series});
            keepChart(chart);
            chartBody.append(chartLegend(chart, series));
        }
        if (isBu) perBulan.setRows(trend.filter(t => t.has));
        else {
            topBayar.setRows([...agg].sort((a, b) => b.bayar - a.bayar).slice(0, 10));
            topSisa.setRows([...agg].sort((a, b) => b.sisa - a.sisa).slice(0, 10));
        }
    };
    setHeadActions(head, periodFilter({months: months.length ? months : MONTHS, from, to, onChange: (a, b) => { from = a; to = b; draw(); }}));
    draw();
}

// Kerangka kartu tabel di bawah metrik Monitoring PPU PN, sesuai tampilan tiap jenis akun.
function pnSkeleton(jenis) {
    if (jenis === "satker") return [skeletonCard("Sebaran Lama Menunggak", {rows: 10, cols: 3})];
    if (jenis === "skpd") return [skeletonCard("Tunggakan per Satker", {rows: 10, cols: 4, pagination: true})];
    return [skeletonCard("SKPD Tunggakan Tertinggi", {rows: 5, cols: 5, pagination: true}), skeletonCard("Satker Tunggakan Tertinggi", {rows: 5, cols: 5, pagination: true})];
}

async function monitoringPn(head, body) {
    const jenis = Session.user.jenis;
    const metrics = metricCards([{icon: "building", label: "..."}, {icon: "users", label: "..."}, {icon: "wallet", label: "..."}]);
    const ph = pnSkeleton(jenis);
    body.append(metrics, ...ph);
    let first;
    try { first = await PnData.satker(); } catch (e) { ph.forEach(x => x.remove()); metrics.replaceWith(errorState(e, () => App.route())); return; }
    ph.forEach(x => x.remove());
    const months = first.months || [];
    if (!months.length) { metrics.replaceWith(emptyState({title: "Belum ada data PPU PN", desc: `Data PPU PN tahun ${App.year} belum diupload.`})); return; }
    let [from, to] = Period.get("pn", months, [months[0], months.at(-1)]);
    const holder = document.createElement("div");
    holder.style.cssText = "display:flex;flex-direction:column;gap:24px";
    metrics.replaceWith(holder);
    const draw = async () => {
        Period.set("pn", from, to);
        holder.innerHTML = "";
        holder.append(metricCards([{icon: "building", label: ""}, {icon: "users", label: ""}, {icon: "wallet", label: ""}]), ...pnSkeleton(jenis));
        let data;
        try { data = await PnData.satker(to); } catch (e) { holder.replaceChildren(errorState(e, draw)); return; }
        const pos = `posisi ${to} ${App.year}`;
        const satkers = (data.rows || []).map(r => ({...r, peserta: Number(r.peserta) || 0, tunggakan: Number(r.tunggakan) || 0}));
        const skpd = PnData.skpdRows(data);
        const total = satkers.reduce((s, r) => s + r.tunggakan, 0), peserta = satkers.reduce((s, r) => s + r.peserta, 0);
        holder.innerHTML = "";
        if (jenis === "satker") {
            const sat = Session.user.scope?.satker || satkers[0]?.satker || "";
            setHeadDesc(head, `Tunggakan peserta PPU PN di ${sat}. Posisi ${to} ${App.year}.`);
            const t = dataTable({pageSize: 10, sizes: [10], pagination: false, sort: "urut", dir: "asc", columns: [
                {key: "urut", label: "Lama Menunggak", render: r => r.label},
                {key: "peserta", label: "Peserta", num: true, width: 200, render: r => formatNumber(r.peserta)},
                {key: "tunggakan", label: "Total Tagihan", num: true, width: 220, render: r => formatRupiah(r.tunggakan)},
            ]});
            const m = metricCards([{icon: "user-alert", label: "Peserta Menunggak"}, {icon: "calendar", tone: "brand", label: "Rata-rata Bulan Menunggak"}, {icon: "wallet", label: "Total Tagihan"}]);
            holder.append(m, card({title: "Sebaran Lama Menunggak", body: t}));
            t.setLoading();
            try {
                const r = await api("/api/ppu-pn/sebaran", {query: {tahun: App.year, bulan: to}});
                m.replaceWith(metricCards([{icon: "user-alert", label: "Peserta Menunggak", value: formatNumber(r.peserta), note: "Peserta dan keluarga"}, {icon: "calendar", tone: "brand", label: "Rata-rata Bulan Menunggak", value: Number(r.rata_rata_bulan || 0).toLocaleString("id-ID", {maximumFractionDigits: 1}), note: "Bulan per peserta"}, {icon: "wallet", label: "Total Tagihan", value: formatRupiah(r.tunggakan), note: `Tunggakan, ${pos}`}]));
                t.setRows(r.rows || []);
            } catch (e) { t.setError(e, draw); }
            return;
        }
        const cols = [
            {key: "satker", label: "Satker"},
            jenis !== "skpd" && {key: "skpd", label: "SKPD", width: 260},
            {key: "peserta", label: "Peserta", num: true, width: 140, render: r => formatNumber(r.peserta)},
            {key: "tunggakan", label: "Total Tagihan", num: true, width: 200, render: r => formatRupiah(r.tunggakan)},
        ].filter(Boolean);
        if (jenis === "skpd") {
            setHeadDesc(head, `Tunggakan iuran PPU PN ${Session.user.scope?.skpd || ""}. Posisi ${to} ${App.year}.`);
            const t = dataTable({columns: cols, pageSize: 10, sort: "tunggakan"});
            holder.append(metricCards([
                {icon: "building", label: "Total Satker", value: formatNumber(satkers.length), note: `Posisi ${to} ${App.year}`},
                {icon: "users", tone: "brand", label: "Total Peserta", value: formatNumber(peserta), note: "Peserta dan keluarga"},
                {icon: "wallet", label: "Total Tagihan", value: formatRupiah(total), note: `Tunggakan, ${pos}`},
            ]), card({title: "Tunggakan per Satker", body: t}));
            t.setRows(satkers);
            return;
        }
        setHeadDesc(head, "Pemantauan tunggakan iuran PPU PN KC Bekasi. Posisi bulan terakhir pada rentang yang dipilih.");
        const topSkpd = dataTable({pageSize: 5, sizes: [5], sort: "tunggakan", columns: [
            {key: "skpd", label: "SKPD"},
            {key: "satker", label: "Jumlah Satker", num: true, width: 160, render: r => formatNumber(r.satker)},
            {key: "peserta", label: "Peserta", num: true, width: 140, render: r => formatNumber(r.peserta)},
            {key: "tunggakan", label: "Total Tagihan", num: true, width: 200, render: r => formatRupiah(r.tunggakan)},
            ...lihatColumn("ppu_pn", r => pnDetail(to, r.skpd, "")),
        ]});
        const topSatker = dataTable({columns: [...cols, ...lihatColumn("ppu_pn", r => pnDetail(to, r.skpd, r.satker))], pageSize: 5, sizes: [5], sort: "tunggakan"});
        holder.append(metricCards([
            {icon: "building", label: "Total SKPD", value: formatNumber(skpd.length), note: `Posisi ${to} ${App.year}`},
            {icon: "users", tone: "brand", label: "Total Peserta", value: formatNumber(peserta), note: "Peserta dan keluarga"},
            {icon: "wallet", label: "Total Tagihan", value: formatRupiah(total), note: `Tunggakan, ${pos}`},
        ]), card({title: "SKPD Tunggakan Tertinggi", body: topSkpd}),
        card({title: "Satker Tunggakan Tertinggi", body: topSatker}));
        topSkpd.setRows([...skpd].sort((a, b) => b.tunggakan - a.tunggakan).slice(0, 10));
        topSatker.setRows([...satkers].sort((a, b) => b.tunggakan - a.tunggakan).slice(0, 10));
    };
    setHeadActions(head, periodFilter({months, from, to, onChange: (a, b) => { from = a; to = b; draw(); }}));
    draw();
}
