// Riwayat Perubahan: log tiap upload dan simpan workspace satu jenis di tahun terpilih (terbaru di atas).
const SUMBER = {upload: "Upload", workspace: "Workspace"};
const JENIS_LOG = {tagihan: "Tagihan", pembayaran: "Pembayaran", karyawan: "Karyawan", ppu_pn: "PPU PN", rekap: "Tagihan + Pembayaran"};

function renderRiwayat(content, jenis) {
    const j = JENIS[jenis];
    content.append(pageHead(`Riwayat Perubahan — ${j.label}`, `Log tiap upload${j.workspace ? " dan simpan workspace" : ""} untuk data ${j.label.toLowerCase()} ${App.year}.`));
    const table = dataTable({sort: "id", dir: "desc", emptyTitle: "Belum ada perubahan data", emptyDesc: `Upload ${j.label} ${App.year} akan tercatat di sini.`, columns: [
        {key: "created_at", label: "Waktu (WIB)", width: 160, render: r => formatDateTime(r.created_at)},
        {key: "action", label: "Sumber", width: 108, render: r => html`<span title="${r.source || ""}">${SUMBER[r.action] || r.action || "-"}</span>`},
        {key: "source", label: "Nama File", min: 120, render: r => r.action === "upload" ? r.source || "-" : "-"},
        {key: "jenis", label: "Jenis", width: 112, render: r => JENIS_LOG[r.jenis] || r.jenis || "-"},
        {key: "bulan", label: "Bulan", width: 128, render: r => r.bulan ? `${r.bulan} ${r.tahun || App.year}` : "-"},
        {key: "rows_written", label: "Baris Disimpan", num: true, width: 152, render: r => formatNumber(r.rows_written)},
        {key: "rows_deleted", label: "Baris Dihapus", num: true, width: 144, render: r => formatNumber(r.rows_deleted)},
    ]});
    content.append(card({title: "Log Perubahan", desc: "Terbaru di atas. Waktu dalam WIB.", body: table}));
    api("/api/admin/history", {query: {jenis, tahun: App.year}}).then(r => table.setRows(r.rows), e => table.setError(e));
}
