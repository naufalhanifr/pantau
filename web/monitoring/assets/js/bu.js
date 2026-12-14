// Badan Usaha → Monitoring BU (tab L2, L3, SKK, Lapse), BU L2, BU L3. Data dan agregat dari server (/api/bu/*).
const JENIS_AKTIVITAS = [
    {value: "lapangan", label: "Pemeriksaan Lapangan"},
    {value: "kantor", label: "Pemeriksaan Kantor"},
    {value: "skk", label: "SKK"},
    {value: "lapse", label: "Lapse"},
];
const jenisLabel = v => JENIS_AKTIVITAS.find(j => j.value === v)?.label || v;
function kategoriBadges(k) {
    const list = k?.length ? k : ["Lainnya"];
    return html`<span class="p-badges">${list.map(x => html`<span class="p-badge">${x}</span>`)}</span>`;
}
const kategoriText = k => (k?.length ? k.join(", ") : "Lainnya");
// Periode Dari s.d. bulan dibagi antarhalaman Badan Usaha; bawaan dari server (bulan awal-akhir data L2).
function buPeriod(r) { return Period.get("badan", r.months || [], [r.dari, r.sampai]); }

// ---------- Monitoring BU ----------
const BU_TABS = [
    {value: "l2", label: "L2", desc: "BU yang menunggak di bulan berjalan sampai jumlah bulan menunggaknya 24."},
    {value: "l3", label: "L3", desc: "BU yang menunggak di tahun sebelumnya. Jumlah BU dan tunggakan memakai daftar L3 terbaru."},
    {value: "skk", label: "SKK", desc: "BU yang diundang ke kegiatan khusus bersama kejaksaan pada rentang bulan."},
    {value: "lapse", label: "Lapse", desc: "BU yang ditutup pada rentang bulan."},
];

function renderBuMonitoring(content, params) {
    const list = BU_TABS.filter(t => (t.value !== "l2" || Session.can("bu_l2")) && (t.value !== "l3" || Session.can("bu_l3")));
    let tab = list.some(t => t.value === params.tab) ? params.tab : list[0].value;
    let from, to, data, charts = [];
    const head = pageHead("Monitoring BU", "");
    const body = Object.assign(document.createElement("div"), {style: "display:flex;flex-direction:column;gap:24px"});
    content.append(head, tabs(list, tab, t => { tab = t; history.replaceState(null, "", "#/bu/monitoring?tab=" + t); draw(); }), body);
    const cleanCharts = () => { charts.forEach(c => c.destroy()); charts = []; };

    const get = latestRequest();
    async function load() {
        cleanCharts();
        body.replaceChildren(metricCards([{icon: "building", label: ""}, {icon: "clipboard", label: ""}, {icon: "alert", label: ""}]));
        if (tab === "l2") {
            const g = Object.assign(document.createElement("div"), {className: "p-grid-2"});
            g.append(skeletonCard("Total BU per Bulan"), skeletonCard("Tunggakan dan Pembayaran per Bulan"));
            body.append(g);
        }
        body.append(skeletonCard("", {rows: 5, cols: 6, pagination: true}));
        try { data = await get("/api/bu/monitoring", {query: {tahun: App.year, dari: from, sampai: to}}); }
        catch (e) { if (!isAbort(e)) body.replaceChildren(errorState(e, load)); return; }
        if (!from) {
            [from, to] = buPeriod(data);
            if (from !== data.dari || to !== data.sampai) return load();
        }
        if (!$(".p-page-actions", head)) {
            head.append(periodFilter({months: data.months?.length ? data.months : MONTHS, from, to, onChange: (a, b) => { from = a; to = b; Period.set("badan", a, b); load(); }}));
        }
        draw();
    }
    function draw() {
        if (!data) return;
        cleanCharts();
        const t = BU_TABS.find(x => x.value === tab), d = data[tab] || {};
        setHeadDesc(head, t.desc);
        const note = `Rentang ${periodShort(from, to, App.year)}`;
        const name = `BU ${t.label}`;
        const cards = {
            l2: [{icon: "building-l2", label: "Jumlah BU L2", value: formatNumber(d.jumlah_bu), note},
                {icon: "clipboard", label: "Total Aktivitas", value: formatNumber(d.total_aktivitas), note: "Aktivitas pada BU L2"},
                {icon: "alert", tone: "warning", label: "Total Tunggakan", value: formatRupiah(d.total_tunggakan), note}],
            l3: [{icon: "building-l3", label: "Jumlah BU L3", value: formatNumber(d.jumlah_bu), note: `Daftar L3 ${App.year}`},
                {icon: "clipboard", label: "Total Aktivitas", value: formatNumber(d.total_aktivitas), note},
                {icon: "alert", tone: "warning", label: "Total Tunggakan", value: formatRupiah(d.total_tunggakan), note: `Daftar L3 ${App.year}`}],
            skk: [{icon: "building-skk", label: "Jumlah BU SKK", value: formatNumber(d.jumlah_bu), note},
                {icon: "user-check", tone: "success", label: "Kehadiran", value: formatNumber(d.kehadiran), note: "BU SKK yang hadir"},
                {icon: "alert", tone: "warning", label: "Total Tunggakan", value: formatRupiah(d.total_tunggakan), note}],
            lapse: [{icon: "building-lapse", label: "Jumlah BU Lapse", value: formatNumber(d.jumlah_bu), note},
                {icon: "alert", tone: "warning", label: "Total Tunggakan", value: formatRupiah(d.total_tunggakan), note}],
        }[tab];
        body.replaceChildren(metricCards(cards));
        if (tab === "l2") {
            const grid = Object.assign(document.createElement("div"), {className: "p-grid-2"});
            const chart = (title, series, money) => {
                const canvas = document.createElement("canvas");
                canvas.setAttribute("role", "img"); canvas.setAttribute("aria-label", title);
                const box = Object.assign(document.createElement("div"), {className: "p-chart"});
                const cb = Object.assign(document.createElement("div"), {className: "p-card-body"});
                cb.style.cssText = "display:flex;flex-direction:column;gap:8px";
                const trend = d.trend || [];
                if (!trend.length) cb.append(emptyState({title: "Belum ada data pada periode ini", desc: "Ubah rentang bulan di atas."}));
                else { box.append(canvas); cb.append(box); }
                grid.append(card({title, body: cb}));
                if (!trend.length) return;
                const data = series.map(s => ({...s, data: trend.map(r => r[s.key])}));
                const c = lineChart(canvas, {labels: trend.map(r => r.bulan.slice(0, 3)), money, series: data});
                charts.push(c);
                cb.append(chartLegend(c, data));
            };
            body.append(grid);
            chart("Total BU per Bulan", [{label: "Total BU", key: "jumlah_bu", color: "--pantau-chart-tagihan"}], false);
            chart("Tunggakan dan Pembayaran per Bulan", [{label: "Total Tunggakan", key: "tunggakan", color: "--pantau-chart-sisa"}, {label: "Pembayaran", key: "pembayaran", color: "--pantau-chart-pembayaran"}], true);
        }
        const top = dataTable({pageSize: 5, sizes: [5], sort: "tunggakan", columns: [
            {key: "kode_bu", label: "Kode BU", width: 108},
            {key: "nama_bu", label: "Nama Badan Usaha"},
            {key: "kategori", label: "Kategori", width: 130, sortable: false, render: r => kategoriBadges(r.kategori)},
            {key: "tunggakan", label: "Total Tunggakan", num: true, width: 170, render: r => formatRupiah(r.tunggakan)},
            {key: "terakhir", label: "Aktivitas Terakhir", width: 260, sortable: false, render: r => r.aktivitas_terakhir ? html`<span class="p-truncate" title="${r.terakhir}">${r.terakhir}</span>` : "-"},
            ...lihatColumn(tab === "l3" || (tab !== "l2" && !Session.can("bu_l2")) ? "bu_l3" : "bu_l2", r => buTopLihat(tab, r, from, to)),
        ], emptyTitle: "Belum ada data pada periode ini"});
        body.append(card({title: `10 ${name} dengan Total Tunggakan Tertinggi`, body: top}));
        top.setRows((d.top || []).map(r => ({...r, tunggakan: Number(r.tunggakan) || 0, terakhir: r.aktivitas_terakhir ? `${jenisLabel(r.aktivitas_terakhir.jenis)}, ${formatDate(r.aktivitas_terakhir.tanggal)}` : ""})));
    }
    load();
    return cleanCharts;
}

// Aksi Lihat tabel 10 BU teratas: semua tab membuka buAktivitasModal. Baris Monitoring ringkas, jadi baris lengkapnya dibentuk/diambil dulu.
async function buTopLihat(tab, r, from, to) {
    try {
        if (tab === "l3") {
            const found = (await api("/api/bu/l3", {query: {tahun: App.year, q: r.kode_bu}})).rows.find(x => x.kode_bu === r.kode_bu);
            return found ? buAktivitasModal({...found, sisa_piutang: Number(found.sisa_piutang) || 0, aktivitas: Number(found.aktivitas) || 0, jml_bulan_menunggak: Number(found.jml_bulan_menunggak) || 0}, from, to) : toast("Data BU tidak ditemukan.", "error");
        }
        const base = {kode_bu: r.kode_bu, nama_bu: r.nama_bu, aktivitas: Number(r.aktivitas) || 0};
        if (tab === "l2") {
            // Bulan Tagih = bulan BU itu benar-benar ada di data L2 pada rentang filter (bukan rentangnya).
            const rows = (await api("/api/bu/l2", {query: {tahun: App.year, dari: from, sampai: to, q: r.kode_bu}})).rows.filter(x => x.kode_bu === r.kode_bu);
            const bulan = rows.map(x => MONTHS.indexOf(x.bulan)).sort((p, q) => p - q).map(i => MONTHS_SHORT[i]).join(", ");
            return buAktivitasModal({...base, total: true, bulan: bulan ? `${bulan} ${App.year}` : "-", sisa_piutang: r.tunggakan, status: r.tunggakan > 0 ? "Belum Bayar" : "Lunas"}, from, to);
        }
        buAktivitasModal({...base, kategori: r.kategori, tunggakan: r.tunggakan}, from, to);
    } catch (e) { toast(e.message, "error"); }
}

// ---------- BU L2 dan BU L3 ----------
const BU_LEVEL = {
    l2: {menu: "bu_l2", title: "BU L2", desc: "BU yang menunggak di bulan berjalan sampai jumlah bulan menunggaknya 24."},
    l3: {menu: "bu_l3", title: "BU L3", desc: "BU yang menunggak di tahun sebelumnya. Filter periode hanya menyaring jumlah aktivitas."},
};

function renderBuList(level) {
    return (content, params) => {
        const L = BU_LEVEL[level];
        let from, to, q = params.q || "", jenis = "", status = "";
        const head = pageHead(L.title, L.desc);
        const reload = () => load();
        const filters = [
            searchField({placeholder: "Cari nama BU atau Kode BU", value: q, onInput: v => { q = v; reload(); }}),
            selectField({label: "Jenis Aktivitas", options: JENIS_AKTIVITAS, placeholder: "Semua jenis", onChange: v => { jenis = v; reload(); }}),
            level === "l2" && selectField({label: "Status", options: ["Belum Bayar", "Lunas"], placeholder: "Semua status", onChange: v => { status = v; reload(); }}),
        ];
        const canU = Session.can(L.menu, "ubah"), canH = Session.can(L.menu, "hapus");
        const acts = r => [
            {label: "Lihat", icon: "eye", onClick: () => buAktivitasModal(r, from, to)},
            canU && {label: "Ubah", onClick: () => buEditModal(level, r, reload)},
            canH && {label: "Hapus", danger: true, onClick: () => buDelete(level, r, reload)},
        ];
        const cols = level === "l2" ? [
            {key: "kode_bu", label: "Kode BU", width: 110},
            {key: "nama_bu", label: "Nama BU", min: 150},
            {key: "bulan", label: "Bulan Tagih", width: 130},
            {key: "sisa_piutang", label: "Sisa Piutang", num: true, width: 160, render: r => formatRupiah(r.sisa_piutang)},
            {key: "status", label: "Status", width: 140, render: r => statusBadge(r.status, r.status === "Lunas" ? "success" : "warning")},
            {key: "aktivitas", label: "Jumlah Aktivitas", num: true, width: 164, render: r => formatNumber(r.aktivitas)},
        ] : [
            {key: "kode_bu", label: "Kode BU", width: 112},
            {key: "nama_bu", label: "Nama BU"},
            {key: "sisa_piutang", label: "Sisa Piutang", num: true, width: 160, render: r => formatRupiah(r.sisa_piutang)},
            {key: "status_kepatuhan", label: "Status Kepatuhan", width: 171, render: r => r.status_kepatuhan ? statusBadge(r.status_kepatuhan, r.status_kepatuhan === "Lunas" ? "success" : "brand") : "-"},
            {key: "kondisi_bu", label: "Kondisi Badan Usaha", width: 173, sortable: false, render: kondisiBadge},
        ];
        const table = dataTable({sort: "sisa_piutang", columns: [...cols,
            {key: "_aksi", label: "Aksi", center: true, width: 64, sortable: false, render: r => rowActions(acts(r)), mount: (td, r) => bindRowActions(td, acts(r))}],
            emptyTitle: "Tidak ada BU yang cocok", emptyDesc: "Ubah rentang bulan, kata kunci, atau filter."});
        table.setLoading();
        content.append(head, card({title: `Daftar ${L.title}`, toolbar: toolbar(filters), body: table}));
        let seq = 0;
        async function load() {
            const my = ++seq;
            table.setLoading();
            let r;
            try { r = await api(`/api/bu/${level}`, {query: {tahun: App.year, dari: from, sampai: to, q, jenis, status}}); }
            catch (e) { if (my === seq) table.setError(e, load); return; }
            if (my !== seq) return;
            if (!from) {
                [from, to] = buPeriod(r);
                if (from !== r.dari || to !== r.sampai) return load();
            }
            if (!$(".p-page-actions", head)) {
                head.append(periodFilter({months: r.months?.length ? r.months : MONTHS, from, to, onChange: (a, b) => { from = a; to = b; Period.set("badan", a, b); load(); }}));
            }
            table.setRows((r.rows || []).map(x => ({...x, sisa_piutang: Number(x.sisa_piutang) || 0, aktivitas: Number(x.aktivitas) || 0, jml_bulan_menunggak: Number(x.jml_bulan_menunggak) || 0})));
        }
        load();
    };
}

// Modal Lihat: riwayat aktivitas BU pada periode (hanya baca).
function buAktivitasModal(bu, from, to) {
    const t = dataTable({pageSize: 10, sizes: [10], sort: "tanggal", columns: [
        {key: "tanggal", label: "Tanggal", width: 216, render: r => formatDateLong(r.tanggal)},
        {key: "jenis", label: "Jenis", width: 190, render: r => jenisLabel(r.jenis)},
        {key: "hasil", label: "Hasil", width: 130, sortable: false, render: r => hasilBadge(r)},
        {key: "catatan", label: "Catatan", sortable: false, render: r => html`<span class="p-truncate" title="${r.catatan || ""}">${r.catatan || "-"}</span>`},
    ], emptyTitle: "Belum ada aktivitas pada periode ini"});
    const body = document.createElement("div");
    body.className = "p-form";
    const l3 = "status_kepatuhan" in bu;
    const info = l3
        ? [["Kode BU", bu.kode_bu], ["Nama BU", bu.nama_bu], ["Jml Bulan Menunggak", formatNumber(bu.jml_bulan_menunggak)], ["Sisa Piutang", formatRupiah(bu.sisa_piutang)],
            ["Tgl Terakhir Bayar", formatDateShort(bu.tanggal_terakhir_bayar)], ["Status Kepatuhan", bu.status_kepatuhan || "-"], ["Kondisi BU", bu.kondisi_bu || "-"], ["Jumlah Aktivitas", formatNumber(bu.aktivitas)]]
        : "bulan" in bu
            ? [["Kode BU", bu.kode_bu], ["Nama BU", bu.nama_bu], ["Bulan Tagih", bu.bulan || "-"], [bu.total ? "Total Tunggakan" : "Sisa Piutang", formatRupiah(bu.sisa_piutang)], ["Status", bu.status || "-"], ["Jumlah Aktivitas", formatNumber(bu.aktivitas)]]
            : [["Kode BU", bu.kode_bu], ["Nama BU", bu.nama_bu], ["Kategori", kategoriText(bu.kategori)], ["Total Tunggakan", formatRupiah(bu.tunggakan)], ["Jumlah Aktivitas", formatNumber(bu.aktivitas)]];
    body.innerHTML = descGrid(info);
    body.append(card({body: t}));
    t.setLoading();
    openModal({title: "Riwayat Aktivitas", size: "lg", body});
    const load = () => api("/api/bu/aktivitas", {query: {kode_bu: bu.kode_bu, tahun: App.year, dari: from, sampai: to}}).then(r => t.setRows(r.rows)).catch(e => t.setError(e, load));
    load();
}
// Kondisi BU L3: Ditemukan netral, Tidak Ditemukan kuning (bukan hijau/merah agar tidak tertukar dengan Status); kosong "-".
const kondisiBadge = r => r.kondisi_bu ? statusBadge(r.kondisi_bu, r.kondisi_bu === "Ditemukan" ? "neutral" : "warning") : "-";
// Badge hasil aktivitas; null = Belum diisi (peringatan bila tanggal sudah lewat).
function hasilBadge(r) {
    if (r.jenis === "lapse") return "-";
    if (!r.hasil) return statusBadge("Belum diisi", r.perlu_diisi ? "warning" : "brand");
    return html`<span class="p-badge ${["Ya", "Hadir"].includes(r.hasil) ? "p-badge-success" : ""}">${r.hasil}</span>`;
}

// Angka dari isian (kosong → 0); NaN bila bukan angka.
const numVal = f => { const v = f.input.value.trim(); return v === "" ? 0 : Number(v); };
function moneyField(label, value) { const f = textField(label, value ?? 0, {type: "number"}); f.input.min = "0"; f.input.step = "1"; f.input.inputMode = "numeric"; return f; }

function buEditModal(level, r, done) {
    const form = document.createElement("div");
    form.className = "p-form-grid";
    const kode = textField("Kode BU", r.kode_bu, {disabled: true});
    const nama = textField("Nama BU", r.nama_bu);
    const jml = textField("Jml Bulan Menunggak", r.jml_bulan_menunggak, {type: "number"}); jml.input.min = "0";
    let f;
    if (level === "l2") {
        f = {total: moneyField("Total Piutang", r.total_piutang), bayar: moneyField("Jumlah Bayar", r.jumlah_bayar),
            tgl: textField("Tanggal Bayar", r.tanggal_bayar || "", {type: "date"}), sisa: textField("Sisa Piutang", "", {disabled: true})};
        form.append(kode, textField("Bulan Tagih", `${r.bulan} ${App.year}`, {disabled: true}), nama, jml, f.total, f.bayar, f.sisa, f.tgl);
    } else {
        f = {total: moneyField("Nilai Piutang per 31 Des", r.nilai_piutang), bayar: moneyField("Piutang Terbayar", r.piutang_terbayar),
            sisa: textField("Sisa Piutang", "", {disabled: true}),
            tgl: textField("Tanggal Terakhir Bayar", r.tanggal_terakhir_bayar || "", {type: "date"}),
            status: selectField({label: "Status Kepatuhan", options: ["Dalam Pemantauan", "Lunas"], placeholder: "Belum diisi", value: r.status_kepatuhan || ""}),
            kondisi: selectField({label: "Kondisi Badan Usaha", options: ["Ditemukan", "Tidak Ditemukan"], placeholder: "Belum diisi", value: r.kondisi_bu || ""})};
        form.append(kode, nama, jml, f.total, f.bayar, f.tgl, f.status, f.kondisi, f.sisa);
    }
    nama.classList.add("p-span-2"); if (level === "l3") kode.classList.add("p-span-2");
    const calc = () => { const s = numVal(f.total) - numVal(f.bayar); f.sisa.input.value = isNaN(s) ? "-" : formatRupiah(Math.max(0, s)) + (level === "l2" ? (s <= 0 ? " · Lunas" : " · Belum Bayar") : ""); };
    [f.total, f.bayar].forEach(x => x.input.addEventListener("input", calc)); calc();
    openModal({title: `Ubah ${BU_LEVEL[level].title}`, size: "md", body: form, footer: [
        {label: "Batal", kind: "secondary"},
        {label: "Simpan", onClick: async () => {
            [nama, jml, f.total, f.bayar].forEach(x => x.error(""));
            let bad = false;
            if (!nama.input.value.trim()) { nama.error("Nama BU wajib diisi."); bad = true; }
            [jml, f.total, f.bayar].forEach(x => { const v = numVal(x); if (isNaN(v) || v < 0 || !Number.isInteger(v)) { x.error("Isi bilangan bulat 0 atau lebih."); bad = true; } });
            if (!bad && numVal(f.bayar) > numVal(f.total)) { f.bayar.error(`${level === "l2" ? "Jumlah Bayar" : "Piutang Terbayar"} tidak boleh melebihi ${level === "l2" ? "Total Piutang" : "Nilai Piutang"}.`); bad = true; }
            if (bad) return false;
            const body = level === "l2"
                ? {nama_bu: nama.input.value.trim(), jml_bulan_menunggak: numVal(jml), total_piutang: numVal(f.total), jumlah_bayar: numVal(f.bayar), tanggal_bayar: f.tgl.input.value || null}
                : {nama_bu: nama.input.value.trim(), jml_bulan_menunggak: numVal(jml), nilai_piutang: numVal(f.total), piutang_terbayar: numVal(f.bayar), tanggal_terakhir_bayar: f.tgl.input.value || null, status_kepatuhan: $("select", f.status).value || null, kondisi_bu: $("select", f.kondisi).value || null};
            try { await api(`/api/bu/${level}/${r.id}`, {method: "PUT", body}); }
            catch (e) {
                if (e.status === 422 && /Bayar|Terbayar/.test(e.message)) f.bayar.error(e.message);
                else toast(e.message, "error");
                return false;
            }
            toast(`${r.nama_bu} disimpan.`); done();
        }},
    ]});
    nama.input.focus();
}

async function buDelete(level, r, done) {
    const where = level === "l2" ? `daftar BU L2 bulan ${r.bulan} ${App.year}` : `daftar BU L3 ${App.year}`;
    if (!await confirmDialog({title: "Hapus BU", message: `${r.kode_bu} · ${r.nama_bu} akan dikeluarkan dari ${where}.\nRiwayat aktivitas BU ini tetap tersimpan.`, confirmText: "Hapus"})) return;
    try { await api(`/api/bu/${level}/${r.id}`, {method: "DELETE"}); toast(`${r.nama_bu} dihapus dari daftar.`); done(); }
    catch (e) { toast(e.message, "error"); }
}
