// Upload Excel per jenis: tabel 12 bulan (Upload/Ganti), upload banyak bulan (Tagihan, Pembayaran), pratinjau spreadsheet
// yang bisa diedit, lalu simpan. PPU PN langsung disimpan setelah konfirmasi (format tetap, tanpa pratinjau grid).
// prefix = awalan kolom di /api/admin/summary; key = kunci baris; fixed = kolom dibaca server dari nama header (tanpa pemetaan).
const JENIS = {
    tagihan: {label: "Tagihan", menu: "ppu_bu", prefix: "tagihan", key: "kode_bu", keyLabel: "Kode BU", count: "Jumlah BU", total: "Total Nominal", nominal: "Tagihan", workspace: true, bulk: true},
    pembayaran: {label: "Pembayaran", menu: "ppu_bu", prefix: "bayar", key: "kode_bu", keyLabel: "Kode BU", count: "Jumlah BU", total: "Total Nominal", nominal: "Pembayaran", workspace: true, bulk: true},
    karyawan: {label: "Karyawan", menu: "ppu_bu", prefix: "karyawan", key: "noka_keluarga", keyLabel: "Noka Peserta/Keluarga", count: "Jumlah Baris", workspace: true, fixed: true},
    ppu_pn: {label: "PPU PN", menu: "ppu_pn", prefix: "ppu", count: "Jumlah Peserta", total: "Total Tunggakan", fixed: true, direct: true},
};
const UPLOAD_DESC = {
    tagihan: "Unggah data tagihan badan usaha per bulan atau banyak bulan sekaligus.",
    pembayaran: "Unggah data pembayaran badan usaha per bulan atau banyak bulan sekaligus.",
    karyawan: "Unggah data karyawan per bulan. Karyawan tidak punya upload banyak bulan sekaligus.",
    ppu_pn: "Unggah file PPU PN dari sumbernya (sheet Gabungan), satu file per bulan. Isi file dicek dulu, baru disimpan.",
};
const MAP_FIELDS = [["kode_bu", "Kode BU", true], ["nama_bu", "Nama BU", false], ["peserta", "Peserta", false], ["nominal", "Nominal", true]];
const NUMERIC_FIELDS = ["peserta", "nominal", "bulan_menunggak", "nominal_tagihan", "jumlah_bayar"];
// Kolom nominal di file rekap (Total Tagihan / Total Bayar) per jenis.
const REKAP_NOMINAL = {tagihan: "tagihan", pembayaran: "bayar"};

const summaryRows = () => api("/api/admin/summary", {query: {tahun: App.year}}).then(r => r.per_bulan);

function renderUpload(content, jenis) {
    const j = JENIS[jenis];
    const filePicker = Object.assign(document.createElement("input"), {type: "file", accept: ".xlsx,.xlsm", hidden: true});
    let pendingMonth = null;
    filePicker.addEventListener("change", () => { const f = filePicker.files[0]; filePicker.value = ""; if (f) readFile(f, pendingMonth); });
    const pick = month => { pendingMonth = month; filePicker.click(); };

    content.append(filePicker, pageHead(`Upload Excel — ${j.label}`, UPLOAD_DESC[jenis], [
        button("Muat ulang", {kind: "secondary", onClick: () => loadMonths()}),
        button("Unduh template", {onClick: () => templateModal(jenis)}),
    ]));

    // Upload per bulan
    const months = dataTable({pagination: false, pageSize: 12, sizes: [12], columns: [
        {key: "bulan", label: "Bulan", strong: true, sortable: false, render: r => `${r.bulan} ${App.year}`},
        {key: "rows", label: j.count, num: true, width: 160, sortable: false, render: r => r.rows ? formatNumber(r.rows) : "-"},
        j.total && {key: "total", label: j.total, num: true, width: 220, sortable: false, render: r => r.rows ? formatRupiah(r.total) : "-"},
        {key: "_aksi", label: "Aksi", center: true, width: 88, sortable: false,
            render: r => rowActions([{label: `${r.rows ? "Ganti" : "Upload"} ${j.label} ${r.bulan}`, icon: r.rows ? "refresh" : "upload"}]),
            mount: (td, r) => bindRowActions(td, [{onClick: () => pick(r.bulan)}])},
    ].filter(Boolean)});
    content.append(card({title: "Upload per Bulan", desc: jenis === "karyawan" ? "Pilih Ganti untuk menimpa bulan yang sudah ada. Satu baris tidak valid menolak seluruh upload." : "Tiap bulan diunggah terpisah. Pilih Ganti untuk menimpa bulan yang sudah ada.", body: months}));
    async function loadMonths() {
        months.setLoading();
        try { months.setRows((await summaryRows()).map(m => ({bulan: m.bulan, rows: m[`${j.prefix}_rows`], total: m[`${j.prefix}_total`]}))); }
        catch (e) { months.setError(e); }
    }
    loadMonths();

    // Upload banyak bulan sekaligus (Tagihan, Pembayaran)
    let zone = null;
    if (j.bulk) {
        zone = document.createElement("div");
        zone.className = "a-dropzone";
        zone.innerHTML = html`${icon("upload", "p-icon-24")}<strong>Seret file Excel ke sini</strong><span>atau pilih dari komputer. Format .xlsx. Satu sheet per bulan; bulan dibaca dari nama sheet atau kolom Periode.</span>`;
        zone.append(button("Pilih file", {kind: "secondary", onClick: () => pick(null)}));
        ["dragenter", "dragover"].forEach(t => zone.addEventListener(t, e => { e.preventDefault(); zone.classList.add("is-dragging"); }));
        ["dragleave", "drop"].forEach(t => zone.addEventListener(t, e => { e.preventDefault(); zone.classList.remove("is-dragging"); }));
        zone.addEventListener("drop", e => { const f = e.dataTransfer.files[0]; if (f) readFile(f, null); });
        const body = document.createElement("div"); body.className = "a-section"; body.append(zone);
        content.append(card({title: "Upload Banyak Bulan Sekaligus", desc: "Hanya untuk Tagihan dan Pembayaran. Satu file, beberapa bulan.", body}));
    }

    // Pratinjau: muncul setelah file terbaca
    const review = card({title: "Pratinjau upload", desc: "Periksa dan perbaiki isi file sebelum disimpan. Klik dua kali untuk mengubah sel; salin/tempel seperti di Excel."});
    review.hidden = true;
    const rv = document.createElement("div"); rv.className = "a-section"; review.append(rv);
    content.append(review);
    let sheets = [], active = 0, grid = null, fileName = "", month = null;

    async function readFile(file, forMonth) {
        if (j.direct) return uploadDirect(file, forMonth);
        zone?.classList.add("is-loading");
        toast(`Membaca ${file.name}...`, "info");
        try {
            const form = new FormData(); form.append("file", file);
            const r = await api("/api/admin/upload", {method: "POST", form, query: {jenis, bulan: forMonth || "", tahun: App.year}});
            fileName = r.filename; month = forMonth;
            sheets = r.sheets.map(s => {
                const mapping = {nominal: s.mapping[REKAP_NOMINAL[jenis]], ...s.mapping};
                if (mapping.nominal === undefined) delete mapping.nominal;
                return {...s, mapping, include: Boolean(s.bulan) && s.rows.length > 0, data: s.rows.map(row => Object.fromEntries(row.map((v, i) => [`c${i}`, v])))};
            });
            active = 0;
            const warnings = applyMonth();
            const other = sheets.find(s => s.jenis && s.jenis !== jenis)?.jenis;
            if (other === "rekap") warnings.push(`File ini berformat rekap. Hanya kolom ${j.label} yang disimpan.`);
            else if (other && JENIS[other]) warnings.push(`Nama file menunjukkan data ${JENIS[other].label}. Pastikan file yang dipilih benar.`);
            drawReview(warnings);
            review.hidden = false;
            review.scrollIntoView({behavior: "smooth", block: "start"});
        } catch (e) {
            toast(`Upload gagal: ${e.message}`, "error");
        } finally { zone?.classList.remove("is-loading"); }
    }
    // Upload per bulan: sheet yang bulannya cocok (atau sheet pertama berisi data) disimpan sebagai bulan yang dipilih.
    function applyMonth() {
        if (!month) return [];
        const match = sheets.findIndex(s => s.bulan === month && s.rows.length);
        const index = match >= 0 ? match : Math.max(0, sheets.findIndex(s => s.rows.length));
        const detected = sheets[index]?.bulan;
        sheets.forEach((s, i) => { s.include = i === index; });
        if (sheets[index]) sheets[index].bulan = month;
        active = index;
        return detected && detected !== month ? [`Sheet ini terbaca sebagai ${detected}, akan disimpan sebagai ${month}.`] : [];
    }
    const fields = () => j.fixed ? [] : MAP_FIELDS;
    function persist() { if (grid && sheets[active]) sheets[active].data = grid.getData(); }

    function drawReview(warnings = []) {
        rv.innerHTML = html`<div class="a-file"><strong>${fileName}</strong><span class="p-hint">${month ? `${j.label} bulan ${month} ${App.year}` : `${sheets.length} sheet`}</span></div>${warnings.length ? html`<p class="p-alert p-alert-warning p-pre">${warnings.join("\n")}</p>` : ""}<div class="a-sheets" role="group" aria-label="Sheet di file"></div><div class="a-mapping"></div><div class="a-grid-host"></div><div class="a-footer"><label class="p-check"><input type="checkbox" checked data-replace><span>Ganti seluruh data bulan yang sama</span></label><span class="p-hint" data-summary></span><div class="a-footer-actions"></div></div>`;
        const change = button("Ganti file", {kind: "secondary", size: "sm", onClick: () => pick(month)});
        $(".a-file", rv).append(change);
        $(".a-footer-actions", rv).append(
            button("Batal", {kind: "secondary", onClick: closeReview}),
            Object.assign(button("Simpan ke Database", {onClick: save}), {id: "uploadSave"}),
        );
        if (month) $("[data-replace]", rv).closest("label").hidden = true;
        grid = null;
        drawSheet();
    }
    function closeReview() { review.hidden = true; sheets = []; grid?.destroy(); grid = null; }
    function drawTabs() {
        const host = $(".a-sheets", rv);
        host.innerHTML = sheets.map((s, i) => html`<span class="a-sheet${i === active ? " is-active" : ""}"><input type="checkbox" data-i="${i}" aria-label="Simpan sheet ${s.name}"${s.include ? raw(" checked") : ""}><button type="button" data-open="${i}"${i === active ? raw(' aria-current="true"') : ""}>${s.name} <small>${s.bulan && s.bulan !== s.name ? `${s.bulan} · ` : s.bulan ? "" : "bulan? · "}${formatNumber(s.data.length)} baris</small></button></span>`).join("");
        const chosen = sheets.filter(s => s.include);
        $("[data-summary]", rv).textContent = `${chosen.length} sheet dipilih · ${formatNumber(chosen.reduce((n, s) => n + s.data.length, 0))} baris`;
    }
    rv.addEventListener("click", e => { const b = e.target.closest("[data-open]"); if (b) { persist(); active = Number(b.dataset.open); drawSheet(); } });
    rv.addEventListener("change", e => {
        const c = e.target.closest("[data-i]");
        if (!c) return;
        const i = Number(c.dataset.i);
        if (month) { sheets.forEach((s, k) => { s.include = c.checked && k === i; }); if (c.checked) sheets[i].bulan = month; return drawSheet(); }
        sheets[i].include = c.checked; drawTabs();
    });
    function drawMapping() {
        const s = sheets[active], host = $(".a-mapping", rv);
        host.innerHTML = "";
        if (!s) return;
        const monthSel = selectField({label: "Bulan sheet ini", options: MONTHS, value: s.bulan || "", placeholder: "Pilih bulan", onChange: v => { s.bulan = v || null; if (v) s.include = true; drawTabs(); drawMapping(); }});
        if (month) $("select", monthSel).disabled = true;
        monthSel.classList.toggle("is-missing", !s.bulan);
        host.append(monthSel);
        const cols = s.headers.map((h, i) => ({value: String(i), label: h || `Kolom ${i + 1}`}));
        fields().forEach(([field, label, required]) => {
            const f = selectField({label: `Kolom ${label}${required ? " *" : ""}`, options: cols, value: s.mapping[field] === undefined ? "" : String(s.mapping[field]), placeholder: "(tidak ada)", onChange: v => {
                persist();
                if (v === "") delete s.mapping[field]; else s.mapping[field] = Number(v);
                drawSheet();
            }});
            f.classList.toggle("is-missing", required && s.mapping[field] === undefined);
            host.append(f);
        });
    }
    function columnsFor(s) {
        const numeric = new Set(NUMERIC_FIELDS.map(f => s.mapping[f]).filter(i => i !== undefined));
        return s.headers.map((h, i) => numeric.has(i) ? numberColumn(h, `c${i}`) : {title: h, field: `c${i}`, widthGrow: i === s.mapping.nama_bu ? 3 : 1});
    }
    function drawSheet() {
        drawTabs(); drawMapping();
        const s = sheets[active];
        if (!s) return;
        if (!grid) grid = createSpreadsheet($(".a-grid-host", rv), columnsFor(s), s.data);
        else { grid.setColumns(columnsFor(s)); grid.replaceData(s.data); }
    }

    function importRows(s) {
        const m = s.mapping, get = (row, f) => m[f] === undefined ? null : row[`c${m[f]}`];
        const rows = []; let skipped = 0;
        for (const row of s.data) {
            const kode = String(get(row, j.key) ?? "").trim();
            if (!kode) { skipped++; continue; }
            if (kode.toUpperCase() === "CONTOH") continue;   // baris contoh template
            if (jenis === "karyawan") rows.push(Object.fromEntries(Object.keys(m).map(f => [f, get(row, f)])));
            else rows.push({kode_bu: kode, nama_bu: get(row, "nama_bu") ?? "", peserta: get(row, "peserta"), nominal: get(row, "nominal")});
        }
        return {rows, skipped};
    }
    async function save() {
        persist();
        const replace = month ? true : $("[data-replace]", rv).checked;
        const chosen = sheets.filter(s => s.include);
        if (!chosen.length) return toast("Pilih minimal satu sheet untuk disimpan.", "error");
        const problems = chosen.flatMap(s => [
            !s.bulan && `Sheet ${s.name}: bulan belum dipilih.`,
            ...fields().filter(([f, , req]) => req && s.mapping[f] === undefined).map(([, label]) => `Sheet ${s.name}: kolom ${label} belum dipilih.`),
        ]).filter(Boolean);
        const names = chosen.map(s => s.bulan);
        const dup = names.find((b, i) => names.indexOf(b) !== i);
        if (dup) problems.push(`Bulan ${dup} dipilih di lebih dari satu sheet.`);
        if (problems.length) return toast(problems.join("\n"), "error");
        const counts = await existingCounts(j.prefix);
        const prepared = chosen.map(s => ({s, ...importRows(s)}));
        const lines = prepared.map(({s, rows}) => replaceLine(s.bulan, replace ? counts[s.bulan] : 0, rows.length));
        const ok = await confirmDialog({
            title: `Simpan ${j.label} ke database?`,
            message: `File: ${fileName}\n${replace ? "Seluruh data" : "Data"} ${j.label.toLowerCase()} bulan ${names.join(", ")} ${App.year} akan ${replace ? "diganti dengan isi file" : "diperbarui sesuai isi file"}.\n${lines.map(l => l.text).join("\n")}${replace ? "\nSalinan database dibuat otomatis sebelum diganti." : ""}`,
            confirmText: "Simpan", tone: lines.some(l => l.shrinks) ? "danger" : "primary",
        });
        if (!ok) return;
        const btn = $("#uploadSave"); btn.disabled = true;
        try {
            // Semua sheet dalam satu permintaan: server menyimpan semuanya atau tidak sama sekali.
            const {per_bulan} = await api("/api/admin/import", {method: "POST", body: {tahun: App.year, jenis, replace, sheets: prepared.map(({s, rows}) => ({bulan: s.bulan, source: `${fileName} / ${s.name}`, rows}))}});
            toast(`${j.label} tersimpan.\n${per_bulan.map((r, i) => `${r.bulan}: ${formatNumber(r.written)} baris${prepared[i].skipped ? ` (${prepared[i].skipped} baris tanpa ${j.keyLabel} dilewati)` : ""}`).join("\n")}`);
            closeReview(); loadMonths();
        } catch (e) {
            toast(`Gagal menyimpan: ${uploadError(e)}`, "error");
        } finally { btn.disabled = false; }
    }

    async function uploadDirect(file, forMonth) {
        const send = simpan => { const form = new FormData(); form.append("file", file); return api("/api/admin/ppu-pn/upload", {method: "POST", form, query: {tahun: App.year, bulan: forMonth, simpan}}); };
        toast(`Membaca ${file.name}...`, "info");
        try {
            const preview = await send(false);
            const line = replaceLine(forMonth, (await existingCounts("ppu"))[forMonth], preview.rows);
            const mismatch = preview.bulan_file && preview.bulan_file !== forMonth ? `\nNama file menyebut ${preview.bulan_file}, akan disimpan sebagai ${forMonth}.` : "";
            if (!(await confirmDialog({
                title: `Simpan PPU PN ${forMonth} ${App.year}?`,
                message: `File: ${file.name}\n${line.text}\nTotal tunggakan: ${formatRupiah(preview.total)}.${mismatch}\nSalinan database dibuat otomatis sebelum diganti.`,
                confirmText: "Simpan", tone: line.shrinks || mismatch ? "danger" : "primary",
            }))) return;
            const r = await send(true);
            toast(`PPU PN ${forMonth} tersimpan: ${formatNumber(r.written)} baris, ${formatNumber(r.deleted)} baris lama diganti.`);
            loadMonths();
        } catch (e) { toast(`Upload gagal: ${uploadError(e)}`, "error"); }
    }
}

// Pesan error upload: detail bisa berupa daftar pesan per baris (maks. 50).
function uploadError(e) { return Array.isArray(e.detail) ? e.detail.map(d => typeof d === "string" ? d : d.msg || JSON.stringify(d)).join("\n") : e.message; }
async function existingCounts(prefix) {
    try { return Object.fromEntries((await summaryRows()).map(m => [m.bulan, m[`${prefix}_rows`]])); } catch { return {}; }
}
// Satu baris per bulan: berapa yang diganti, dan peringatan bila isi file jauh lebih sedikit dari data sekarang.
function replaceLine(bulan, oldCount, newCount) {
    if (!oldCount) return {text: `${bulan}: ${formatNumber(newCount)} baris baru.`, shrinks: false};
    const shrinks = newCount < oldCount / 2;
    return {text: `${bulan}: ${formatNumber(oldCount)} baris lama diganti ${formatNumber(newCount)} baris baru.${shrinks ? " Isi file jauh lebih sedikit, pastikan file sudah benar." : ""}`, shrinks};
}

// Unduh template satu bulan (bawaan bulan berjalan; tahun dari filter Tahun).
function templateModal(jenis) {
    const now = new Date();
    const def = App.year === now.getFullYear() ? MONTHS[now.getMonth()] : MONTHS[0];
    const field = selectField({label: "Bulan", options: MONTHS, value: def});
    const body = document.createElement("div");
    body.append(field, Object.assign(document.createElement("p"), {className: "p-hint", textContent: jenis === "ppu_pn" ? "Template berisi sheet Gabungan dan 1 baris contoh." : "Template berisi 1 sheet untuk bulan itu dan 1 baris contoh."}));
    body.style.cssText = "display:flex;flex-direction:column;gap:16px";
    openModal({title: "Unduh template", body, footer: [
        {label: "Batal", kind: "secondary"},
        {label: "Unduh", onClick: async () => {
            const bulan = $("select", field).value;
            try { await apiDownload("/api/admin/template", {query: {jenis, bulan, tahun: App.year}}, `Template ${JENIS[jenis].label} ${bulan} ${App.year}.xlsx`); }
            catch (e) { toast(`Gagal mengunduh template: ${e.message}`, "error"); return false; }
        }},
    ]});
}
