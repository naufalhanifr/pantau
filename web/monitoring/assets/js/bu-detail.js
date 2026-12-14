// Modal "Detail BU" bersama: Rincian BU, Rincian Tunggakan, dan Riwayat Pemeriksaan dari satu endpoint (GET /api/bu/detail).
// Dipakai Rencana, BU L2/L3 (Lihat), dan tabel 10 teratas Monitoring BU. onChange dipanggil setelah Ubah/Hapus aktivitas dari Riwayat.
const rupiahOrDash = v => v == null ? "-" : formatRupiah(v);
const bulanTagihShort = list => list?.length ? list.map(b => MONTHS_SHORT[MONTHS.indexOf(b)] || b).join(", ") : "-";
const rpCol = (key, label, width = 140) => ({key, label, num: true, width, sortable: false, render: r => rupiahOrDash(r[key])});

// Kolom Rincian Tunggakan per kategori.
const TUNGGAKAN_COLUMNS = {
    l2: [
        {key: "bulan", label: "Bulan", width: 110, sortable: false},
        {key: "jml_bulan_menunggak", label: "Jml Bulan Menunggak", num: true, width: 160, sortable: false, render: r => r.jml_bulan_menunggak == null ? "-" : formatNumber(r.jml_bulan_menunggak)},
        rpCol("total_piutang", "Total Piutang"), rpCol("jumlah_bayar", "Jumlah Bayar"), rpCol("sisa_piutang", "Sisa Piutang"),
        {key: "tanggal_bayar", label: "Tanggal Bayar", width: 130, sortable: false, render: r => formatDateShort(r.tanggal_bayar)},
        {key: "status", label: "Status", width: 120, sortable: false, render: r => r.status ? statusBadge(r.status, r.status === "Lunas" ? "success" : "warning") : "-"},
    ],
    l3: [
        {key: "jml_bulan_menunggak", label: "Jml Bulan Menunggak", num: true, width: 110, sortable: false, render: r => r.jml_bulan_menunggak == null ? "-" : formatNumber(r.jml_bulan_menunggak)},
        rpCol("nilai_piutang", "Nilai Piutang", 148), rpCol("piutang_terbayar", "Piutang Terbayar", 148), rpCol("sisa_piutang", "Sisa Piutang", 148),
        {key: "tanggal_terakhir_bayar", label: "Tgl Terakhir Bayar", width: 110, sortable: false, render: r => formatDateShort(r.tanggal_terakhir_bayar)},
        {key: "status_kepatuhan", label: "Status Kepatuhan", width: 164, sortable: false, render: r => r.status_kepatuhan ? statusBadge(r.status_kepatuhan, r.status_kepatuhan === "Lunas" ? "success" : "brand") : "-"},
        {key: "kondisi_bu", label: "Kondisi BU", width: 150, sortable: false, render: kondisiBadge},
    ],
    ppu_bu: [
        {key: "bulan", label: "Periode", width: 110, sortable: false},
        rpCol("tagihan", "Tagihan", 180), rpCol("pembayaran", "Pembayaran", 180), rpCol("sisa_tagihan", "Sisa Tagihan", 180),
    ],
};

// kategori: l2 | l3 | ppu_bu. Bulan: bulan_tagih (nama lengkap, boleh array atau dipisah koma) lebih dulu, lalu dari/sampai, selain itu semua bulan.
function buDetailModal({kode_bu, kategori, tahun = App.year, bulan_tagih, dari, sampai, onChange}) {
    const canL = Session.can("aktivitas", "lihat"), canU = Session.can("aktivitas", "ubah"), canH = Session.can("aktivitas", "hapus");
    const query = {kode_bu, kategori, tahun, bulan_tagih: Array.isArray(bulan_tagih) ? bulan_tagih.join(",") : bulan_tagih, dari, sampai};
    const info = document.createElement("div");
    const tunggakan = dataTable({columns: TUNGGAKAN_COLUMNS[kategori] || [], rowNo: false, pagination: false, emptyTitle: "Belum ada data tunggakan untuk BU ini"});
    let bu = {};
    const acts = x => {
        const a = {...x, kode_bu: bu.kode_bu, nama_bu: bu.nama_bu, kategori: bu.kategori_bu};
        return [
            canL && {label: "Lihat", onClick: () => { const m = a.jenis === "lapse" ? aktDetailModal("lapse", a) : aktRincianModal(a.jenis, a, refresh); m.dialog.addEventListener("close", () => setTimeout(restoreFocus, 0)); }},
            canU && {label: "Ubah", onClick: () => aktForm(a.jenis, a, refresh)},
            canH && {label: "Hapus", danger: true, onClick: () => aktDelete(a, refresh)},
        ].filter(Boolean);
    };
    const riwayat = dataTable({pageSize: 10, sizes: [10], sort: "tanggal", columns: [
        {key: "tanggal", label: "Tanggal", width: 216, render: x => formatDateLong(x.tanggal)},
        {key: "jenis", label: "Jenis", width: 190, render: x => jenisLabel(x.jenis)},
        {key: "hasil", label: "Hasil", width: 130, sortable: false, render: x => hasilBadge(x)},
        {key: "catatan", label: "Catatan", sortable: false, render: x => html`<span class="p-truncate" title="${x.catatan || ""}">${x.catatan || "-"}</span>`},
        (canL || canU || canH) && {key: "_aksi", label: "Aksi", center: true, width: 64, sortable: false, render: x => rowActions(acts(x)), mount: (td, x) => bindRowActions(td, acts(x))},
    ].filter(Boolean), emptyTitle: "Belum ada aktivitas untuk BU ini"});
    [tunggakan, riwayat].forEach(t => $(".p-table", t).classList.add("p-table-tight"));
    $(".p-table", tunggakan).classList.add("p-table-headwrap"); // judul kolom tunggakan panjang: boleh dua baris agar L3 (tujuh kolom) muat tanpa gulir
    const body = document.createElement("div");
    body.className = "p-form";
    // Rincian BU tanpa kotak: grid langsung di bawah judul; hanya tabel yang berbingkai.
    const rincianBu = Object.assign(document.createElement("div"), {className: "p-section"});
    rincianBu.append(Object.assign(document.createElement("h3"), {className: "p-section-title", textContent: "Rincian BU"}), info);
    const content = [rincianBu, sectionBlock({title: "Rincian Tunggakan", body: tunggakan}), sectionBlock({title: "Riwayat Pemeriksaan", body: riwayat})];
    body.append(...content);
    const modal = openModal({title: "Detail BU", size: "lg", body});
    // Baris tabel digambar ulang, jadi pemicu menu hilang dan fokus jatuh ke body saat modal Lihat/Ubah/Hapus tertutup: kembalikan ke Detail.
    const restoreFocus = () => { const open = [...document.querySelectorAll("dialog[open]")]; if (open.at(-1) === modal.dialog && !modal.dialog.contains(document.activeElement)) $(".p-modal-close", modal.dialog)?.focus(); };
    let failed = null;
    const load = async () => {
        tunggakan.setLoading(); riwayat.setLoading();
        try {
            const x = await api("/api/bu/detail", {query});
            failed?.remove(); failed = null; body.replaceChildren(...content);
            bu = x.bu;
            info.innerHTML = descGrid([["Kode BU", bu.kode_bu], ["Nama BU", bu.nama_bu], ["Kategori BU", kategoriBadges(bu.kategori_bu)], ["Bulan Tagih", bulanTagihShort(bu.bulan_tagih)]]);
            tunggakan.setRows(x.tunggakan); riwayat.setRows(x.aktivitas);
        } catch (e) {
            failed = errorState(e, load);
            body.replaceChildren(failed);
        }
    };
    const refresh = async () => { await load(); onChange?.(); setTimeout(restoreFocus, 160); };
    load();
    return modal;
}
