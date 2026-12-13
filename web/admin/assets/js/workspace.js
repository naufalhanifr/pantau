// Workspace: edit data satu jenis satu bulan seperti spreadsheet, lalu simpan selisihnya (upserts + deletes) ke database.
const WS_BU = {
    numbers: ["peserta", "nominal"],
    columns: nominal => [
        {title: "Kode BU", field: "kode_bu", width: 130, frozen: true},
        {title: "Nama BU", field: "nama_bu", widthGrow: 3, minWidth: 220},
        numberColumn("Peserta", "peserta", {width: 130}),
        numberColumn(`Nominal ${nominal}`, "nominal", {minWidth: 170}),
    ],
};
const WS_KARYAWAN = {
    numbers: ["bulan_menunggak", "nominal_tagihan", "jumlah_bayar"],
    columns: () => [
        {title: "Nama Peserta", field: "nama_peserta", minWidth: 200, frozen: true},
        {title: "Noka Peserta", field: "noka_peserta", width: 150},
        {title: "Nama Peserta/Keluarga", field: "nama_keluarga", minWidth: 200},
        {title: "Noka Peserta/Keluarga", field: "noka_keluarga", width: 180},
        {title: "Pisapst", field: "status", width: 110},
        {title: "Kode BU", field: "kode_bu", width: 110},
        {title: "Nama BU", field: "nama_bu", minWidth: 220},
        numberColumn("Bulan Menunggak", "bulan_menunggak", {width: 150}),
        numberColumn("Jumlah Bayar (0 + tanggal kosong = belum bayar)", "jumlah_bayar", {width: 300}),
        {title: "Tanggal Bayar (dd/mm/yyyy)", field: "tanggal_bayar", width: 190},
        numberColumn("Sisa Tagihan Aktif", "nominal_tagihan", {width: 170}),
        // Ikut dikirim saat simpan; tanpa kolom ini server mengganti "Januari 2026" menjadi "Januari".
        {title: "Bulan Tagih", field: "periode", width: 150},
    ],
};

function renderWorkspace(content, jenis) {
    const j = JENIS[jenis];
    const schema = jenis === "karyawan" ? WS_KARYAWAN : WS_BU;
    const columns = schema.columns(j.nominal);
    const fields = columns.map(c => c.field);
    let table = null, month = "", original = new Map(), deleted = new Set(), nextId = 0;

    content.append(pageHead(`Workspace — ${j.label}`, "Edit langsung seperti spreadsheet. Klik dua kali sel untuk mengubah, atau tempel dari Excel. Perubahan belum tersimpan sebelum Simpan ditekan."));
    const monthField = selectField({label: "Bulan", options: [], onChange: v => changeMonth(v)});
    const search = searchField({placeholder: jenis === "karyawan" ? "Cari nama, noka, atau BU" : "Cari badan usaha atau kode BU", onInput: q => filter(q)});
    const add = button("Tambah baris", {kind: "secondary", iconName: "plus", onClick: () => addRow()});
    const del = button("Hapus terpilih", {kind: "secondary", iconName: "trash", onClick: () => deleteRows()});
    const undo = button("Urungkan", {kind: "secondary", onClick: () => resetChanges()});
    const saveBtn = button("Simpan", {onClick: () => save()});
    const status = document.createElement("div"); status.className = "a-status"; status.setAttribute("aria-live", "polite");
    const host = document.createElement("div"); host.className = "a-grid-tall";
    // Kerangka menutupi area grid sampai data bulan pertama selesai dimuat.
    const wait = skeletonTable(12, 6, false);
    wait.style.cssText = "position:absolute;inset:0;z-index:5;overflow:hidden;background:var(--pantau-bg-primary);border:1px solid var(--pantau-border-default);border-radius:var(--pantau-radius-md)";
    const gridBox = document.createElement("div"); gridBox.style.position = "relative"; gridBox.append(host, wait);
    const body = document.createElement("div"); body.className = "a-section"; body.append(status, gridBox);
    content.append(card({title: `Data ${j.label}`, toolbar: toolbar([search, monthField], [add, del, undo, saveBtn]), body}));

    const changedRow = (o, d) => fields.some(f => String(o[f] ?? "") !== String(d[f] ?? ""));
    function changes() {
        if (!table) return {upserts: [], deletes: []};
        const upserts = [], deletes = new Set(deleted);
        for (const d of table.getData()) {
            const o = original.get(d._id);
            if (o && !changedRow(o, d)) continue;
            upserts.push(Object.fromEntries(fields.map(f => [f, d[f]])));
            if (o && o[j.key] !== d[j.key]) deletes.add(o[j.key]);
        }
        return {upserts, deletes: [...deletes]};
    }
    const unsaved = () => { const c = changes(); return c.upserts.length + c.deletes.length > 0; };
    function formatRow(row) {
        const d = row.getData(), o = original.get(d._id), el = row.getElement();
        el.classList.toggle("ws-row-new", !o);
        el.classList.toggle("ws-row-changed", Boolean(o) && changedRow(o, d));
        // Kolom angka: bukan angka atau negatif (server menolak). Kolom kunci: kosong.
        row.getCells().forEach(cell => {
            const f = cell.getField();
            cell.getElement().classList.toggle("ws-cell-invalid", schema.numbers.includes(f) ? typeof d[f] !== "number" || d[f] < 0 : f === j.key && !String(d[f] || "").trim());
        });
    }
    let statusTimer;
    function updateStatus() {
        const {upserts, deletes} = changes(), n = upserts.length + deletes.length;
        status.innerHTML = !month ? html`<span>Belum ada data ${j.label} ${App.year}. Upload dulu lewat menu Upload Excel.</span>`
            : html`${n ? statusBadge(`${n} perubahan belum disimpan`, "warning") : ""}<span>${j.label} ${month} ${App.year} · ${formatNumber(table.getDataCount())} baris${n ? ` · ${upserts.length} diubah/ditambah, ${deletes.length} dihapus` : " · tidak ada perubahan"}</span>`;
        saveBtn.disabled = undo.disabled = !n;
        add.disabled = del.disabled = !month;
    }

    async function load(m) {
        month = m;
        $("select", monthField).value = m;
        status.textContent = m ? `Memuat ${j.label} ${m}...` : "";
        try {
            const {rows} = m ? await api("/api/admin/records", {query: {jenis, bulan: m, tahun: App.year}}) : {rows: []};
            original = new Map(); deleted = new Set();
            const data = rows.map(r => {
                const item = {_id: nextId++};
                // Samakan dengan mutator kolom angka agar baris yang tidak disentuh tidak terhitung berubah.
                fields.forEach(f => { item[f] = schema.numbers.includes(f) ? parseAmount(r[f]) : r[f] ?? ""; });
                original.set(item._id, {...item});
                return item;
            });
            await table.setData(data);
            updateStatus();
        } catch (e) { status.replaceChildren(errorState(e, () => load(m))); }
        wait.remove();
    }
    async function changeMonth(m) {
        $("select", monthField).value = month;
        if (unsaved() && !(await confirmDialog({title: `Buka ${m} tanpa menyimpan?`, message: `Perubahan bulan ${month} belum disimpan dan akan hilang.`, confirmText: "Buang perubahan"}))) return;
        load(m);
    }
    function filter(q) {
        const s = q.toLocaleLowerCase("id-ID");
        if (!s) return table.clearFilter();
        table.setFilter(d => fields.map(f => d[f]).join(" ").toLocaleLowerCase("id-ID").includes(s));
    }
    function addRow() {
        const id = nextId++;
        table.addRow({_id: id, ...Object.fromEntries(fields.map(f => [f, schema.numbers.includes(f) ? 0 : ""]))}, true)
            .then(row => { row.scrollTo(); row.getCell(j.key).edit(); });
    }
    async function deleteRows() {
        const rows = hasSpreadsheetSelection(table) ? [...new Set(table.getRanges().flatMap(r => r.getRows()))] : [];
        if (!rows.length) return toast("Pilih sel pada baris yang ingin dihapus terlebih dahulu.", "info");
        if (!(await confirmDialog({title: `Hapus ${rows.length} baris?`, message: `Baris dihapus dari ${j.label} bulan ${month}. Database baru berubah setelah Simpan.`, confirmText: "Hapus baris"}))) return;
        rows.forEach(row => { const o = original.get(row.getData()._id); if (o) deleted.add(o[j.key]); row.delete(); });
        updateStatus();
    }
    async function resetChanges() {
        if (!(await confirmDialog({title: "Urungkan semua perubahan?", message: "Data dimuat ulang dari database. Perubahan yang belum disimpan akan hilang.", confirmText: "Urungkan"}))) return;
        load(month);
    }
    async function save() {
        const {upserts, deletes} = changes();
        const empty = upserts.filter(r => !String(r[j.key] || "").trim()).length;
        if (empty) return toast(`${empty} baris belum memiliki ${j.keyLabel}.`, "error");
        // Set, bukan indexOf: workspace karyawan berisi ±20 ribu baris per bulan.
        const seen = new Set();
        const dup = table.getData().map(r => String(r[j.key] || "").trim()).find(k => seen.has(k) || !seen.add(k));
        if (dup) return toast(`${j.keyLabel} ${dup} muncul lebih dari sekali.`, "error");
        if (!(await confirmDialog({title: `Simpan ${j.label} ${month} ${App.year}?`, message: `${upserts.length} baris diubah/ditambah dan ${deletes.length} baris dihapus akan disimpan ke database.`, confirmText: "Simpan"}))) return;
        saveBtn.disabled = true;
        try {
            const r = await api("/api/admin/records", {method: "PUT", body: {tahun: App.year, jenis, bulan: month, upserts, deletes}});
            toast(`Perubahan ${j.label} ${month} tersimpan: ${formatNumber(r.written)} baris disimpan, ${formatNumber(r.deleted)} baris dihapus.`);
            await load(month);
        } catch (e) { toast(`Gagal menyimpan: ${uploadError(e)}`, "error"); updateStatus(); }
    }

    // Hanya bulan yang sudah diupload; bulan baru masuk lewat Upload Excel.
    (async () => {
        let uploaded = [];
        try { uploaded = (await summaryRows()).filter(m => m[`${j.prefix}_rows`]).map(m => m.bulan); }
        catch (e) { toast(`Gagal memuat daftar bulan: ${e.message}`, "error"); }
        $("select", monthField).innerHTML = uploaded.map(m => html`<option value="${m}">${m}</option>`).join("");
        table = createSpreadsheet(host, columns, [], {index: "_id", rowFormatter: formatRow, placeholder: `Belum ada baris. Klik Tambah baris atau upload lewat menu Upload Excel.`});
        table.on("cellEdited", cell => cell.getRow().reformat());
        table.on("clipboardPasted", () => table.getRows().forEach(r => r.reformat()));
        table.on("dataChanged", () => { clearTimeout(statusTimer); statusTimer = setTimeout(updateStatus, 150); });
        table.on("tableBuilt", () => load(uploaded.at(-1) || ""));
    })();

    const beforeUnload = e => { if (unsaved()) e.preventDefault(); };
    addEventListener("beforeunload", beforeUnload);
    App.leaveGuard = async () => !unsaved() || confirmDialog({title: "Pindah menu tanpa menyimpan?", message: "Perubahan di workspace belum disimpan dan akan hilang.", confirmText: "Buang perubahan"});
    return () => { removeEventListener("beforeunload", beforeUnload); table?.destroy(); };
}
