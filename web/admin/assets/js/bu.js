// Badan Usaha → BU L2 dan BU L3: Upload Excel (pratinjau BU masuk/keluar dihitung server, lalu simpan) dan Riwayat Perubahan.
const BU_ADMIN = {
    bu_l2: {level: "l2", label: "BU L2", menu: "bu_l2", other: "juga_l3", otherLabel: "L3",
        desc: "Daftar L2 per bulan. Bulan tiap baris dibaca dari kolom Periode Awal Menunggak; file boleh berisi beberapa bulan sekaligus. Mode Tambah menambah BU dari file tanpa menghapus data lama; mode Ganti mengganti seluruh data tiap bulan di file. BU yang keluar dari daftar tetap menyimpan riwayat aktivitasnya."},
    bu_l3: {level: "l3", label: "BU L3", menu: "bu_l3", other: "juga_l2", otherLabel: "L2",
        desc: "Daftar L3 setahun. Mode Tambah menambah BU dari file tanpa menghapus data lama; mode Ganti mengganti seluruh daftar L3 tahun ini. Bulan yang dipilih dicatat di Riwayat Perubahan. BU yang keluar dari daftar tetap menyimpan riwayat aktivitasnya."},
};
const MODE_TAMBAH = "Tambah BU (data lama tetap)", MODE_GANTI = "Ganti seluruh data";
const MODE_NAMA = {[MODE_TAMBAH]: "tambah", [MODE_GANTI]: "ganti"};
const buKodeTable = (rows, withBulan) => {
    const t = dataTable({pageSize: 10, sizes: [10], sort: "kode_bu", dir: "asc", columns: [
        {key: "kode_bu", label: "Kode BU", width: 110},
        {key: "nama_bu", label: "Nama BU", min: 140},
        withBulan && {key: "bulan", label: "Bulan", width: 152, render: r => `${r.bulan} ${r.tahun}`},
    ].filter(Boolean), emptyTitle: "Tidak ada"});
    t.setRows(rows || []);
    return t;
};

function renderBuUpload(content, jenis) {
    const B = BU_ADMIN[jenis], l2 = B.level === "l2";
    const picker = Object.assign(document.createElement("input"), {type: "file", accept: ".xlsx,.xlsm", hidden: true});
    let pending = null, mode = "tambah";
    picker.addEventListener("change", () => { const f = picker.files[0]; picker.value = ""; if (f) preview(f, pending); });
    const pick = bulan => { pending = bulan; picker.click(); };
    content.append(picker, pageHead(`Upload Excel — ${B.label}`, B.desc, [button("Unduh template", {kind: "secondary", onClick: () => l2 ? templateModal(jenis, B.label) : downloadL3Template(B.label)})]));

    // L2: tabel 12 bulan. L3: tabel satu baris (daftar L3 tahun ini). Aksi per baris lewat menu ⋮.
    const aksiCol = acts => ({key: "_aksi", label: "Aksi", center: true, width: 88, sortable: false,
        render: r => rowActions(acts(r)), mount: (td, r) => bindRowActions(td, acts(r))});
    const jumlahCol = {key: "n", label: "Jumlah BU", num: true, width: 160, sortable: false, render: r => r.n ? formatNumber(r.n) : "-"};
    const table = dataTable({pagination: false, pageSize: 12, sizes: [12], columns: l2 ? [
        {key: "bulan", label: "Bulan", sortable: false, render: r => `${r.bulan} ${App.year}`}, jumlahCol, aksiCol(monthActions)
    ] : [
        {key: "bulan", label: "Bulan", sortable: false, render: r => r.bulan ? `${r.bulan} ${App.year}` : "-"}, jumlahCol, aksiCol(l3Actions)
    ]});
    content.append(l2
        ? card({title: "Upload per Bulan", body: table})
        : card({title: `Daftar L3 ${App.year}`, body: table}));
    // Aksi per bulan: Upload/Ganti; Hapus hanya bila bulan berisi data dan akun punya hak Hapus BU L2.
    function monthActions(r) {
        return [{label: `Tambah BU L2 ${r.bulan}`, icon: "upload", onClick: () => pilihMode(r, "tambah")},
            r.n && Session.can("bu_l2", "ubah") && {label: `Ganti BU L2 ${r.bulan}`, icon: "refresh", onClick: () => pilihMode(r, "ganti")},
            r.n && Session.can("bu_l2", "hapus") && {label: `Hapus BU L2 ${r.bulan}`, icon: "trash", danger: true, onClick: () => hapusBulan(r)}];
    }
    // L3: satu daftar per tahun. Upload/Ganti memilih Bulan pencatatan dulu, lalu file.
    function l3Actions(r) {
        return [{label: "Tambah BU L3", icon: "upload", onClick: () => pilihMode(r, "tambah")},
            r.n && Session.can("bu_l3", "ubah") && {label: "Ganti BU L3", icon: "refresh", onClick: () => pilihMode(r, "ganti")},
            r.n && Session.can("bu_l3", "hapus") && {label: `Hapus Daftar L3 ${App.year}`, icon: "trash", danger: true, onClick: () => hapusDaftarL3(r)}];
    }
    // Dialog sebelum memilih file: Mode (Tambah bawaan) dan, untuk L3, Bulan Pencatatan.
    function pilihMode(r, preset) {
        const now = new Date();
        const bulan = !l2 && selectField({label: "Bulan Pencatatan", options: MONTHS, value: Number(App.year) === now.getFullYear() ? MONTHS[now.getMonth()] : MONTHS[11]});
        const modeF = radioField("Mode", Session.can(B.menu, "ubah") ? [MODE_TAMBAH, MODE_GANTI] : [MODE_TAMBAH], preset === "ganti" ? MODE_GANTI : MODE_TAMBAH);
        const hint = Object.assign(document.createElement("p"), {className: "p-hint"});
        const showHint = () => {
            hint.textContent = modeF.value === MODE_TAMBAH
                ? `BU di file ditambahkan; BU yang sudah ada di ${l2 ? `bulan yang sama` : `daftar L3 ${App.year}`} diperbarui dengan isi file. BU lain tidak disentuh.`
                : l2 ? `Seluruh data tiap bulan yang ada di file diganti isi file${r.n ? `; ${r.bulan} ${App.year} berisi ${formatNumber(r.n)} BU sekarang` : ""}. BU yang tidak ada di file keluar.`
                    : `Seluruh daftar L3 ${App.year} diganti isi file${r.n ? ` (${formatNumber(r.n)} BU sekarang)` : ""}. BU yang tidak ada di file keluar.`;
        };
        modeF.addEventListener("change", showHint); showHint();
        const body = document.createElement("div"); body.className = "p-form";
        body.append(...[bulan, modeF, hint].filter(Boolean));
        openModal({title: l2 ? `Upload BU L2 ${r.bulan} ${App.year}` : `Upload BU L3 ${App.year}`, size: "sm", body, footer: [
            {label: "Batal", kind: "secondary"},
            {label: "Pilih File", onClick: () => { mode = MODE_NAMA[modeF.value]; pick(l2 ? r.bulan : $("select", bulan).value); }},
        ]});
    }
    async function hapusDaftarL3(r) {
        const ok = await confirmDialog({title: `Hapus Daftar L3 ${App.year}?`, confirmText: "Hapus",
            message: `${formatNumber(r.n)} BU L3 tahun ${App.year} akan dihapus.\nRiwayat aktivitas BU tetap tersimpan. Database dibackup otomatis sebelum dihapus; data bisa dipulihkan dari backup lewat admin server.`});
        if (!ok) return;
        try {
            const s = await api("/api/bu/l3/tahun", {method: "DELETE", query: {tahun: App.year}});
            toast(`Daftar L3 ${App.year} dihapus: ${formatNumber(s?.deleted ?? r.n)} baris.`);
            loadCounts();
        } catch (e) { toast(`Gagal menghapus: ${uploadError(e)}`, "error"); }
    }
    async function hapusBulan(r) {
        const ok = await confirmDialog({title: `Hapus semua BU L2 ${r.bulan} ${App.year}?`, confirmText: "Hapus",
            message: `${formatNumber(r.n)} BU L2 bulan ${r.bulan} ${App.year} akan dihapus. Bulan lain tidak berubah.\nRiwayat aktivitas BU tetap tersimpan. Database dibackup otomatis sebelum dihapus; data bisa dipulihkan dari backup lewat admin server.`});
        if (!ok) return;
        try {
            const s = await api("/api/bu/l2/bulan", {method: "DELETE", query: {tahun: App.year, bulan: r.bulan}});
            toast(`BU L2 ${r.bulan} ${App.year} dihapus: ${formatNumber(s?.deleted ?? r.n)} baris.`);
            loadCounts();
        } catch (e) { toast(`Gagal menghapus: ${uploadError(e)}`, "error"); }
    }
    // Jumlah BU dari /api/admin/summary (L2: bu_l2_rows per bulan; L3: satu daftar per tahun, bulan = pencatatan upload terakhir).
    async function loadCounts() {
        try {
            const r = await api("/api/admin/summary", {query: {tahun: App.year}});
            table.setRows(l2 ? r.per_bulan.map(m => ({bulan: m.bulan, n: m.bu_l2_rows || 0})) : [{n: r.bu_l3?.rows || 0, bulan: r.bu_l3?.rows > 0 ? r.bu_l3.bulan : null}]);
        } catch (e) { table.setError(e, loadCounts); }
    }
    table.setLoading();
    loadCounts();

    const review = card({title: "Pratinjau Upload", desc: "Dihitung dari isi file dibanding data sekarang. Belum ada yang disimpan."});
    review.hidden = true;
    const rv = document.createElement("div"); rv.className = "a-section"; review.append(rv);
    content.append(review);

    async function preview(file, bulan) {
        review.hidden = false;
        rv.replaceChildren(Object.assign(document.createElement("p"), {className: "p-hint", textContent: `Membaca ${file.name}...`}));
        review.scrollIntoView({behavior: "smooth", block: "start"});
        const useMode = mode, tambah = useMode === "tambah";
        const send = simpan => { const form = new FormData(); form.append("file", file); return api(`/api/admin/bu-${B.level}/upload`, {method: "POST", form, query: {tahun: App.year, simpan, mode: useMode, ...(l2 ? {} : {bulan})}}); };
        let r;
        try { r = await send(false); }
        catch (e) {
            rv.innerHTML = html`<div class="p-alert p-alert-error p-pre" role="alert">${file.name} ditolak, data lama tidak diubah.\n${uploadError(e)}</div>`;
            rv.append(button("Pilih file lain", {kind: "secondary", onClick: () => pick(bulan)}));
            return;
        }
        const bulanFile = (r.months || []).map(m => `${m.bulan} ${m.tahun}`).join(", ");
        rv.innerHTML = html`<dl class="p-dl"><dt>Nama File</dt><dd>${r.filename}</dd><dt>${l2 ? "Bulan di File" : "Bulan Pencatatan"}</dt><dd>${l2 ? bulanFile : `${bulan} ${App.year}`}</dd><dt>Jumlah Baris</dt><dd>${formatNumber(r.rows)}</dd><dt>Total Sisa Piutang</dt><dd>${formatRupiah(r.total_tunggakan)}</dd><dt>Mode</dt><dd>${tambah ? MODE_TAMBAH : MODE_GANTI}</dd><dt>Dibanding Data Sekarang</dt><dd>${tambah ? `${formatNumber(r.baru.length)} BU baru, ${formatNumber(r.diperbarui.length)} BU diperbarui, ${formatNumber(r.tidak_berubah)} tidak berubah` : `${formatNumber(r.masuk.length)} BU masuk, ${formatNumber(r.keluar.length)} BU keluar`}</dd></dl><p class="p-hint">${tambah ? "BU Baru: ada di file, belum ada di data sekarang. BU Diperbarui: sudah ada dan isinya berubah, ditimpa isi file. BU lain tidak disentuh." : "BU Masuk: ada di file, belum ada di data sekarang. BU Keluar: ada di data sekarang, tidak ada di file."}</p>`;
        const warn = [];
        if (l2 && bulan && !(r.months || []).some(m => m.bulan === bulan && m.tahun === Number(App.year))) warn.push(`Anda memilih ${bulan}, tetapi file tidak berisi bulan itu. Yang ${tambah ? "ditambah atau diperbarui" : "diganti"} adalah bulan di file: ${bulanFile}.`);
        if (r.beda_tahun?.length) warn.push(`${formatNumber(r.beda_tahun.length)} baris bertahun selain ${App.year} (mis. ${r.beda_tahun.slice(0, 3).map(x => `${x.kode_bu} ${x.bulan} ${x.tahun}`).join(", ")}). Baris ini disimpan ke tahunnya sendiri.`);
        if (r[B.other]?.length) warn.push(`${formatNumber(r[B.other].length)} BU di file juga ada di daftar ${B.otherLabel} (mis. ${r[B.other].slice(0, 3).map(x => x.nama_bu).join(", ")}). Tetap bisa disimpan; BU tampil dengan dua kategori.`);
        warn.forEach(w => rv.insertAdjacentHTML("beforeend", String(html`<div class="p-alert p-alert-warning" role="status">${w}</div>`)));
        if (r.peringatan?.length) rv.insertAdjacentHTML("beforeend", String(html`<div class="p-alert p-alert-warning" role="status"><div><p>Nilai di file berbeda dengan hitungan server. Upload tetap bisa disimpan; yang disimpan hitungan server.</p><ul class="p-alert-list">${r.peringatan.map(p => html`<li>${p}</li>`)}</ul></div></div>`));
        const lists = document.createElement("div"); lists.className = "p-grid-2";
        lists.append(...(tambah
            ? [card({title: `BU Baru (${r.baru.length})`, body: buKodeTable(r.baru, l2)}), card({title: `BU Diperbarui (${r.diperbarui.length})`, body: buKodeTable(r.diperbarui, l2)})]
            : [card({title: `BU Masuk (${r.masuk.length})`, body: buKodeTable(r.masuk, l2)}), card({title: `BU Keluar (${r.keluar.length})`, body: buKodeTable(r.keluar, l2)})]));
        const foot = document.createElement("div"); foot.className = "a-footer";
        const save = button("Simpan", {onClick: async () => {
            if (!tambah && !await confirmDialog({title: `Ganti data ${B.label}?`, confirmText: "Ganti",
                message: `${formatNumber(r.masuk.length)} BU masuk dan ${formatNumber(r.keluar.length)} BU keluar.\nBU yang tidak ada di file dikeluarkan dari daftar. Database dibackup otomatis sebelum diganti.`})) return;
            save.disabled = true;
            try {
                const s = await send(true);
                toast(tambah ? `${B.label} disimpan: ${formatNumber(s.baru.length)} BU baru, ${formatNumber(s.diperbarui.length)} BU diperbarui, ${formatNumber(s.tidak_berubah)} tidak berubah.`
                    : `${B.label} disimpan: ${formatNumber(s.written)} baris, ${formatNumber(s.deleted)} baris lama diganti.`);
                review.hidden = true; rv.innerHTML = ""; loadCounts();
            } catch (e) { toast(uploadError(e), "error"); save.disabled = false; }
        }});
        const fa = document.createElement("div"); fa.className = "a-footer-actions"; fa.append(button("Batal", {kind: "secondary", onClick: () => { review.hidden = true; rv.innerHTML = ""; }}), save); foot.append(fa);
        rv.append(lists, foot);
    }
}

const BU_AKSI = {upload: "Upload", ganti: "Ganti", tambah: "Tambah", workspace: "Workspace", hapus: "Hapus"};
// L3 = satu daftar setahun tanpa kolom bulan: template langsung diunduh, tahun mengikuti filter Tahun.
async function downloadL3Template(label) {
    try { await apiDownload("/api/admin/template", {query: {jenis: "bu_l3", tahun: App.year}}, `Template ${label} ${App.year}.xlsx`); }
    catch (e) { toast(`Gagal mengunduh template: ${e.message}`, "error"); }
}
function renderBuRiwayat(content, jenis) {
    const B = BU_ADMIN[jenis];
    content.append(pageHead(`Riwayat Perubahan — ${B.label}`, `Log tiap upload dan simpan workspace ${B.label} ${App.year}, dengan BU yang masuk, keluar, atau diperbarui dibanding data sebelumnya.`));
    const acts = r => [{label: "Lihat detail", icon: "eye", onClick: () => buRiwayatDetail(B, r)}];
    const table = dataTable({sort: "created_at", dir: "desc", noWidth: 52, emptyTitle: "Belum ada perubahan data", emptyDesc: `Upload ${B.label} ${App.year} akan tercatat di sini.`, columns: [
        {key: "created_at", label: "Waktu (WIB)", width: 188, render: r => formatDateTime(r.created_at)},
        {key: "username", label: "Oleh", width: 88, render: r => html`<span class="p-truncate" title="${r.username || ""}">${r.username || "-"}</span>`},
        {key: "action", label: "Jenis", width: 100, render: r => BU_AKSI[r.action] || "Upload"},
        {key: "bulan", label: "Bulan", width: 112, render: r => html`<span class="p-truncate" title="${r.bulan || ""}">${r.bulan || "-"}</span>`},
        {key: "source", label: "Nama File", min: 80, render: r => html`<span class="p-truncate" title="${r.source || ""}">${r.source || "-"}</span>`},
        {key: "rows_written", label: "Baris Disimpan", num: true, width: 140, render: r => formatNumber(r.rows_written)},
        {key: "rows_deleted", label: "Baris Dihapus", num: true, width: 138, render: r => formatNumber(r.rows_deleted)},
        {key: "_aksi", label: "Aksi", center: true, width: 64, sortable: false, render: r => rowActions(acts(r)), mount: (td, r) => bindRowActions(td, acts(r))},
    ]});
    $(".p-table", table).classList.add("p-table-tight");
    content.append(card({title: "Log Perubahan", body: table}));
    const load = () => api("/api/admin/history", {query: {jenis, tahun: App.year}}).then(r => table.setRows(r.rows), e => table.setError(e, load));
    load();
}
function buRiwayatDetail(B, r) {
    const d = r.detail || {}, masuk = d.masuk || [], keluar = d.keluar || [], diperbarui = d.diperbarui || [], tanpaKeluar = ["tambah", "workspace"].includes(r.action) && !keluar.length;
    const body = document.createElement("div"); body.className = "p-form";
    body.innerHTML = html`${descGrid([["Waktu (WIB)", formatDateTime(r.created_at)], ["Jenis", BU_AKSI[r.action] || "Upload"], ["Bulan", /^[A-Za-z]+$/.test(r.bulan || "") ? `${r.bulan} ${r.tahun || App.year}` : r.bulan || "-"], ["Nama File", r.source || "-"]])}<p>${formatNumber(masuk.length)} BU masuk, ${tanpaKeluar ? `${formatNumber(diperbarui.length)} BU diperbarui` : `${formatNumber(keluar.length)} BU keluar`} dibanding data sebelumnya. Baris disimpan ${formatNumber(r.rows_written)}, baris dihapus ${formatNumber(r.rows_deleted)}.</p>`;
    const l2 = B.level === "l2";
    body.append(sectionBlock({title: `BU Masuk (${masuk.length})`, body: buKodeTable(masuk, l2)}), tanpaKeluar ? sectionBlock({title: `BU Diperbarui (${diperbarui.length})`, body: buKodeTable(diperbarui, l2)}) : sectionBlock({title: `BU Keluar (${keluar.length})`, body: buKodeTable(keluar, l2)}));
    openModal({title: "Detail Perubahan", size: "md", body});
}
