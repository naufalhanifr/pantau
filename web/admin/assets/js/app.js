// admin-pantau: menu dan route. Tiap jenis data punya Upload Excel, Workspace (kecuali PPU PN), dan Riwayat Perubahan.
// Menu tampil bila akun punya hak Tambah/Ubah/Hapus di menu hak jenis itu; Upload Excel hanya bila punya Tambah (server menolak upload tanpa Tambah).
const sub = (jenis, label) => ({label, children: [
    {route: `${jenis}/upload`, label: "Upload Excel"},
    ...(JENIS[jenis].workspace ? [{route: `${jenis}/workspace`, label: "Workspace"}] : []),
    {route: `${jenis}/riwayat`, label: "Riwayat Perubahan"},
]});
const routes = {};
Object.entries(JENIS).forEach(([jenis, j]) => {
    const visible = () => Session.canEdit(j.menu);
    routes[`${jenis}/upload`] = {title: `Upload Excel ${j.label}`, visible: () => Session.can(j.menu, "tambah"), render: c => renderUpload(c, jenis)};
    if (j.workspace) routes[`${jenis}/workspace`] = {title: `Workspace ${j.label}`, visible, render: c => renderWorkspace(c, jenis)};
    routes[`${jenis}/riwayat`] = {title: `Riwayat Perubahan ${j.label}`, visible, render: c => renderRiwayat(c, jenis)};
});
Object.entries(BU_ADMIN).forEach(([jenis, b]) => {
    const visible = () => Session.canEdit(b.menu);
    routes[`${jenis}/upload`] = {title: `Upload Excel ${b.label}`, visible: () => Session.can(b.menu, "tambah"), render: c => renderBuUpload(c, jenis)};
    routes[`${jenis}/workspace`] = {title: `Workspace ${b.label}`, visible, render: c => renderWorkspace(c, jenis)};
    routes[`${jenis}/riwayat`] = {title: `Riwayat Perubahan ${b.label}`, visible, render: c => renderBuRiwayat(c, jenis)};
});
Object.keys(SURAT_ADMIN).forEach(j => { routes[`surat/${j}`] = {title: `Template ${SURAT_ADMIN[j].title}`, visible: () => Session.canEdit("surat"), render: renderSuratTemplate(j)}; });
routes["surat/lphp"] = {title: "Template LPHP", visible: () => Session.canEdit("surat"), render: renderLphpAdmin};
routes.users = {title: "Kelola User", visible: () => Session.canEdit("user"), render: renderUsers};

App.init({
    web: "admin",
    nav: [
        {label: "Alih Segmen", items: [
            {label: "PPU BU", icon: "building", children: [sub("tagihan", "Tagihan"), sub("pembayaran", "Pembayaran"), sub("karyawan", "Karyawan")]},
            {label: "PPU PN", icon: "users", children: [{route: "ppu_pn/upload", label: "Upload Excel"}, {route: "ppu_pn/riwayat", label: "Riwayat Perubahan"}]},
        ]},
        {label: "Badan Usaha", items: Object.entries(BU_ADMIN).map(([jenis, b]) => ({label: b.level.toUpperCase(), icon: "building-" + b.level, children: [
            {route: `${jenis}/upload`, label: "Upload Excel"}, {route: `${jenis}/workspace`, label: "Workspace"}, {route: `${jenis}/riwayat`, label: "Riwayat Perubahan"}]}))},
        {label: "Dokumen", items: [
            {route: "surat/riktor", label: "Riktor", icon: "mail"},
            {route: "surat/riklap", label: "Riklap", icon: "mail-open"},
            {route: "surat/lphp", label: "LPHP", icon: "file-text"},
        ]},
        {label: "Pengaturan", items: [{route: "users", label: "Kelola User", icon: "user"}]},
    ],
    routes,
    home: () => Object.keys(routes).find(r => App.allowed(r)),
});
