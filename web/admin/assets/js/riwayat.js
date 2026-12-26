// Riwayat Perubahan: log tiap upload dan simpan workspace satu jenis di tahun terpilih (terbaru di atas).
const SUMBER = {upload: "Upload", workspace: "Workspace"};
const JENIS_LOG = {tagihan: "Tagihan", pembayaran: "Pembayaran", karyawan: "Karyawan", ppu_pn: "PPU PN", rekap: "Tagihan + Pembayaran"};

function renderRiwayat(content, jenis) {
    const j = JENIS[jenis];
    content.append(pageHead(`Riwayat Perubahan — ${j.label}`, `Log tiap upload${j.workspace ? " dan simpan workspace" : ""} untuk data ${j.label.toLowerCase()} ${App.year}.`));
    const table = dataTable({sort: "id", dir: "desc", noWidth: 52, emptyTitle: "Belum ada perubahan data", emptyDesc: `Upload ${j.label} ${App.year} akan tercatat di sini.`, columns: [
        {key: "created_at", label: "Waktu (WIB)", width: 188, render: r => formatDateTime(r.created_at)},
        {key: "username", label: "Oleh", width: 80, render: r => html`<span class="p-truncate" title="${r.username || ""}">${r.username || "-"}</span>`},
        {key: "action", label: "Sumber", width: 88, render: r => html`<span title="${r.source || ""}">${SUMBER[r.action] || r.action || "-"}</span>`},
        {key: "source", label: "Nama File", min: 72, render: r => html`<span class="p-truncate" title="${r.action === "upload" ? r.source || "" : ""}">${r.action === "upload" ? r.source || "-" : "-"}</span>`},
        {key: "jenis", label: "Jenis", width: 72, render: r => html`<span class="p-truncate" title="${JENIS_LOG[r.jenis] || r.jenis || ""}">${JENIS_LOG[r.jenis] || r.jenis || "-"}</span>`},
        {key: "bulan", label: "Bulan", width: 136, render: r => r.bulan ? `${r.bulan} ${r.tahun || App.year}` : "-"},
        {key: "rows_written", label: "Baris Disimpan", num: true, width: 134, render: r => formatNumber(r.rows_written)},
        {key: "rows_deleted", label: "Baris Dihapus", num: true, width: 126, render: r => formatNumber(r.rows_deleted)},
    ]});
    $(".p-table", table).classList.add("p-table-tight");
    content.append(card({title: "Log Perubahan", body: table}));
    const load = () => api("/api/admin/history", {query: {jenis, tahun: App.year}}).then(r => table.setRows(r.rows), e => table.setError(e, load));
    load();
}
