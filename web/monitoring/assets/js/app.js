// pantau: menu (Alih Segmen, Badan Usaha, Aktivitas, Dokumen) dan route. Menu tampil sesuai hak akun; akun luar tidak pernah melihat section Badan Usaha, Aktivitas, dan Dokumen.
const internal = () => Session.internal;
const AKT_ICON = {lapangan: "clipboard", kantor: "building", skk: "building-skk", lapse: "building-lapse"};
App.init({
    web: "pantau",
    nav: [
        {label: "Alih Segmen", items: [
            {route: "monitoring", label: "Monitoring", icon: "chart"},
            {label: "PPU BU", icon: "building", children: [{route: "ppu-bu/badan-usaha", label: "Badan Usaha"}, {route: "ppu-bu/karyawan", label: "Karyawan"}]},
            {label: "PPU PN", icon: "users", children: [{route: "ppu-pn/skpd", label: "SKPD"}, {route: "ppu-pn/satker", label: "Satker"}, {route: "ppu-pn/karyawan", label: "Karyawan"}]},
        ]},
        {label: "Badan Usaha", items: [
            {route: "bu/monitoring", label: "Monitoring", icon: "chart"},
            {route: "bu/l2", label: "L2", icon: "building-l2"},
            {route: "bu/l3", label: "L3", icon: "building-l3"},
        ]},
        {label: "Aktivitas", items: [
            {route: "aktivitas/monitoring", label: "Monitoring", icon: "chart"},
            {route: "aktivitas/rencana", label: "Rencana Pemeriksaan", icon: "calendar"},
            ...Object.entries(AKT).map(([j, a]) => ({route: "aktivitas/" + j, label: a.title, icon: AKT_ICON[j]})),
        ]},
        {label: "Dokumen", items: [
            {route: "surat/riktor", label: "Riktor", icon: "mail"},
            {route: "surat/riklap", label: "Riklap", icon: "mail"},
            {route: "surat/lphp", label: "LPHP", icon: "file-text"},
        ]},
    ],
    routes: {
        "monitoring": {title: "Monitoring", visible: () => Session.can("ppu_bu") || Session.can("ppu_pn"), render: renderMonitoring},
        "ppu-bu/badan-usaha": {title: "Badan Usaha", visible: () => internal() && Session.can("ppu_bu"), render: renderBadanUsaha},
        "ppu-bu/karyawan": {title: "Karyawan PPU BU", visible: () => Session.can("ppu_bu"), render: renderKaryawanBu},
        "ppu-pn/skpd": {title: "SKPD", visible: () => internal() && Session.can("ppu_pn"), render: renderSkpd},
        "ppu-pn/satker": {title: "Satker", visible: () => internal() && Session.can("ppu_pn"), render: renderSatker},
        "ppu-pn/karyawan": {title: "Karyawan PPU PN", visible: () => Session.can("ppu_pn"), render: renderKaryawanPn},
        "bu/monitoring": {title: "Monitoring BU", visible: () => internal() && (Session.can("bu_l2") || Session.can("bu_l3")), render: renderBuMonitoring},
        "bu/l2": {title: "BU L2", visible: () => internal() && Session.can("bu_l2"), render: renderBuList("l2")},
        "bu/l3": {title: "BU L3", visible: () => internal() && Session.can("bu_l3"), render: renderBuList("l3")},
        ...Object.fromEntries(Object.entries(SURAT).map(([j, a]) => ["surat/" + j, {title: a.title, visible: () => internal() && Session.can("surat"), render: renderSurat(j)}])),
        "surat/lphp": {title: "LPHP", visible: () => internal() && Session.can("surat"), render: renderLphp},
        "aktivitas/monitoring": {title: "Monitoring Aktivitas", visible: () => internal() && Session.can("aktivitas"), render: renderAktivitasMonitoring},
        "aktivitas/rencana": {title: "Rencana Pemeriksaan", visible: () => internal() && Session.can("aktivitas"), render: renderRencana},
        ...Object.fromEntries(Object.entries(AKT).map(([j, a]) => ["aktivitas/" + j, {title: a.title, visible: () => internal() && Session.can("aktivitas"), render: renderAktivitas(j)}])),
    },
    home: () => ["monitoring", "ppu-bu/karyawan", "ppu-pn/karyawan", "bu/monitoring", "bu/l2", "bu/l3", "aktivitas/lapangan"].find(r => App.allowed(r)),
});
