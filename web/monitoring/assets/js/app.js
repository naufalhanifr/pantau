// pantau: menu (Alih Segmen, Badan Usaha) dan route. Menu tampil sesuai hak akun; akun luar tidak pernah melihat section Badan Usaha.
const internal = () => Session.internal;
App.init({
    web: "pantau",
    nav: [
        {label: "Alih Segmen", items: [
            {route: "monitoring", label: "Monitoring", icon: "chart"},
            {label: "PPU BU", icon: "building", children: [{route: "ppu-bu/badan-usaha", label: "Badan Usaha"}, {route: "ppu-bu/karyawan", label: "Karyawan"}]},
            {label: "PPU PN", icon: "users", children: [{route: "ppu-pn/skpd", label: "SKPD"}, {route: "ppu-pn/satker", label: "Satker"}, {route: "ppu-pn/karyawan", label: "Karyawan"}]},
        ]},
    ],
    routes: {
        "monitoring": {title: "Monitoring", visible: () => Session.can("ppu_bu") || Session.can("ppu_pn"), render: renderMonitoring},
        "ppu-bu/badan-usaha": {title: "Badan Usaha", visible: () => internal() && Session.can("ppu_bu"), render: renderBadanUsaha},
        "ppu-bu/karyawan": {title: "Karyawan PPU BU", visible: () => Session.can("ppu_bu"), render: renderKaryawanBu},
        "ppu-pn/skpd": {title: "SKPD", visible: () => internal() && Session.can("ppu_pn"), render: renderSkpd},
        "ppu-pn/satker": {title: "Satker", visible: () => internal() && Session.can("ppu_pn"), render: renderSatker},
        "ppu-pn/karyawan": {title: "Karyawan PPU PN", visible: () => Session.can("ppu_pn"), render: renderKaryawanPn},
    },
    home: () => ["monitoring", "ppu-bu/karyawan", "ppu-pn/karyawan"].find(r => App.allowed(r)),
});
