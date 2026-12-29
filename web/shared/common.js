// Runtime bersama pantau dan admin-pantau: format, HTML aman, API + sesi akun, router hash, kerangka (sidebar, top bar), dan komponen DS (tabel, modal, menu, combobox).
const MONTHS = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"];
const MONTHS_SHORT = MONTHS.map(m => m.slice(0, 3).replace("Agu", "Agu"));

function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, ch => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;"}[ch]));
}
// html`...${x}...`: nilai disisipkan ter-escape; pakai raw() untuk potongan HTML yang sudah aman; array digabung.
class RawHtml { constructor(s) { this.s = s; } toString() { return this.s; } }
const raw = s => new RawHtml(s);
function html(strings, ...values) {
    const part = v => v instanceof RawHtml ? v.s : Array.isArray(v) ? v.map(part).join("") : v === false || v == null ? "" : escapeHtml(v);
    return raw(strings.reduce((out, s, i) => out + s + (i < values.length ? part(values[i]) : ""), ""));
}
function formatRupiah(value) { return "Rp " + Math.round(Number(value) || 0).toLocaleString("id-ID"); }
function formatNumber(value) { return (Number(value) || 0).toLocaleString("id-ID"); }
function formatDate(value) {
    if (!value) return "-";
    const d = new Date(String(value).length === 10 ? value + "T00:00:00+07:00" : value);
    return isNaN(d) ? String(value) : d.toLocaleDateString("id-ID", {day: "numeric", month: "long", year: "numeric", timeZone: "Asia/Jakarta"});
}
// Grid label–nilai dua kolom (Description item): pasangan [label, nilai, lebar-penuh-boleh-wrap?]; nilai satu baris ellipsis + title.
function descGrid(pairs) { return html`<dl class="p-dl-grid">${pairs.map(([k, v, wide]) => html`<div${wide ? raw(' class="is-wide"') : ""}><dt>${k}</dt>${v instanceof RawHtml ? html`<dd>${v}</dd>` : html`<dd title="${v}">${v}</dd>`}</div>`)}</dl>`; }
// Tanggal ringkas "17 Jan 2026" (bulan disingkat); kosong "-".
function formatDateShort(value) {
    if (!value) return "-";
    const d = new Date(String(value).length === 10 ? value + "T00:00:00" : value);
    return isNaN(d) ? String(value) : d.toLocaleDateString("id-ID", {day: "2-digit", month: "short", year: "numeric", timeZone: "Asia/Jakarta"});
}
// Tanggal panjang "Senin, 14 Desember 2026" (tabel aktivitas); kosong "-". Tanggal murni dibaca sebagai WIB agar tidak bergeser zona browser.
function formatDateLong(value) {
    if (!value) return "-";
    const d = new Date(String(value).length === 10 ? value + "T00:00:00+07:00" : value);
    return isNaN(d) ? String(value) : d.toLocaleDateString("id-ID", {weekday: "long", day: "numeric", month: "long", year: "numeric", timeZone: "Asia/Jakarta"});
}
// Tanggal ringkas dengan hari "Sen, 14 Des 2026" (tabel sempit); kosong "-".
function formatDateDay(value) {
    if (!value) return "-";
    const d = new Date(String(value).length === 10 ? value + "T00:00:00+07:00" : value);
    return isNaN(d) ? String(value) : d.toLocaleDateString("id-ID", {weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Jakarta"}).replace(/^(\S+?)\.?,?\s/, "$1, ");
}
function formatDateTime(value) {
    if (!value) return "-";
    // Waktu server tanpa zona ("2026-12-12 13:05:00") sudah WIB.
    const text = String(value), naive = /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2})?$/.test(text);
    const d = new Date(naive ? text.replace(" ", "T") + "+07:00" : text);
    return isNaN(d) ? text : d.toLocaleString("id-ID", {day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Jakarta"}).replace(/\./g, ".") + " WIB";
}
// Alamat dua web: hanya produksi beda subdomain; host lain (staging, dev) satu host dengan admin di /admin.
const APP_URL = ["pantau.evora-studio.com", "admin-pantau.evora-studio.com"].includes(location.hostname)
    ? {pantau: "https://pantau.evora-studio.com/", admin: "https://admin-pantau.evora-studio.com/"}
    : {pantau: "/", admin: "/admin"};
function icon(name, cls = "") { return raw(`<svg class="p-icon ${cls}" aria-hidden="true" focusable="false"><use href="/shared/icons.svg#i-${name}"></use></svg>`); }
function initials(name) { return String(name || "?").split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0]).join("").toUpperCase(); }
function debounce(fn, ms = 300) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }
function $(sel, root = document) { return root.querySelector(sel); }
function $$(sel, root = document) { return [...root.querySelectorAll(sel)]; }
function periodLabel(from, to, year) {
    if (!from) return String(year);
    return from === to ? `${from} ${year}` : `${from}–${to} ${year}`;
}
function periodShort(from, to, year) {
    const s = m => (m || "").slice(0, 3);
    return from === to ? `${from} ${year}` : `${s(from)}–${s(to)} ${year}`;
}

// Keterangan kartu PPU BU: Tagihan dan Sisa = posisi bulan akhir rentang, Pembayaran = jumlah seluruh rentang. Satu bulan: cukup "{Bulan} {Tahun}".
function ppuBuNotes(from, to, year) {
    if (!to || from === to) { const n = to ? `${to} ${year}` : String(year); return {posisi: n, diterima: n}; }
    return {posisi: `Posisi ${to} ${year}`, diterima: `Diterima ${periodShort(from, to, year)}`};
}

// ---------- Pesan error ----------
const PANTAU_ERROR_MESSAGES = {
    0: "Tidak dapat terhubung ke server. Periksa koneksi internet, lalu coba lagi.",
    400: "Permintaan tidak valid. Muat ulang halaman, lalu coba lagi.",
    401: "Sesi berakhir atau belum masuk. Silakan masuk kembali.",
    403: "Anda tidak punya akses ke halaman ini.",
    404: "Data yang dicari tidak ditemukan. Muat ulang halaman untuk melihat data terbaru.",
    405: "Halaman ini sudah berubah. Muat ulang halaman; bila tetap muncul, hubungi admin PANTAU.",
    408: "Server terlalu lama merespons. Coba lagi dalam beberapa saat.",
    413: "File atau data yang dikirim ditolak server karena terlalu besar. Hubungi admin PANTAU.",
    422: "Data yang dikirim tidak lengkap atau formatnya salah. Muat ulang halaman, lalu coba lagi.",
    429: "Terlalu banyak percobaan. Tunggu sebentar, lalu coba lagi.",
    500: "Terjadi kesalahan di server. Coba lagi; bila tetap muncul, hubungi admin PANTAU.",
    502: "Server sedang diperbarui atau mengalami gangguan. Coba lagi dalam beberapa menit.",
    503: "Server sedang sibuk. Coba lagi dalam beberapa saat.",
    504: "Server terlalu lama merespons. Coba lagi dalam beberapa saat; untuk file besar, tunggu sebentar lalu cek Riwayat Perubahan.",
};
const PANTAU_UNREADABLE = "Respons server tidak bisa dibaca. Muat ulang halaman, lalu coba lagi.";
function pantauErrorMessage(status, bodyText) {
    let detail = null;
    try { detail = JSON.parse(bodyText)?.detail; } catch {}
    // 422 per field ({loc, msg}): awali pesan dengan nama field dan buang pesan kembar (satu galat di banyak baris = satu baris teks).
    if (Array.isArray(detail)) detail = [...new Set(detail.map(item => { const f = item?.loc?.findLast?.(p => typeof p === "string" && !["body", "query", "path"].includes(p))?.replace(/_/g, " ").replace(/\bbu\b/g, "BU"); return f && item.msg ? `${f[0].toUpperCase()}${f.slice(1)}: ${item.msg}` : item?.msg ?? item; }))].slice(0, 5).join("\n");
    if (typeof detail === "string" && detail) return detail;
    return PANTAU_ERROR_MESSAGES[status] || PANTAU_ERROR_MESSAGES[status >= 500 ? 500 : 400];
}

// 422 bergaya FastAPI (detail: [{loc, msg}]): pasang pesan di kolom yang namanya sama dengan elemen terakhir loc. fields: {nama_field: kolom}. true bila ada yang terpasang.
function applyFieldErrors(e, fields) {
    let hit = false;
    for (const d of Array.isArray(e?.detail) ? e.detail : []) { const f = fields[d?.loc?.[d.loc.length - 1]]; if (f?.error && d.msg) { f.error(d.msg); hit = true; } }
    return hit;
}

// ---------- Sesi akun ----------
// Token disimpan di sessionStorage per tab: muat ulang tetap masuk, tutup tab = keluar. Token berumur 30 menit, diperpanjang lewat refresh selama pengguna aktif; keluar otomatis hanya bila diam 25 menit.
const IDLE_MS = 25 * 60 * 1000, WARN_MS = 23 * 60 * 1000, REFRESH_MS = 10 * 60 * 1000;
const ADMIN_MENUS = ["ppu_bu", "ppu_pn", "bu_l2", "bu_l3", "surat", "user"];
const Session = {
    web: "pantau", user: null, lastActivity: Date.now(), timer: null, warning: null, listening: false,
    get key() { return `pantau.${this.web}.token`; },
    get token() { try { return sessionStorage.getItem(this.key); } catch { return null; } },
    set token(v) { try { if (v) { sessionStorage.setItem(this.key, v); sessionStorage.setItem(this.key + ".at", String(Date.now())); } else { sessionStorage.removeItem(this.key); sessionStorage.removeItem(this.key + ".at"); } } catch {} },
    // Umur token; tanpa catatan waktu (token lama) dianggap tua agar langsung diperpanjang.
    get tokenAge() { try { return Date.now() - (Number(sessionStorage.getItem(this.key + ".at")) || 0); } catch { return Infinity; } },
    can(menu, aksi = "lihat") { return !!this.user?.hak?.[menu]?.[aksi]; },
    canEdit(menu) { return ["tambah", "ubah", "hapus"].some(a => this.can(menu, a)); },
    // Akun internal yang punya Tambah/Ubah/Hapus di menu yang punya halaman admin (Aktivitas tidak termasuk). Samakan dengan can_admin di backend/auth.py.
    get canAdmin() { return this.internal && ADMIN_MENUS.some(m => this.canEdit(m)); },
    get internal() { return ["superadmin", "pegawai"].includes(this.user?.jenis); },
    // Tanda pengguna aktif; pointermove dibatasi 30 detik. Aktivitas membatalkan peringatan diam.
    touch(e) {
        const now = Date.now();
        if (e?.type === "pointermove" && now - this.lastActivity < 30000) return;
        this.lastActivity = now; this.warning?.remove(); this.warning = null;
    },
    startRefresh() {
        clearInterval(this.timer);
        this.touch();
        if (!this.listening) {
            this.listening = true;
            ["pointerdown", "pointermove", "keydown", "input", "wheel", "scroll", "touchstart", "focus"].forEach(ev => addEventListener(ev, e => this.touch(e), {passive: true, capture: true}));
            document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") this.check(); });
            addEventListener("focus", () => this.check());
        }
        this.timer = setInterval(() => this.check(), 30000);
    },
    // Dipanggil tiap 30 detik dan saat tab kembali tampil/fokus: keluar bila diam >= 25 menit, selain itu perpanjang token yang berumur >= 10 menit.
    check() {
        if (!this.token) return;
        const idle = Date.now() - this.lastActivity;
        if (idle >= IDLE_MS) { this.token = null; this.warning?.remove(); this.warning = null; App.showLogin("Sesi berakhir karena tidak ada aktivitas. Silakan masuk kembali."); return; }
        if (idle >= WARN_MS && !this.warning) {
            this.warning = Object.assign(document.createElement("div"), {className: "p-alert p-alert-warning", textContent: "Sesi akan berakhir karena tidak ada aktivitas."});
            toastHost().append(this.warning);
        }
        if (this.tokenAge >= REFRESH_MS) this.refresh().catch(() => {});
    },
    // Satu refresh sekaligus: pemanggil lain dan request baru menunggu promise yang sama (refresh mencabut token lama).
    refreshing: null,
    refresh() {
        return this.refreshing ??= api("/api/auth/refresh", {method: "POST"})
            .then(r => { if (r?.token) this.token = r.token; })
            .finally(() => { this.refreshing = null; });
    },
};

async function apiRaw(path, opts = {}) {
    const {method = "GET", body, query, form, retried, signal} = opts;
    const authPath = /^\/api\/auth\/(login|refresh)\b/.test(path); // tidak pernah menunggu/mengulang: tanpa loop
    if (!authPath && Session.refreshing) await Session.refreshing.catch(() => {});
    const url = new URL(path, location.origin);
    Object.entries(query || {}).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, v); });
    const headers = {}, sent = Session.token;
    if (sent) headers.Authorization = `Bearer ${sent}`;
    if (body !== undefined) headers["Content-Type"] = "application/json";
    // Batas upload server (413): template surat .docx 10 MB, berkas lain 50 MB. Dicek dulu agar tidak menunggu upload yang pasti ditolak.
    const maxMb = /\/surat\/template/.test(path) ? 10 : 50, tooBig = `Berkas terlalu besar (maks. ${maxMb} MB).`;
    if (form && [...form.values()].some(v => v instanceof Blob && v.size > maxMb * 2 ** 20)) throw Object.assign(new Error(tooBig), {status: 413});
    let response;
    try {
        response = await fetch(url, {method, headers, signal, body: form || (body !== undefined ? JSON.stringify(body) : undefined)});
    } catch (e) {
        if (e?.name === "AbortError") throw e; // dibatalkan pemanggil: bukan galat jaringan
        throw Object.assign(new TypeError(PANTAU_ERROR_MESSAGES[0]), {status: 0});
    }
    if (response.status === 401 && sent && !authPath && !retried) {
        // Token dipakai lalu dicabut oleh refresh yang berjalan bersamaan: ulang SEKALI dengan token baru.
        if (Session.refreshing) await Session.refreshing.catch(() => {});
        if (Session.token && Session.token !== sent) return apiRaw(path, {...opts, retried: true});
    }
    if (!response.ok) {
        const text = await response.text();
        const msg = response.status === 413 && !/setelah dibuka/.test(text) ? tooBig : pantauErrorMessage(response.status, text);
        const err = Object.assign(new Error(msg), {status: response.status});
        try { err.detail = JSON.parse(text)?.detail; } catch {}
        if (response.status === 401 && Session.token && !path.startsWith("/api/auth/login") && Session.token === sent) { Session.token = null; App.showLogin("Sesi berakhir. Silakan masuk kembali."); }
        if (response.status === 403 && /Ganti kata sandi/.test(err.message)) App.showPassword();
        throw err;
    }
    if (!authPath) Session.touch(); // pengguna menunggu data = aktif
    return response;
}
// Permintaan yang sedang jalan: dipakai App.route untuk tahu halaman baru masih menunggu data.
const apiPending = new Set();
async function api(path, opts) {
    const token = {};
    apiPending.add(token);
    try {
        const response = await apiRaw(path, opts);
        try { return await response.json(); } catch { throw new Error(PANTAU_UNREADABLE); }
    } finally { apiPending.delete(token); App.settle?.(); }
}
// Satu permintaan terakhir saja: memanggil lagi membatalkan yang sebelumnya (AbortError, abaikan di catch), jadi respons basi tak menimpa yang baru.
function latestRequest() {
    let ctl;
    return (path, opts) => { ctl?.abort(); ctl = new AbortController(); return api(path, {...opts, signal: ctl.signal}); };
}
const isAbort = e => e?.name === "AbortError";
// Shift+klik kotak centang: semua kotak (yang tidak nonaktif) di antara klik terakhir dan yang ini ikut berstatus sama, sesuai urutan tampil.
function shiftSelect(root, selector) {
    let last = null;
    root.addEventListener("click", e => {
        const box = e.target.closest?.(selector);
        if (!box || box.disabled) return;
        if (e.shiftKey && last && last !== box && root.contains(last)) {
            const all = [...root.querySelectorAll(selector)], from = all.indexOf(last), to = all.indexOf(box);
            if (from >= 0 && to >= 0) all.slice(Math.min(from, to), Math.max(from, to) + 1).forEach(x => {
                if (x !== box && !x.disabled && x.checked !== box.checked) { x.checked = box.checked; x.dispatchEvent(new Event("change", {bubbles: true})); }
            });
        }
        last = box;
    });
}
// Pilihan baris bercentang yang bertahan saat cari/filter/urut/halaman berganti (aturan semua tabel bercentang).
// Pilihan disimpan per kunci (keyOf) beserta datanya, bukan per baris DOM; baris yang digambar ulang memakai sel.has(row) untuk atribut checked.
// Kotak centang baris = input[data-<attr>] (nilai = kunci); kotak header = [data-all] dan hanya mengubah baris yang sedang tampil (halaman/hasil saring ini), indeterminate bila sebagian.
// rows() = baris yang datanya bisa dicari (seluruh data klien, atau halaman terakhir mode server). onChange(sel) untuk penghitung dan tombol.
// Pilihan hanya dilepas oleh sel.clear() (aksi sukses, "Hapus pilihan", atau ganti konteks seperti Bulan/Tahun/jenis).
function rowSelection({root, rows, keyOf, attr = "id", onChange}) {
    const map = new Map(), key = r => String(keyOf(r));
    const boxes = () => $$(`input[data-${attr}]`, root).filter(b => !b.disabled);
    const sync = () => {
        const bs = boxes(), n = bs.filter(b => b.checked).length, all = $("[data-all]", root);
        if (all) { all.checked = bs.length > 0 && n === bs.length; all.indeterminate = n > 0 && n < bs.length; all.disabled = !bs.length; }
        onChange?.(sel);
    };
    const set = (box, on) => {
        const k = box.dataset[attr], row = on ? rows().find(r => key(r) === k) : null;
        if (row) map.set(k, row); else if (!on) map.delete(k);
    };
    const sel = {
        has: r => map.has(key(r)),
        get size() { return map.size; },
        get rows() { return [...map.values()]; },
        get keys() { return [...map.keys()]; },
        sync,
        drop(k) { map.delete(String(k)); sync(); },
        clear() { map.clear(); boxes().forEach(b => { b.checked = false; }); sync(); },
        // Muat ulang data: salinan baris terpilih diperbarui; yang tak lagi bisa dipilih dilepas; yang tak ada di daftar dilepas hanya bila dropMissing (daftar penuh, bukan hasil cari di server).
        refresh(list, {dropMissing = false, selectable = () => true} = {}) {
            const idx = new Map(list.map(r => [key(r), r]));
            for (const k of [...map.keys()]) { const r = idx.get(k); if (r) { if (selectable(r)) map.set(k, r); else map.delete(k); } else if (dropMissing) map.delete(k); }
            sync();
        },
    };
    root.addEventListener("change", e => {
        const t = e.target;
        if (t.matches?.("[data-all]")) boxes().forEach(b => { b.checked = t.checked; set(b, t.checked); });
        else if (t.matches?.(`input[data-${attr}]`)) set(t, t.checked);
        else return;
        sync();
    });
    shiftSelect(root, `input[data-${attr}]`);
    new MutationObserver(sync).observe($("tbody", root) || root, {childList: true, subtree: !$("tbody", root)});
    return sel;
}
// Unduh file dari respons (template, surat): nama dari Content-Disposition.
async function apiDownload(path, opts, fallbackName = "unduhan") {
    const response = await apiRaw(path, opts);
    const cd = response.headers.get("Content-Disposition") || "";
    const name = decodeURIComponent((cd.match(/filename\*=UTF-8''([^;]+)/i) || cd.match(/filename="?([^";]+)"?/i) || [])[1] || fallbackName);
    saveBlob(await response.blob(), name);
}
function saveBlob(blob, name) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = name;
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

// ---------- Komponen: toast, modal, konfirmasi, menu ----------
// Tempat toast: popover manual agar masuk top layer dan tampil di atas dialog modal; dipanggil ulang tiap toast supaya naik di atas dialog yang baru dibuka.
function toastHost() {
    let host = $(".p-toast-host");
    if (!host) { host = document.createElement("div"); host.className = "p-toast-host"; host.setAttribute("role", "status"); host.setAttribute("popover", "manual"); document.body.append(host); }
    try { host.hidePopover(); host.showPopover(); } catch {}
    return host;
}
function toast(message, tone = "success") {
    const host = toastHost();
    const el = document.createElement("div");
    el.className = `p-alert p-alert-${tone}`; el.textContent = message;
    host.append(el);
    setTimeout(() => { el.classList.add("is-leaving"); setTimeout(() => el.remove(), MOTION_REDUCED.matches ? 0 : 160); }, tone === "error" ? 8000 : 4000);
}

// openModal({title, size: sm|md|lg, body: html|Node, footer: [{label, kind, onClick, close}], onClose}) → {dialog, body, close}
const MOTION_REDUCED = matchMedia("(prefers-reduced-motion: reduce)");
function openModal({title, size = "sm", body = "", footer = [{label: "Tutup", kind: "secondary", close: true}], onClose} = {}) {
    const dialog = document.createElement("dialog");
    dialog.className = `p-modal${size !== "sm" ? " p-modal-" + size : ""}`;
    dialog.setAttribute("aria-labelledby", "pModalTitle" + Date.now());
    dialog.innerHTML = html`<div class="p-modal-header"><h2 class="p-modal-title" id="${dialog.getAttribute("aria-labelledby")}">${title}</h2><button type="button" class="p-modal-close" aria-label="Tutup">${icon("close", "p-icon-24")}</button></div><div class="p-modal-body"></div>${footer.length ? raw('<div class="p-modal-footer"></div>') : ""}`;
    const bodyEl = $(".p-modal-body", dialog);
    if (body instanceof Node) bodyEl.append(body); else bodyEl.innerHTML = String(body);
    // Tutup dengan transisi (fade + skala); klik ganda atau Esc saat menutup tidak menumpuk.
    const close = () => {
        if (!dialog.open || dialog.classList.contains("is-closing")) return;
        dialog.classList.add("is-closing");
        setTimeout(() => dialog.open && dialog.close(), MOTION_REDUCED.matches ? 0 : 120);
    };
    dialog.addEventListener("cancel", e => { e.preventDefault(); close(); });
    footer.forEach(b => {
        const btn = document.createElement("button");
        btn.type = "button"; btn.className = `p-btn p-btn-${b.kind || "primary"}`; btn.textContent = b.label;
        if (b.id) btn.id = b.id;
        btn.addEventListener("click", async () => {
            if (b.onClick) {
                // Semua tombol footer nonaktif selama request; setelah sukses tetap nonaktif sampai modal tertutup (klik ganda di jendela fade tidak mengirim dua kali).
                const was = $$("button:not(:disabled)", $(".p-modal-footer", dialog));
                was.forEach(x => { x.disabled = true; });
                let stay = true;
                try { stay = (await b.onClick({dialog, body: bodyEl, close, button: btn})) === false || b.close === false; }
                finally { if (stay) was.forEach(x => { x.disabled = false; }); }
                if (stay) return;
            }
            if (b.close !== false) close();
        });
        $(".p-modal-footer", dialog).append(btn);
    });
    $(".p-modal-close", dialog).addEventListener("click", close);
    dialog.addEventListener("close", () => { onClose?.(); dialog.remove(); });
    dialog.addEventListener("click", e => { if (e.target === dialog) close(); });
    document.body.append(dialog); dialog.showModal();
    return {dialog, body: bodyEl, close};
}
function confirmDialog({title, message, confirmText = "Lanjutkan"}) {
    return new Promise(resolve => {
        let ok = false;
        openModal({title, body: html`<p class="p-pre">${message}</p>`, onClose: () => resolve(ok), footer: [
            {label: "Batal", kind: "secondary"},
            {label: confirmText, kind: "primary", onClick: () => { ok = true; }},
        ]});
    });
}

// Menu dropdown di bawah/atas pemicu. items: [{label, onClick, danger, selected}] atau node kustom.
let openMenuEl = null;
// Menu tertutup memudar 100ms lalu dilepas; dibuka lagi sebelum itu (elemen sama) cukup membuang kelas is-closing.
// Semua modal terbuka ditutup saat rute berganti (hash atau Back), supaya fokus tidak terjebak di modal halaman lama.
function closeModals() { $$("dialog.p-modal[open]").forEach(d => d.close()); }
function closeMenu() {
    const m = openMenuEl; openMenuEl = null;
    if (!m) return;
    m._onClose?.(); m._trigger?.setAttribute("aria-expanded", "false");
    m.classList.add("is-closing");
    setTimeout(() => { if (m.classList.contains("is-closing")) m.remove(); }, MOTION_REDUCED.matches ? 0 : 110);
}
function placeMenu(menu, trigger, matchWidth) {
    const r = trigger.getBoundingClientRect();
    menu.classList.remove("is-closing");
    // matchWidth true: persis selebar pemicu (opsi panjang ellipsis); "min": selebar pemicu tapi tidak lebih sempit dari opsi terlebar (Select).
    if (matchWidth) { menu.style.minWidth = matchWidth === "min" ? r.width + "px" : "0"; menu.style.width = matchWidth === "min" ? "max-content" : r.width + "px"; }
    const host = trigger.closest("dialog[open]") || document.body; // di luar modal dialog semuanya inert
    if (menu.parentNode !== host) host.append(menu); // append ulang memindah node dan melepas fokus di dalamnya
    const h = menu.offsetHeight, w = menu.offsetWidth;
    const below = innerHeight - r.bottom - 8 >= h || r.top < h;
    menu.style.top = Math.max(8, below ? r.bottom + 4 : r.top - h - 4) + "px";
    menu.style.left = Math.max(8, Math.min(r.right - w, innerWidth - w - 8, matchWidth ? r.left : r.right - w)) + "px";
    if (matchWidth) menu.style.left = Math.max(8, Math.min(r.left, innerWidth - w - 8)) + "px";
    // Gerak buka/tutup dari sisi pemicu: asal skala di tepi dekat pemicu, geser 4px menjauhi pemicu.
    menu.style.transformOrigin = `${Math.round(r.left + r.width / 2 - parseFloat(menu.style.left))}px ${below ? "0" : "100%"}`;
    menu.style.setProperty("--dy", below ? "-4px" : "4px");
}
function openMenu(trigger, items) {
    if (openMenuEl?._trigger === trigger) return closeMenu();
    closeMenu();
    const menu = document.createElement("div");
    menu.className = "p-menu"; menu.setAttribute("role", "menu"); menu._trigger = trigger;
    items.forEach(it => {
        const b = document.createElement("button");
        b.type = "button"; b.className = "p-menu-item" + (it.danger ? " is-danger" : ""); b.setAttribute("role", "menuitem"); b.textContent = it.label;
        if (it.disabled) { b.disabled = true; b.setAttribute("aria-disabled", "true"); }
        b.addEventListener("click", () => { closeMenu(); it.onClick?.(); });
        menu.append(b);
    });
    placeMenu(menu, trigger, false);
    trigger.setAttribute("aria-expanded", "true");
    openMenuEl = menu; menu.querySelector("button:not(:disabled)")?.focus();
}
// composedPath dihitung saat klik terjadi: menu yang menggambar ulang isinya sendiri (kalender: tombol bulan berikutnya) tidak dianggap klik di luar.
document.addEventListener("click", e => { if (!openMenuEl) return; const path = e.composedPath(); if (!path.includes(openMenuEl) && !path.includes(openMenuEl._trigger)) closeMenu(); });
document.addEventListener("keydown", e => {
    if (!openMenuEl) return;
    const items = $$(".p-menu-item:not(:disabled)", openMenuEl), i = items.indexOf(document.activeElement);
    if (e.key === "Escape") { const t = openMenuEl._trigger; closeMenu(); t.focus(); }
    else if (e.key === "ArrowDown") { e.preventDefault(); items[(i + 1) % items.length]?.focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); items[(i - 1 + items.length) % items.length]?.focus(); }
});
addEventListener("resize", closeMenu);
document.addEventListener("scroll", e => { if (openMenuEl && !openMenuEl.contains(e.target)) closeMenu(); }, true);
// Bayangan halus saat konten tergulir: top bar (halaman) dan header tabel pilih di modal (.p-modal-body); hilang lagi di posisi atas.
document.addEventListener("scroll", e => {
    const t = e.target;
    if (t === document) $(".p-topbar")?.classList.toggle("is-scrolled", scrollY > 0);
    else if (t.classList?.contains("p-modal-body")) t.classList.toggle("is-scrolled", t.scrollTop > 0);
}, {capture: true, passive: true});

// Combobox: Select yang bisa dicari. options: [{value, label}]. Mengembalikan elemen .p-field.
// search(q) → Promise<options>: opsi diambil dari server saat mengetik (mis. daftar BU).
// f.error(pesan) menampilkan galat di bawah field; field mengosongkannya sendiri begitu nilainya berubah (input/change).
function withError(f) {
    let h = $(".p-hint", f);
    if (!h) { h = document.createElement("p"); h.className = "p-hint"; h.setAttribute("role", "alert"); h.hidden = true; f.append(h); }
    f.error = msg => { f.classList.toggle("p-field-error", !!msg); h.hidden = !msg; h.textContent = msg || ""; };
    ["input", "change"].forEach(t => f.addEventListener(t, () => { if (!h.hidden) f.error(""); }));
    return f;
}

function combobox({label, options = [], value = "", placeholder = "Semua", allLabel = "Semua", onChange, id, search}) {
    const field = document.createElement("div");
    field.className = "p-field p-combo";
    const cid = id || "cb" + Math.random().toString(36).slice(2, 8);
    field.innerHTML = html`<label class="p-label" for="${cid}">${label}</label><button type="button" class="p-control" id="${cid}" aria-haspopup="listbox" aria-expanded="false"><span class="p-combo-value"></span>${icon("chevron-down")}</button>`;
    const btn = $("button", field), out = $(".p-combo-value", field);
    let current = value, opts = options, fetched = false, gen = 0;
    const render = () => {
        const o = opts.find(x => String(x.value) === String(current));
        out.textContent = o ? o.label : (current ? current : placeholder);
        out.classList.toggle("is-placeholder", !o && !current && allLabel === null);
    };
    field.setOptions = list => { opts = list; fetched = false; gen++; render(); };
    field.setValue = v => { current = v ?? ""; render(); };
    field.setDisabled = d => { if (d) closeMenu(); btn.disabled = d; btn.classList.toggle("is-disabled", d); };
    Object.defineProperty(field, "value", {get: () => current});
    btn.addEventListener("click", () => {
        if (openMenuEl?._trigger === btn) return closeMenu();
        closeMenu();
        const menu = document.createElement("div");
        menu.className = "p-menu"; menu._trigger = btn; menu.setAttribute("role", "listbox");
        menu.innerHTML = html`<div class="p-menu-search"><div class="p-control">${icon("search")}<input type="search" placeholder="Cari" aria-label="Cari ${label}"></div></div><div class="p-menu-list"></div>`;
        const list = $(".p-menu-list", menu), input = $("input", menu);
        const draw = () => {
            const q = input.value.trim().toLowerCase();
            const all = [{value: "", label: allLabel}, ...opts].filter(o => o.value === "" ? allLabel !== null && !q : o.label.toLowerCase().includes(q));
            const shown = all.slice(0, 200);
            list.innerHTML = shown.length ? shown.map(o => html`<button type="button" class="p-menu-item" role="option" aria-selected="${String(String(o.value) === String(current))}" data-v="${o.value}" title="${o.label}"><span>${o.label}</span>${String(o.value) === String(current) ? icon("check", "p-menu-check") : ""}</button>`).join("") : '<p class="p-menu-empty">Tidak ada yang cocok</p>';
            if (all.length > shown.length) list.insertAdjacentHTML("beforeend", `<p class="p-menu-empty">Ketik untuk mencari ${label} lain</p>`);
        };
        list.addEventListener("click", e => {
            const b = e.target.closest("[data-v]"); if (!b) return;
            current = b.dataset.v; render(); closeMenu(); btn.focus(); field.dispatchEvent(new Event("change", {bubbles: true})); onChange?.(current);
        });
        input.addEventListener("input", draw);
        // search: daftar lengkap dimuat sekali per pembukaan pertama, lalu disaring di klien (tanpa permintaan per ketukan).
        if (search && !fetched) {
            list.innerHTML = '<p class="p-menu-empty">Memuat...</p>';
            const g = gen;
            search("").then(l => { if (g !== gen) return; const cur = opts.find(x => String(x.value) === String(current)); opts = cur && !l.some(x => String(x.value) === String(cur.value)) ? [cur, ...l] : l; fetched = true; if (list.isConnected) { draw(); placeMenu(menu, btn, true); } render(); }, e => { if (list.isConnected) list.innerHTML = html`<p class="p-menu-empty">${e.message}</p>`; });
        }
        input.addEventListener("keydown", e => { if (e.key === "ArrowDown") { e.preventDefault(); $(".p-menu-item", list)?.focus(); } });
        if (!search || fetched) draw();
        placeMenu(menu, btn, true); btn.setAttribute("aria-expanded", "true"); openMenuEl = menu; input.focus();
    });
    render();
    return withError(field);
}

// Select DS (pola APG select-only combobox). <select> asli tetap sumber nilai (value, option, disabled, event change)
// tapi disembunyikan; yang terlihat tombol role=combobox + listbox Dropdown menu. Fokus tetap di tombol (aria-activedescendant).
const SELECT_VALUE = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
function enhanceSelect(sel) {
    if (sel._ds) return sel;
    sel._ds = true;
    const btn = document.createElement("button");
    btn.type = "button"; btn.className = "p-select-trigger";
    btn.setAttribute("role", "combobox"); btn.setAttribute("aria-haspopup", "listbox"); btn.setAttribute("aria-expanded", "false");
    if (sel.id) { btn.id = sel.id; sel.id += "-native"; } else btn.id = "sel" + Math.random().toString(36).slice(2, 8);
    if (sel.hasAttribute("aria-label")) btn.setAttribute("aria-label", sel.getAttribute("aria-label"));
    btn.innerHTML = html`<span class="p-combo-value"></span>${icon("chevron-down")}`;
    sel.hidden = true; sel.tabIndex = -1;
    sel.after(btn);
    const out = btn.firstElementChild, opts = () => [...sel.options];
    const sync = () => {
        const o = sel.options[sel.selectedIndex];
        out.textContent = o ? o.text : "";
        out.classList.toggle("is-placeholder", "placeholder" in sel.dataset && sel.value === "");
        btn.disabled = sel.disabled;
    };
    const commit = v => { if (v === sel.value) return; SELECT_VALUE.set.call(sel, v); sync(); sel.dispatchEvent(new Event("change", {bubbles: true})); };
    Object.defineProperty(sel, "value", {get() { return SELECT_VALUE.get.call(this); }, set(v) { SELECT_VALUE.set.call(this, v); sync(); }});
    new MutationObserver(sync).observe(sel, {childList: true, subtree: true, attributes: true, attributeFilter: ["disabled"]});
    sel.addEventListener("change", sync);
    let list = null, active = -1, typed = "", typedAt = 0;
    const isOpen = () => !!list && openMenuEl === list;
    const setActive = i => {
        const items = $$(".p-menu-item", list);
        if (!items.length) return;
        active = Math.max(0, Math.min(items.length - 1, i));
        items.forEach((el, j) => el.classList.toggle("is-active", j === active));
        btn.setAttribute("aria-activedescendant", items[active].id);
        items[active].scrollIntoView({block: "nearest"});
    };
    const choose = i => { const o = opts()[i]; if (o && !o.disabled) commit(o.value); closeMenu(); btn.focus(); };
    const open = () => {
        closeMenu();
        list = document.createElement("div");
        list.className = "p-menu"; list.id = btn.id + "-list"; list._trigger = btn;
        list.setAttribute("role", "listbox");
        list.setAttribute("aria-label", sel.closest(".p-field")?.querySelector(".p-label")?.textContent || btn.getAttribute("aria-label") || "");
        list.innerHTML = opts().map((o, i) => html`<div class="p-menu-item" role="option" id="${list.id}-${i}" data-i="${i}" title="${o.text}" aria-selected="${String(o.selected)}"${o.disabled ? raw(' aria-disabled="true"') : ""}><span>${o.text}</span>${o.selected ? icon("check", "p-menu-check") : ""}</div>`).join("");
        list.addEventListener("mousedown", e => e.preventDefault()); // fokus tetap di tombol
        list.addEventListener("click", e => { const it = e.target.closest("[data-i]"); if (it) choose(+it.dataset.i); });
        list._onClose = () => btn.removeAttribute("aria-activedescendant");
        btn.setAttribute("aria-controls", list.id);
        placeMenu(list, btn.closest(".p-control") || btn, "min");
        btn.setAttribute("aria-expanded", "true"); openMenuEl = list;
        setActive(Math.max(0, sel.selectedIndex));
    };
    btn.addEventListener("click", () => isOpen() ? closeMenu() : open());
    btn.addEventListener("keydown", e => {
        const k = e.key, n = opts().length;
        if (!isOpen()) {
            if (["ArrowDown", "ArrowUp", "Enter", " "].includes(k)) { e.preventDefault(); open(); return; }
        } else if (k === "ArrowDown" || k === "ArrowUp") { e.preventDefault(); setActive(active + (k === "ArrowDown" ? 1 : -1)); }
        else if (k === "Home" || k === "End") { e.preventDefault(); setActive(k === "Home" ? 0 : n - 1); }
        else if (k === "PageDown" || k === "PageUp") { e.preventDefault(); setActive(active + (k === "PageDown" ? 10 : -10)); }
        else if (k === "Enter" || k === " ") { e.preventDefault(); choose(active); return; }
        else if (k === "Escape") { e.preventDefault(); e.stopPropagation(); closeMenu(); return; }
        else if (k === "Tab") { closeMenu(); return; }
        if (k.length === 1 && k !== " " && !e.ctrlKey && !e.metaKey && !e.altKey && n) { // ketik untuk lompat
            typed = (Date.now() - typedAt > 700 ? "" : typed) + k.toLowerCase(); typedAt = Date.now();
            const os = opts(), start = isOpen() ? active : sel.selectedIndex;
            for (let d = typed.length > 1 ? 0 : 1; d <= n; d++) {
                const i = (start + d + n) % n;
                if (os[i].text.toLowerCase().startsWith(typed)) { if (isOpen()) setActive(i); else commit(os[i].value); break; }
            }
        }
        if (isOpen()) e.stopPropagation(); // handler menu global tidak boleh memindah fokus
    });
    sync();
    return sel;
}

// Date picker DS: <input type="date"> asli tetap sumber nilai (ISO, event input/change) tapi disembunyikan; tombol menampilkan
// "10 Des 2026" dan membuka Calendar (dialog). Keyboard: panah ±1 hari/minggu, PageUp/PageDown ±bulan, Home/End awal/akhir minggu, Enter, Esc.
const INPUT_VALUE = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value");
const isoOf = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const dateOf = iso => { const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || ""); return m ? new Date(+m[1], m[2] - 1, +m[3]) : null; };
const todayIsoWib = () => new Intl.DateTimeFormat("en-CA", {timeZone: "Asia/Jakarta"}).format(new Date());
function enhanceDate(input) {
    const btn = document.createElement("button");
    btn.type = "button"; btn.className = "p-select-trigger"; btn.id = input.id; input.id += "-native";
    btn.setAttribute("aria-haspopup", "dialog"); btn.setAttribute("aria-expanded", "false");
    btn.innerHTML = html`<span class="p-combo-value"></span>${icon("calendar")}`;
    input.hidden = true; input.tabIndex = -1;
    input.after(btn);
    const out = btn.firstElementChild;
    const sync = () => {
        const d = dateOf(input.value);
        out.textContent = d ? `${d.getDate()} ${MONTHS_SHORT[d.getMonth()]} ${d.getFullYear()}` : "Pilih tanggal";
        out.classList.toggle("is-placeholder", !d); btn.disabled = input.disabled;
    };
    Object.defineProperty(input, "value", {get() { return INPUT_VALUE.get.call(this); }, set(v) { INPUT_VALUE.set.call(this, v); sync(); }});
    let pop = null, focusDay;
    const pick = iso => {
        if (iso !== input.value) { INPUT_VALUE.set.call(input, iso); sync(); input.dispatchEvent(new Event("input", {bubbles: true})); input.dispatchEvent(new Event("change", {bubbles: true})); }
        closeMenu(); btn.focus();
    };
    let view = "day"; // "day" | "month" (pilih bulan dalam satu tahun)
    const draw = keepFocus => {
        const y = focusDay.getFullYear(), m = focusDay.getMonth(), sel = input.value, today = todayIsoWib(), fIso = isoOf(focusDay);
        const isMonth = view === "month";
        const head = html`<div class="p-cal-head"><button type="button" class="p-icon-btn" data-nav="-1" aria-label="${isMonth ? "Tahun sebelumnya" : "Bulan sebelumnya"}">${icon("chevron-left")}</button><button type="button" class="p-cal-title" data-view aria-expanded="${String(isMonth)}" aria-label="${isMonth ? "Pilih tahun " + y + ", kembali ke tanggal" : "Pilih bulan, " + MONTHS[m] + " " + y}">${isMonth ? y : MONTHS[m] + " " + y}${icon("chevron-down")}</button><button type="button" class="p-icon-btn" data-nav="1" aria-label="${isMonth ? "Tahun berikutnya" : "Bulan berikutnya"}">${icon("chevron-right")}</button></div>`;
        const foot = html`<div class="p-cal-foot"><button type="button" class="p-btn p-btn-tertiary p-btn-sm" data-today>Hari ini</button></div>`;
        if (isMonth) {
            const [sy, sm] = sel.split("-").map(Number), [ty, tm] = today.split("-").map(Number);
            pop.innerHTML = html`${head}${html`<div class="p-cal-months" role="group" aria-label="Bulan tahun ${y}">${MONTHS_SHORT.map((name, k) => html`<button type="button" class="p-cal-day p-cal-month${y === ty && k === tm - 1 ? " is-today" : ""}" data-month="${k}" tabindex="${k === m ? "0" : "-1"}" aria-pressed="${String(y === sy && k === sm - 1)}" aria-label="${MONTHS[k]} ${y}">${name}</button>`)}</div>`}${foot}`;
        } else {
            const first = new Date(y, m, 1), start = new Date(y, m, 1 - (first.getDay() + 6) % 7); // minggu mulai Senin
            const weeks = [];
            for (let w = 0; w < 6; w++) weeks.push(html`<tr>${[0, 1, 2, 3, 4, 5, 6].map(d => {
                const dt = new Date(start.getFullYear(), start.getMonth(), start.getDate() + w * 7 + d), iso = isoOf(dt);
                return html`<td><button type="button" class="p-cal-day${dt.getMonth() !== m ? " is-outside" : ""}${iso === today ? " is-today" : ""}" data-iso="${iso}" tabindex="${iso === fIso ? "0" : "-1"}" aria-pressed="${String(iso === sel)}" aria-label="${dt.getDate()} ${MONTHS[dt.getMonth()]} ${dt.getFullYear()}"${iso === today ? raw(' aria-current="date"') : ""}>${dt.getDate()}</button></td>`;
            })}</tr>`);
            pop.innerHTML = html`${head}${html`<table class="p-cal-grid"><thead><tr>${["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"].map(h => html`<th scope="col">${h}</th>`)}</tr></thead><tbody>${weeks}</tbody></table>`}${foot}`;
        }
        if (keepFocus) $(keepFocus, pop)?.focus();
    };
    // Pindah ke bulan lain; hari fokus dijepit ke akhir bulan (31 Jan -> 28/29 Feb).
    const goMonth = (y, m) => { focusDay = new Date(y, m, Math.min(focusDay.getDate(), new Date(y, m + 1, 0).getDate())); };
    const move = d => { focusDay = d; draw(`[data-iso="${isoOf(d)}"]`); };
    const open = () => {
        closeMenu();
        focusDay = dateOf(input.value) || dateOf(todayIsoWib()); view = "day";
        pop = document.createElement("div");
        pop.className = "p-menu p-cal"; pop._trigger = btn;
        pop.setAttribute("role", "dialog"); pop.setAttribute("aria-label", "Pilih tanggal");
        pop.addEventListener("click", e => {
            const t = e.target.closest("button"); if (!t) return;
            if (t.dataset.iso) pick(t.dataset.iso);
            else if ("today" in t.dataset) pick(todayIsoWib());
            else if ("view" in t.dataset) { view = view === "day" ? "month" : "day"; draw("[data-view]"); }
            else if (t.dataset.month) { goMonth(focusDay.getFullYear(), +t.dataset.month); view = "day"; draw(`[data-iso="${isoOf(focusDay)}"]`); }
            else if (t.dataset.nav) { if (view === "month") goMonth(focusDay.getFullYear() + +t.dataset.nav, focusDay.getMonth()); else focusDay = new Date(focusDay.getFullYear(), focusDay.getMonth() + +t.dataset.nav, Math.min(focusDay.getDate(), 28)); draw(`[data-nav="${t.dataset.nav}"]`); }
        });
        pop.addEventListener("keydown", e => {
            const k = e.key;
            if (k === "Escape") {
                e.preventDefault(); e.stopPropagation();
                if (view === "month") { view = "day"; draw("[data-view]"); } else { closeMenu(); btn.focus(); }
                return;
            }
            e.stopPropagation(); // handler menu global tidak ikut
            if (e.target.dataset.month) {
                // Tampilan bulan: panah geser bulan (atas/bawah 3 bulan), PageUp/PageDown tahun, Enter/Spasi memilih (klik asli tombol).
                const d = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: -3, ArrowDown: 3}[k], yr = {PageUp: -1, PageDown: 1}[k];
                if (d === undefined && yr === undefined) return;
                e.preventDefault();
                const t = new Date(focusDay.getFullYear(), focusDay.getMonth() + (d || 0) + 12 * (yr || 0), 1);
                goMonth(t.getFullYear(), t.getMonth()); draw(`[data-month="${focusDay.getMonth()}"]`);
                return;
            }
            if (!e.target.dataset.iso) return;
            const f = focusDay, Y = f.getFullYear(), M = f.getMonth(), D = f.getDate(), wd = (f.getDay() + 6) % 7;
            const step = {ArrowLeft: [0, 0, -1], ArrowRight: [0, 0, 1], ArrowUp: [0, 0, -7], ArrowDown: [0, 0, 7], PageUp: [e.shiftKey ? -1 : 0, e.shiftKey ? 0 : -1, 0], PageDown: [e.shiftKey ? 1 : 0, e.shiftKey ? 0 : 1, 0], Home: [0, 0, -wd], End: [0, 0, 6 - wd]}[k];
            if (!step) return;
            e.preventDefault();
            const nd = k.startsWith("Page") ? new Date(Y + step[0], M + step[1], 1) : new Date(Y, M, D + step[2]);
            if (k.startsWith("Page")) nd.setDate(Math.min(D, new Date(nd.getFullYear(), nd.getMonth() + 1, 0).getDate()));
            move(nd);
        });
        // Safari tidak memfokuskan tombol yang diklik: fokus pindah ke <dialog> induk (relatedTarget), itu bukan Tab keluar dan jangan menutup kalender di tengah klik.
        pop.addEventListener("focusout", e => { const rt = e.relatedTarget; if (pop && rt && !pop.contains(rt) && rt !== btn && rt.tagName !== "DIALOG") closeMenu(); });
        draw();
        placeMenu(pop, btn.closest(".p-control") || btn, false); // rata kanan dengan kolom, digeser bila tak muat
        btn.setAttribute("aria-expanded", "true"); openMenuEl = pop;
        $(`[data-iso="${isoOf(focusDay)}"]`, pop).focus();
    };
    btn.addEventListener("click", () => openMenuEl === pop && pop ? closeMenu() : open());
    btn.addEventListener("keydown", e => { if (e.key === "ArrowDown") { e.preventDefault(); open(); } });
    sync();
    return input;
}

function selectField({label, options, value = "", id, onChange, placeholder}) {
    const sid = id || "sel" + Math.random().toString(36).slice(2, 8);
    const field = document.createElement("div");
    field.className = "p-field";
    field.innerHTML = html`<label class="p-label" for="${sid}">${label}</label><div class="p-control p-select"><select id="${sid}">${placeholder !== undefined ? html`<option value="">${placeholder}</option>` : ""}${options.map(o => { const v = typeof o === "object" ? o.value : o, l = typeof o === "object" ? o.label : o; return html`<option value="${v}">${l}</option>`; })}</select></div>`;
    const sel = $("select", field); sel.value = value;
    // "Semua …" pilihan filter, bukan placeholder: teks hitam seperti pilihan lain.
    if (placeholder !== undefined && !placeholder.startsWith("Semua")) sel.dataset.placeholder = "";
    if (onChange) sel.addEventListener("change", () => onChange(sel.value));
    enhanceSelect(sel);
    return withError(field);
}
function searchField({label = "Cari", placeholder, value = "", onInput, id}) {
    const sid = id || "q" + Math.random().toString(36).slice(2, 8);
    const field = document.createElement("div");
    field.className = "p-field p-field-search";
    field.innerHTML = html`<label class="p-label" for="${sid}">${label}</label><div class="p-control">${icon("search")}<input id="${sid}" type="search" placeholder="${placeholder}" autocomplete="off"></div>`;
    const input = $("input", field); input.value = value;
    if (onInput) input.addEventListener("input", debounce(() => onInput(input.value.trim())));
    return field;
}

// Isian teks/tanggal/angka dengan galat di bawahnya: f.input, f.error(pesan).
function textField(label, value = "", {id, disabled, placeholder, autocomplete = "off", type = "text"} = {}) {
    const fid = id || "f" + Math.random().toString(36).slice(2, 8);
    const f = document.createElement("div");
    f.className = "p-field";
    f.innerHTML = html`<label class="p-label" for="${fid}">${label}</label><div class="p-control"><input id="${fid}" type="${type}" autocomplete="${autocomplete}" spellcheck="false" placeholder="${placeholder || ""}"${disabled ? raw(" disabled") : ""}></div><p class="p-hint" role="alert" hidden></p>`;
    $("input", f).value = value ?? "";
    f.input = $("input", f);
    if (type === "date") enhanceDate(f.input);
    return withError(f);
}
function textareaField(label, value = "", {placeholder = ""} = {}) {
    const fid = "f" + Math.random().toString(36).slice(2, 8);
    const f = document.createElement("div");
    f.className = "p-field";
    f.innerHTML = html`<label class="p-label" for="${fid}">${label}</label><div class="p-control p-control-textarea"><textarea id="${fid}" rows="3" maxlength="5000" placeholder="${placeholder}"></textarea></div><p class="p-hint" role="alert" hidden></p>`;
    f.input = $("textarea", f); f.input.value = value ?? "";
    return withError(f);
}
// Pilihan radio dalam fieldset; nilai "" = belum dipilih.
function radioField(label, options, value = "") {
    const name = "r" + Math.random().toString(36).slice(2, 8);
    const f = document.createElement("fieldset");
    f.className = "p-field p-radio-group";
    f.innerHTML = html`<legend class="p-label">${label}</legend><div class="p-radio-row">${options.map(o => html`<label class="p-check"><input type="radio" name="${name}" value="${o}"${o === value ? raw(" checked") : ""}><span>${o}</span></label>`)}</div><p class="p-hint" role="alert" hidden></p>`;
    Object.defineProperty(f, "value", {get: () => $("input:checked", f)?.value || ""});
    return withError(f);
}

function emptyState({title = "Tidak ada data yang cocok", desc = "", error = false, retry} = {}) {
    const el = document.createElement("div");
    el.className = "p-empty" + (error ? " is-error" : "");
    el.innerHTML = html`<span class="p-empty-icon">${icon(error ? "alert" : "search", "p-icon-24")}</span><p class="p-empty-title">${title}</p>${desc ? html`<p class="p-empty-desc">${desc}</p>` : ""}${retry ? raw('<button type="button" class="p-btn p-btn-secondary">Muat ulang</button>') : ""}`;
    if (retry) $("button", el).addEventListener("click", retry);
    return el;
}
function errorState(err, retry) {
    return emptyState({title: "Data gagal dimuat", desc: err?.message || "Periksa koneksi lalu muat ulang. Bila tetap gagal, hubungi admin data.", error: true, retry});
}

// ---------- Tabel data: kolom No, sort per kolom, pagination 10/20/50/100, state memuat/kosong/gagal ----------
// columns: [{key, label, num, center, width (kolom tanpa width = fleksibel, min = lebar cadangan), sortable=true, render(row,i) → html}]
// Mode klien: setRows(rows). Mode server: fetch({page,size,sort,dir}) → {total, rows}.
let measureCtx;
function textWidth(t, font) { measureCtx ||= document.createElement("canvas").getContext("2d"); measureCtx.font = font; return measureCtx.measureText(String(t)).width; }
function dataTable({columns, pageSize = 10, sizes = [10, 20, 50, 100], fetch: fetcher, sort = null, dir = "desc", emptyTitle, emptyDesc, rowNo = true, noWidth = 64, pagination = true, lazy = false, skeletonRows}) {
    const root = document.createElement("div");
    const state = {rows: [], total: 0, page: 1, size: pageSize, sort, dir, loading: true, error: null};
    // shown: sudah pernah tampil isi (bukan skeleton); ctl: permintaan terakhir; retry: pemuat ulang halaman untuk tabel mode klien (setError)
    let shown = false, ctl = null, retry = null, anchor = null;
    const cols = rowNo ? [{key: "_no", label: "No", width: noWidth, sortable: false}, ...columns] : columns;
    // Fixed layout squeezes auto columns to 0 on narrow screens; reserve 160px each so the wrap scrolls instead.
    // Di HP (<1024px) kolom fleksibel minimal 160px dan cukup lebar untuk judul + ikon sort (ukuran teks diukur, tombol sort tidak keluar sel).
    const phone = innerWidth < 1024, flexMin = phone ? Math.max(160, ...cols.filter(c => !c.width).map(c => c.min || 0), ...cols.filter(c => !c.width).map(c => Math.ceil(textWidth(c.label, "600 14px Inter")) + (c.sortable === false ? 0 : 20) + 32)) : 0;
    const minW = cols.reduce((n, c) => n + (c.width || (phone ? flexMin : c.min || 160)), 0);
    root.innerHTML = html`<div class="p-table-wrap"><table class="p-table" style="min-width:${minW}px"><colgroup>${cols.map(c => html`<col${c.width ? raw(` style="width:${c.width}px"`) : ""}>`)}</colgroup><thead><tr>${cols.map(c => html`<th scope="col" class="${c.num ? "is-num" : c.center ? "is-center" : ""}">${c.sortable === false ? c.label : html`<button type="button" class="p-sort" data-key="${c.key}">${c.label}${icon("sort", "p-icon-16")}</button>`}</th>`)}</tr></thead><tbody></tbody></table></div>${pagination ? raw('<div class="p-pagination"></div>') : ""}`;
    const tbody = $("tbody", root), pag = $(".p-pagination", root), wrap = $(".p-table-wrap", root);
    // Ganti halaman: tinggi daftar baris dikunci setinggi tertinggi yang pernah tampil, jadi halaman terakhir yang lebih pendek tidak memendekkan dokumen
    // (browser tidak menggeser scroll ke atas) dan pagination tetap di tempat yang sama. Dilepas saat data dimuat ulang dari luar atau ukuran halaman berubah.
    const lockHeight = () => { wrap.style.minHeight = wrap.offsetHeight + "px"; };
    const unlockHeight = () => { wrap.style.minHeight = ""; };
    const scroller = () => { for (let e = root.parentElement; e && e !== document.body; e = e.parentElement) if (/(auto|scroll)/.test(getComputedStyle(e).overflowY) && e.scrollHeight > e.clientHeight) return e; return document.scrollingElement; };
    const cmp = (a, b) => {
        const x = a[state.sort], y = b[state.sort];
        const r = typeof x === "number" || typeof y === "number" ? (Number(x) || 0) - (Number(y) || 0) : String(x ?? "").localeCompare(String(y ?? ""), "id", {numeric: true});
        return state.dir === "asc" ? r : -r;
    };
    const cell = (c, row, i) => {
        const v = c.key === "_no" ? (state.page - 1) * state.size + i + 1 : c.render ? c.render(row, i) : row[c.key];
        const title = c.key !== "_no" && v != null && !(v instanceof RawHtml) && v !== "-" ? html` title="${v}"` : "";
        return html`<td class="${[c.num && "is-num", c.center && "is-center"].filter(Boolean).join(" ")}"${title}>${v ?? "-"}</td>`;
    };
    function drawSort() {
        $$(".p-sort", root).forEach(b => {
            const on = b.dataset.key === state.sort;
            b.toggleAttribute("data-sort", on);
            b.closest("th").setAttribute("aria-sort", on ? (state.dir === "asc" ? "ascending" : "descending") : "none");
            b.querySelector("use").setAttribute("href", "/shared/icons.svg#i-" + (on ? (state.dir === "asc" ? "chevron-up" : "chevron-down") : "sort"));
        });
    }
    function draw() {
        drawSort();
        const span = cols.length;
        if (!state.loading) { shown = true; root.classList.remove("is-loading"); }
        root.setAttribute("aria-busy", String(state.loading));
        if (state.loading) {
            // Baris skeleton = jumlah per halaman, lebar batang mengikuti jenis kolom, supaya tinggi dan susunan mendekati data asli.
            const bar = (c, i) => c.key === "_no" ? "width:24px" : c.center ? "width:20px" : c.num ? "width:70px" : `width:${[78, 62, 70, 54][i % 4]}%`;
            tbody.innerHTML = Array.from({length: skeletonRows ?? state.size}, () => `<tr>${cols.map((c, i) => `<td class="${[c.num && "is-num", c.center && "is-center"].filter(Boolean).join(" ")}"><span class="p-skeleton" style="${bar(c, i)}"></span></td>`).join("")}</tr>`).join(""); tbody.parentElement.classList.remove("p-table-state");
        }
        else if (state.error || !state.total) {
            tbody.innerHTML = `<tr class="p-table-state"><td colspan="${span}"></td></tr>`;
            tbody.querySelector("td").append(state.error ? errorState(state.error, (retry || fetcher) && (() => { beginLoad(); (retry || load)(); })) : emptyState({title: (typeof emptyTitle === "function" ? emptyTitle() : emptyTitle) || "Tidak ada data yang cocok", desc: typeof emptyDesc === "function" ? emptyDesc() : emptyDesc}));
        } else {
            const rows = fetcher ? state.rows : [...state.rows].sort(state.sort ? cmp : () => 0).slice((state.page - 1) * state.size, state.page * state.size);
            tbody.innerHTML = rows.map((row, i) => `<tr>${cols.map(c => cell(c, row, i)).join("")}</tr>`).join("");
            rows.forEach((row, i) => columns.forEach((c, ci) => c.mount?.(tbody.rows[i].cells[ci + (rowNo ? 1 : 0)], row)));
        }
        drawPager();
        // Ubah jumlah per halaman: jaga posisi pagination di layar sebisanya (scroll disesuaikan, dibatasi tinggi dokumen).
        if (anchor && !state.loading) { const d = pag.getBoundingClientRect().top - anchor.top; if (d) anchor.el.scrollTop += d; anchor = null; }
    }
    function drawPager() {
        if (!pag) return;
        const pages = Math.max(1, Math.ceil(state.total / state.size));
        const from = state.total ? (state.page - 1) * state.size + 1 : 0, to = Math.min(state.total, state.page * state.size);
        const nums = [];
        for (let p = 1; p <= pages; p++) if (p === 1 || p === pages || Math.abs(p - state.page) <= 1) nums.push(p); else if (nums.at(-1) !== "…") nums.push("…");
        const sizeFocused = !!document.activeElement?.closest?.(".p-pagination-size") && pag.contains(document.activeElement);
        // Fokus keyboard di tombol halaman dipertahankan walau tombolnya digambar ulang: halaman angka -> halaman aktif; sebelumnya/berikutnya -> tombol yang sama.
        const fa = !sizeFocused && pag.contains(document.activeElement) ? document.activeElement : null;
        const focusKey = !fa ? "" : fa.classList.contains("p-page-nav") ? (fa.getAttribute("aria-label").includes("sebelumnya") ? "prev" : "next") : fa.classList.contains("p-page") ? "cur" : "";
        pag.innerHTML = html`<div class="p-pagination-info">${sizes.length > 1 ? html`<div class="p-control p-select p-pagination-size"><select aria-label="Jumlah per halaman">${sizes.map(s => html`<option${s === state.size ? raw(" selected") : ""}>${s}</option>`)}</select></div>` : ""}<span>Menampilkan ${from}–${to} dari ${formatNumber(state.total)} data</span></div><div class="p-pages"><button type="button" class="p-page-nav" data-p="${state.page - 1}" aria-label="Halaman sebelumnya"${state.page <= 1 ? raw(" disabled") : ""}>${icon("chevron-left")}</button>${nums.map(p => p === "…" ? raw('<span class="p-page" aria-hidden="true">…</span>') : html`<button type="button" class="p-page" data-p="${p}"${p === state.page ? raw(' aria-current="page"') : ""}>${p}</button>`)}<button type="button" class="p-page-nav" data-p="${state.page + 1}" aria-label="Halaman berikutnya"${state.page >= pages ? raw(" disabled") : ""}>${icon("chevron-right")}</button></div>`;
        const sizeSel = $(".p-pagination-size select", pag);
        if (sizeSel) { enhanceSelect(sizeSel); if (sizeFocused) $(".p-pagination-size .p-select-trigger", pag).focus(); }
        if (focusKey) {
            const navs = $$(".p-page-nav", pag), want = focusKey === "prev" ? navs[0] : focusKey === "next" ? navs.at(-1) : null;
            (want && !want.disabled ? want : $('.p-page[aria-current="page"]', pag))?.focus({preventScroll: true});
        }
    }
    function beginLoad() {
        if (shown) { root.classList.add("is-loading"); root.setAttribute("aria-busy", "true"); } else { state.loading = true; draw(); }
    }
    async function load() {
        if (!fetcher) return draw();
        // Permintaan lama dibatalkan; respons basi tak pernah menimpa yang baru. Isi lama tetap tampil (redup) sampai data baru datang.
        ctl?.abort(); const mine = ctl = new AbortController();
        beginLoad();
        try {
            const r = await fetcher({page: state.page, size: state.size, sort: state.sort, dir: state.dir, signal: mine.signal});
            if (mine.signal.aborted) return;
            state.rows = r.rows || []; state.total = r.total ?? state.rows.length; state.error = null;
        } catch (e) { if (mine.signal.aborted || isAbort(e)) return; state.error = e; state.rows = []; state.total = 0; }
        state.loading = false; draw();
    }
    root.addEventListener("click", e => {
        const s = e.target.closest(".p-sort");
        if (s) { unlockHeight(); state.dir = state.sort === s.dataset.key && state.dir === "desc" ? "asc" : "desc"; state.sort = s.dataset.key; state.page = 1; drawSort(); drawPager(); return load(); }
        const p = e.target.closest("[data-p]");
        if (p && !p.disabled) { lockHeight(); state.page = Number(p.dataset.p); drawPager(); load(); }
    });
    root.addEventListener("change", e => { if (e.target.closest(".p-pagination-size")) { unlockHeight(); anchor = pag ? {el: scroller(), top: pag.getBoundingClientRect().top} : null; state.size = Number(e.target.value); state.page = 1; drawPager(); load(); } });
    // Cari/filter di luar tabel (toolbar kartu atau aksi kepala halaman) mengembalikan ke halaman 1; lihat pendengar global di bawah dataTable.
    root.dataset.dt = "";
    root.resetPage = () => { if (state.page === 1) return; state.page = 1; unlockHeight(); if (!fetcher) draw(); };
    root.setRows = rows => { unlockHeight(); state.rows = rows || []; state.total = state.rows.length; state.loading = false; state.error = null; state.page = Math.min(state.page, Math.max(1, Math.ceil(state.total / state.size))); draw(); };
    root.setLoading = beginLoad;
    root.setError = (err, again) => { retry = again || null; state.error = err; state.loading = false; state.total = 0; draw(); };
    root.reload = (resetPage = true) => { if (resetPage) { state.page = 1; unlockHeight(); } return load(); };
    root.state = state;
    draw();
    if (fetcher && !lazy) load();
    return root;
}
// Mengubah kolom cari/filter di toolbar kartu yang sama, atau di aksi kepala halaman (mis. rentang bulan), mengembalikan tabelnya ke halaman 1.
// Pendengar capture berjalan sebelum penangan kolom itu memuat ulang data. Isian di dalam tabel dan di dalam modal tidak dihitung.
document.addEventListener("change", e => {
    const t = e.target;
    if (!t.matches?.(".p-check input, .p-check-input") || !t.checked || MOTION_REDUCED.matches) return;
    t.classList.remove("is-pop"); void t.offsetWidth; t.classList.add("is-pop");
    t.addEventListener("animationend", () => t.classList.remove("is-pop"), {once: true});
});
["input", "change"].forEach(type => document.addEventListener(type, e => {
    const t = e.target;
    if (!t?.closest || t.closest("dialog, [data-dt]")) return;
    const scope = t.closest(".p-page-actions") ? $("#pContent") : t.closest(".p-card");
    scope?.querySelectorAll("[data-dt]").forEach(el => { if (!el.closest("dialog")) el.resetPage?.(); });
}, true));

// Kartu berisi Card header (+ slot kanan) lalu isi.
function card({title, desc, right, body, toolbar}) {
    const el = document.createElement("section");
    el.className = "p-card";
    el.innerHTML = title ? html`<div class="p-card-header"><div><h2 class="p-card-title">${title}</h2>${desc ? html`<p class="p-card-desc">${desc}</p>` : ""}</div></div>` : "";
    if (right) $(".p-card-header", el).append(...[].concat(right));
    if (toolbar) el.append(toolbar);
    if (body) el.append(...[].concat(body));
    return el;
}
// Bagian di dalam modal berisi beberapa tabel: judul teks biasa di atas kartu tabel (kartu tanpa Card header).
function sectionBlock({title, desc, body}) {
    const el = document.createElement("div");
    el.className = "p-section";
    el.innerHTML = html`<h3 class="p-section-title">${title}</h3>${desc ? html`<p class="p-hint">${desc}</p>` : ""}`;
    el.append(card({body}));
    return el;
}
function toolbar(filters = [], actions = []) {
    const el = document.createElement("div");
    el.className = "p-toolbar";
    el.innerHTML = '<div class="p-toolbar-filters"></div>';
    $(".p-toolbar-filters", el).append(...filters.filter(Boolean));
    if (actions.length) { const a = document.createElement("div"); a.className = "p-toolbar-actions"; a.append(...actions.filter(Boolean)); el.append(a); }
    return el;
}
function skeletonChart() {
    return Object.assign(document.createElement("span"), {className: "p-skeleton p-skeleton-chart"});
}
// Kerangka tunggu: tabel memakai dataTable asli (state memuat) supaya tinggi baris, header dan pagination sama dengan tabel jadinya.
function skeletonTable(rows = 10, cols = 5, pagination = true) {
    return dataTable({pageSize: rows, sizes: [rows], pagination, rowNo: false,
        columns: Array.from({length: cols}, (_, i) => ({key: "k" + i, sortable: false, label: raw('<span class="p-skeleton" style="width:60%"></span>')}))});
}
// Kartu kerangka: {rows} tabel, {fields} baris isian, {toolbar} jumlah filter; tanpa semuanya = area grafik.
function skeletonCard(title, {rows, cols = 5, pagination = false, fields = 0, toolbar = 0, desc = "", height = 0} = {}) {
    const block = (w, h = 38) => `<span class="p-skeleton" style="display:block;width:${w};height:${h}px"></span>`;
    let body;
    if (rows) body = skeletonTable(rows, cols, pagination);
    else {
        body = document.createElement("div");
        body.className = "p-card-body";
        if (fields) body.innerHTML = `<div class="p-inline-form">${Array.from({length: fields}, () => block("220px", 66)).join("")}</div>`;
        else { const c = skeletonChart(); if (height) c.style.height = height + "px"; body.append(c); }
    }
    body.setAttribute("aria-busy", "true");
    const el = card({title: title || "\u00a0", desc, body});
    if (toolbar) el.insertBefore(Object.assign(document.createElement("div"), {className: "p-toolbar", innerHTML: `<div class="p-toolbar-filters">${Array.from({length: toolbar}, () => block("220px")).join("")}</div>`}), body);
    return el;
}
function metricCards(items) {
    const el = document.createElement("div");
    el.className = "p-metrics";
    if (items.some(m => m.value == null)) el.setAttribute("aria-busy", "true");
    el.innerHTML = items.map(m => html`<div class="p-metric"><div class="p-metric-top">${icon(m.icon, m.tone ? "is-" + m.tone : "")}<span>${m.label}</span></div><p class="p-metric-value">${m.value ?? raw('<span class="p-skeleton" style="width:70%"></span>')}</p>${m.note ? html`<p class="p-metric-note">${m.note}</p>` : m.value == null ? raw('<p class="p-metric-note"><span class="p-skeleton" style="width:50%"></span></p>') : ""}</div>`).join("");
    return el;
}
function tabs(items, active, onSelect) {
    const el = document.createElement("div");
    el.className = "p-tabs"; el.setAttribute("role", "tablist");
    el.innerHTML = items.map(t => html`<button type="button" class="p-tab" role="tab" data-tab="${t.value}" aria-selected="${String(t.value === active)}">${t.label}</button>`).join("");
    el.addEventListener("click", e => {
        const b = e.target.closest("[data-tab]"); if (!b) return;
        $$(".p-tab", el).forEach(x => x.setAttribute("aria-selected", String(x === b)));
        onSelect(b.dataset.tab);
    });
    return el;
}
function button(label, {kind = "primary", iconName, onClick, size} = {}) {
    const b = document.createElement("button");
    b.type = "button"; b.className = `p-btn p-btn-${kind}${size ? " p-btn-" + size : ""}`;
    b.innerHTML = html`${iconName ? icon(iconName) : ""}<span>${label}</span>`;
    if (onClick) b.addEventListener("click", onClick);
    return b;
}
// Tombol "Aksi" di toolbar: sekunder + chevron, membuka menu yang sama dengan ikon ⋮ di tabel. items() dihitung saat dibuka (jumlah terpilih terbaru).
function aksiButton(items) {
    const b = button("", {kind: "secondary"});
    b.innerHTML = html`<span>Aksi</span>${icon("chevron-down")}`; b.setAttribute("aria-haspopup", "menu"); b.setAttribute("aria-expanded", "false");
    b.addEventListener("click", () => openMenu(b, items()));
    return b;
}
// Ikon aksi tabel: satu aksi = ikon langsung; lebih dari satu = ikon more + menu teks.
function rowActions(actions) {
    const list = actions.filter(Boolean);
    if (!list.length) return raw("");
    if (list.length === 1) return html`<button type="button" class="p-icon-btn" data-act="0" title="${list[0].label}" aria-label="${list[0].label}">${icon(list[0].icon || "eye")}</button>`;
    return html`<button type="button" class="p-icon-btn" data-act="more" title="Aksi" aria-label="Aksi" aria-haspopup="menu" aria-expanded="false">${icon("more-vertical")}</button>`;
}
function bindRowActions(td, actions) {
    const list = actions.filter(Boolean);
    const b = $("button", td); if (!b) return;
    b.addEventListener("click", () => b.dataset.act === "more" ? openMenu(b, list) : list[0].onClick());
}
// Kolom Aksi tunggal "Lihat" (ikon mata) untuk tabel Monitoring; [] bila akun tak punya hak Lihat pada menu asal modal.
function lihatColumn(menu, open) {
    if (!Session.can(menu)) return [];
    const acts = r => [{label: "Lihat", icon: "eye", onClick: () => open(r)}];
    return [{key: "_aksi", label: "Aksi", center: true, width: 64, sortable: false, render: r => rowActions(acts(r)), mount: (td, r) => bindRowActions(td, acts(r))}];
}
function statusBadge(text, tone) { return html`<span class="p-badge p-badge-dot p-badge-${tone}">${text}</span>`; }

// Grafik garis Chart.js dengan token DS.
function cssVar(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
function lineChart(canvas, {labels, series, money = true}) {
    const fmt = v => money ? (Math.abs(v) >= 1e9 ? (v / 1e9).toLocaleString("id-ID", {maximumFractionDigits: 2}) + " M" : Math.abs(v) >= 1e6 ? (v / 1e6).toLocaleString("id-ID", {maximumFractionDigits: 1}) + " jt" : formatNumber(v)) : formatNumber(v);
    // Klik garis = sorot seri itu (seri lain redup, tidak disembunyikan); klik lagi atau area kosong = normal.
    const fade = (hex, a) => /^#[0-9a-f]{6}$/i.test(hex) ? `rgba(${parseInt(hex.slice(1, 3), 16)},${parseInt(hex.slice(3, 5), 16)},${parseInt(hex.slice(5, 7), 16)},${a})` : hex;
    const HIT = 12; // px dari garis yang masih dihitung kena
    const hitSeries = (chart, e) => {
        let best = -1, min = HIT;
        chart.data.datasets.forEach((_, i) => {
            if (!chart.isDatasetVisible(i)) return;
            const pts = chart.getDatasetMeta(i).data;
            for (let k = 0; k < pts.length; k++) {
                const p = pts[k], q = pts[k + 1];
                if (p.skip) continue;
                let x1 = p.x, y1 = p.y, x2 = q && !q.skip ? q.x : p.x, y2 = q && !q.skip ? q.y : p.y;
                const dx = x2 - x1, dy = y2 - y1, len = dx * dx + dy * dy;
                const t = len ? Math.max(0, Math.min(1, ((e.x - x1) * dx + (e.y - y1) * dy) / len)) : 0;
                const d = Math.hypot(e.x - (x1 + t * dx), e.y - (y1 + t * dy));
                if (d <= min) { min = d; best = i; }
            }
        });
        return best;
    };
    const chart = new Chart(canvas, {
        type: "line",
        data: {labels, datasets: series.map(s => ({label: s.label, data: s.data, borderColor: cssVar(s.color), backgroundColor: cssVar(s.color), borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, tension: 0.25, hidden: s.hidden}))},
        options: {
            responsive: true, maintainAspectRatio: false, interaction: {mode: "index", intersect: false},
            onClick: (e, _, c) => { const i = hitSeries(c, e); c.setFocus(i === c.focusIndex ? -1 : i); },
            onHover: (e, _, c) => { canvas.style.cursor = hitSeries(c, e) >= 0 ? "pointer" : "default"; },
            plugins: {legend: {display: false}, tooltip: {callbacks: {label: c => `${c.dataset.label}: ${money ? formatRupiah(c.parsed.y) : formatNumber(c.parsed.y)}`}}},
            scales: {
                x: {grid: {display: false}, ticks: {color: cssVar("--pantau-text-tertiary"), font: {family: "Inter", size: 12}}},
                y: {beginAtZero: true, border: {display: false}, grid: {color: cssVar("--pantau-border-default")}, ticks: {color: cssVar("--pantau-text-tertiary"), font: {family: "Inter", size: 12}, callback: fmt, precision: money ? undefined : 0}},
            },
        },
    });
    chart.focusIndex = -1;
    chart.setFocus = i => {
        chart.focusIndex = i;
        chart.data.datasets.forEach((ds, k) => {
            const base = cssVar(series[k].color), on = i < 0 || i === k;
            ds.borderColor = ds.backgroundColor = on ? base : fade(base, 0.25);
            ds.borderWidth = i === k ? 3 : 2;
        });
        chart.update();
    };
    return chart;
}
function chartLegend(chart, series) {
    const el = document.createElement("div");
    el.className = "p-legend";
    el.innerHTML = series.map((s, i) => html`<button type="button" class="p-legend-item" style="--dot:var(${s.color})" aria-pressed="${String(!s.hidden)}" data-i="${i}">${s.label}</button>`).join("");
    el.addEventListener("click", e => {
        const b = e.target.closest("[data-i]"); if (!b) return;
        const ds = chart.data.datasets[b.dataset.i]; ds.hidden = !ds.hidden;
        b.setAttribute("aria-pressed", String(!ds.hidden));
        if (ds.hidden && chart.focusIndex === Number(b.dataset.i)) chart.setFocus(-1); else chart.update();
    });
    return el;
}

// ---------- Aplikasi: router hash, shell, login ----------
// App.init({web, nav, routes, homeFor}) dipanggil tiap web. Route: { title, render(content, params) }.
const App = {
    web: "pantau", nav: [], routes: {}, year: new Date().getFullYear(), current: null, cleanup: null,
    async init({web, nav, routes, home}) {
        Object.assign(this, {web, nav, routes, home});
        Session.web = web;
        try { const y = Number(sessionStorage.getItem("pantau.year")); if (y) this.year = y; } catch {}
        addEventListener("hashchange", () => this.route());
        if (!Session.token) return this.showLogin();
        try {
            Session.user = await api("/api/auth/me");
        } catch (e) {
            if (e.status !== 401) this.fatal(e);
            return;
        }
        this.start();
    },
    start() {
        if (Session.user.must_change_password) return this.showPassword();
        const years = Session.user.years?.length ? Session.user.years : [new Date().getFullYear()];
        if (!years.includes(this.year)) this.year = years[0];
        Session.startRefresh();
        this.renderShell();
        this.route();
        // Keadaan awal (grup aktif terbuka, sidebar ciut dari penyimpanan) tanpa animasi.
        requestAnimationFrame(() => requestAnimationFrame(() => $(".p-app")?.classList.remove("is-nav-init")));
    },
    async setYear(y) {
        const prev = this.year;
        this.year = Number(y);
        // yearSwitch: halaman tahu render ini karena ganti Tahun, bukan buka halaman (mis. Aktivitas mempertahankan bulan).
        let r; this.yearSwitch = true;
        try { r = await this.route(); } finally { this.yearSwitch = false; }
        if (r === false) { this.year = prev; $(".p-topbar-year select").value = prev; return; }
        try { sessionStorage.setItem("pantau.year", y); } catch {}
    },
    // Menu dan route yang boleh dibuka akun ini (dihitung dari visible()).
    allowed(path) { const r = this.routes[path]; return r && (!r.visible || r.visible()); },
    parse() {
        const [path, qs] = location.hash.replace(/^#\/?/, "").split("?");
        return {path: path || "", params: Object.fromEntries(new URLSearchParams(qs || ""))};
    },
    go(path, params = {}) {
        const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== "" && v != null)).toString();
        const target = "#/" + path + (qs ? "?" + qs : "");
        if (location.hash === target) this.route(); else location.hash = target;
    },
    // Halaman boleh memasang App.leaveGuard (async → boolean), mis. Workspace dengan perubahan belum disimpan.
    async route() {
        if (!Session.user) return;
        if (this.leaveGuard) {
            if (!(await this.leaveGuard())) { if (location.hash !== this.currentHash) history.replaceState(null, "", this.currentHash); return false; }
            this.leaveGuard = null;
        }
        closeMenu(); closeModals();
        let {path, params} = this.parse();
        if (!this.allowed(path)) {
            const first = this.home();
            if (!first) return this.renderForbidden();
            if (path && this.routes[path]) toast("Anda tidak punya akses ke halaman itu.", "warning");
            return this.go(first);
        }
        this.current = path; this.currentHash = location.hash;
        $$(".p-nav-item[data-route]").forEach(a => a.toggleAttribute("aria-current", false));
        const link = $(`.p-nav-item[data-route="${path}"]`);
        if (link) link.setAttribute("aria-current", "page");
        $$(".p-nav-group").forEach(g => {
            const has = !!g.querySelector('[aria-current="page"]'), sec = g.classList.contains("is-section");
            if (sec && !has) return; // section lain tetap sesuai pilihan pengguna
            if (!sec) g.classList.toggle("has-active", has);
            g.dataset.open = String(has); g.firstElementChild.setAttribute("aria-expanded", String(has));
        });
        $(".p-app")?.classList.remove("is-nav-open"); this.syncNav?.();
        this.cleanup?.(); this.cleanup = null;
        const content = $("#pContent");
        content.innerHTML = "";
        const r = this.routes[path];
        document.title = `${r.title} · PANTAU${this.web === "admin" ? " Admin" : ""}`;
        try { const c = r.render(content, params); this.cleanup = typeof c === "function" ? c : null; } catch (e) { console.error(e); content.append(errorState(e, () => this.route())); }
        this.frame(content);
        window.scrollTo(0, 0);
        // Isi halaman baru memudar masuk (opacity + geser 4px); sidebar dan top bar diam.
        if (!MOTION_REDUCED.matches) content.animate({opacity: [0, 1], transform: ["translateY(4px)", "none"]}, {duration: 180, easing: "ease-out"});
    },
    // Halaman yang menunggu data tanpa kerangka sendiri (tanpa skeleton/aria-busy) diberi kerangka tabel; hilang begitu halaman menambah isi atau semua permintaannya selesai.
    frame(content) {
        this.settle = null;
        const waiting = () => apiPending.size > 0;
        if (!waiting() || content.querySelector(".p-skeleton, [aria-busy=true], .p-empty")) return;
        const el = skeletonCard("", {rows: 10, cols: 5, pagination: true, toolbar: 3});
        content.append(el);
        const stop = () => { el.remove(); watch.disconnect(); if (this.settle === check) this.settle = null; };
        const watch = new MutationObserver(list => { if (list.some(m => !el.contains(m.target) && m.addedNodes.length)) stop(); });
        watch.observe(content, {childList: true, subtree: true});
        const check = () => setTimeout(() => { if (!waiting() || !el.isConnected) stop(); }, 0);
        this.settle = check;
    },
    renderForbidden() {
        $("#pContent").replaceChildren(emptyState({title: "Tidak ada menu untuk akun ini", desc: this.web === "admin" ? "Akun ini tidak punya menu di admin PANTAU. Hubungi pengelola user PANTAU." : "Akun Anda belum diberi hak Lihat di menu mana pun. Hubungi pengelola user PANTAU.", error: true}));
    },
    renderShell() {
        const u = Session.user;
        const role = {superadmin: "Superadmin", pegawai: "Pegawai KC Bekasi", bu: "Akun Badan Usaha", skpd: "Akun SKPD", satker: "Akun Satker"}[u.jenis] || "";
        // Item: {route,label,icon} atau grup {label,icon,children} (grup boleh bersarang, mis. PPU BU › Tagihan › Upload Excel).
        const item = (it, depth) => {
            if (it.children) {
                const kids = it.children.map(c => item(c, depth + 1)).join("");
                if (!kids) return "";
                // Semua grup tertutup; route() membuka grup yang berisi menu aktif.
                return html`<div class="p-nav-group" data-open="false"><button type="button" class="p-nav-item${depth ? " is-sub" : ""}" data-depth="${depth}" aria-expanded="false" title="${it.label}">${depth ? "" : icon(it.icon)}<span>${it.label}</span>${icon("chevron-down", "p-nav-chevron")}</button><div class="p-nav-sub"><div class="p-nav-sub-in">${raw(kids)}</div></div></div>`;
            }
            return this.allowed(it.route) ? html`<a class="p-nav-item${depth ? " is-sub" : ""}" data-depth="${depth}" title="${it.label}" href="#/${it.route}" data-route="${it.route}">${depth ? "" : icon(it.icon)}<span>${it.label}</span></a>` : "";
        };
        const navHtml = this.nav.map(sec => {
            const items = sec.items.map(it => item(it, 0)).join("");
            if (!items) return "";
            // Section berlabel = grup yang sama dengan p-nav-group (data-open, p-nav-sub); tanpa label tetap datar.
            return sec.label ? html`<div class="p-nav-group is-section" data-open="false"><button type="button" class="p-nav-section" aria-expanded="false">${sec.label}${icon("chevron-down", "p-nav-chevron")}</button><div class="p-nav-sub"><div class="p-nav-sub-in">${raw(items)}</div></div></div>` : html`${raw(items)}`;
        }).join("");
        document.body.innerHTML = html`<a class="p-sr" href="#pContent">Lewati ke konten</a><div class="p-app is-nav-init"><aside class="p-sidebar" id="pSidebar" aria-label="Menu utama"><div class="p-sidebar-brand"><img class="p-brand-full" src="/shared/brand/logo-full.svg" alt="Pantau${this.web === "admin" ? " Admin" : ""}" width="86" height="40"><img class="p-brand-mark" src="/shared/brand/logo-mark.svg" alt="Pantau${this.web === "admin" ? " Admin" : ""}" width="40" height="40"><button type="button" class="p-btn p-btn-tertiary p-sidebar-close" aria-controls="pSidebar" aria-label="Sembunyikan menu">${icon("sidebar")}</button></div><nav>${raw(navHtml)}</nav></aside><div class="p-nav-backdrop" aria-hidden="true"></div><div class="p-main"><header class="p-topbar"><button type="button" class="p-btn p-btn-tertiary p-topbar-toggle" aria-controls="pSidebar" aria-expanded="true">${icon("sidebar")}<span class="p-topbar-toggle-text"></span></button><span class="p-topbar-divider p-topbar-divider-clock" aria-hidden="true"></span><p class="p-topbar-clock" data-clock></p><div class="p-control p-select p-topbar-year"><select aria-label="Tahun data">${(u.years?.length ? u.years : [this.year]).map(y => html`<option value="${y}">${y}</option>`)}</select></div><span class="p-topbar-divider" aria-hidden="true"></span><button type="button" class="p-user" aria-haspopup="menu" aria-expanded="false"><span class="p-avatar" aria-hidden="true">${initials(u.nama || u.username)}</span><span class="p-user-text"><span class="p-user-name">${u.nama || u.username}</span><span class="p-user-role">${role}</span></span>${icon("chevron-down")}</button></header><main class="p-content" id="pContent" tabindex="-1"></main></div></div>`;
        const yearSel = enhanceSelect($(".p-topbar-year select"));
        yearSel.value = this.year;
        yearSel.addEventListener("change", () => this.setYear(yearSel.value));
        // Tombol sidebar: desktop = sidebar ciut 68px/lebar (disimpan); layar sempit = rail 68px tetap tampak, lebar 240px sebagai lapisan (tidak disimpan). is-rail = tampilan 68px. Label ikut status: Sembunyikan/Tampilkan.
        const app = $(".p-app"), toggle = $(".p-topbar-toggle"), media = matchMedia("(max-width: 1023px)"), narrow = () => media.matches;
        this.syncNav = () => {
            const rail = narrow() ? !app.classList.contains("is-nav-open") : app.classList.contains("is-nav-collapsed"), text = rail ? "Tampilkan" : "Sembunyikan";
            app.classList.toggle("is-rail", rail);
            toggle.setAttribute("aria-expanded", String(!rail)); toggle.setAttribute("aria-label", `${text} menu`); $(".p-topbar-toggle-text", toggle).textContent = text;
        };
        const setCollapsed = c => { app.classList.toggle("is-nav-collapsed", c); localStorage.setItem("pantau.nav.collapsed", c ? "1" : ""); this.syncNav(); };
        const setOpen = o => { app.classList.toggle("is-nav-open", o); this.syncNav(); };
        app.classList.toggle("is-nav-collapsed", localStorage.getItem("pantau.nav.collapsed") === "1");
        this.syncNav();
        media.addEventListener("change", () => { app.classList.remove("is-nav-open"); this.syncNav(); });
        toggle.addEventListener("click", () => {
            if (narrow()) setOpen(!app.classList.contains("is-nav-open"));
            else setCollapsed(!app.classList.contains("is-nav-collapsed"));
        });
        $(".p-nav-backdrop").addEventListener("click", () => setOpen(false));
        $(".p-sidebar-close").addEventListener("click", () => { setOpen(false); toggle.focus(); });
        document.removeEventListener("keydown", this.navKey);
        this.navKey = e => { if (e.key === "Escape" && narrow() && app.classList.contains("is-nav-open") && !document.querySelector("dialog[open], .p-menu")) { setOpen(false); toggle.focus(); } };
        document.addEventListener("keydown", this.navKey);
        $("nav", app).addEventListener("click", e => { if (narrow() && e.target.closest("a.p-nav-item")) setOpen(false); });
        const toggleGroup = (g, open) => { g.dataset.open = String(open); g.firstElementChild.setAttribute("aria-expanded", String(open)); };
        $$(".p-nav-section").forEach(b => b.addEventListener("click", () => toggleGroup(b.parentElement, b.parentElement.dataset.open !== "true")));
        $$(".p-nav-group > .p-nav-item").forEach(b => b.addEventListener("click", () => {
            const g = b.parentElement;
            if (app.classList.contains("is-rail")) { if (narrow()) setOpen(true); else setCollapsed(false); g.dataset.open = "true"; b.setAttribute("aria-expanded", "true"); const sec = g.closest(".is-section"); if (sec) toggleGroup(sec, true); return; }
            const open = g.dataset.open !== "true";
            g.dataset.open = String(open); b.setAttribute("aria-expanded", String(open));
        }));
        $(".p-user").addEventListener("click", e => openMenu(e.currentTarget, [
            {label: "Ganti Kata Sandi", onClick: () => this.changePasswordModal()},
            this.web === "pantau" && Session.canAdmin ? {label: "Buka admin-pantau", onClick: () => { location.href = APP_URL.admin; }} : null,
            this.web === "admin" ? {label: "Buka pantau", onClick: () => { location.href = APP_URL.pantau; }} : null,
            {label: "Keluar", danger: true, onClick: () => this.logout()},
        ].filter(Boolean)));
        const fmt = new Intl.DateTimeFormat("id-ID", {timeZone: "Asia/Jakarta", weekday: "long", day: "numeric", month: "long", year: "numeric"});
        const tfmt = new Intl.DateTimeFormat("id-ID", {timeZone: "Asia/Jakarta", hour: "2-digit", minute: "2-digit", hour12: false});
        const tick = () => { const n = new Date(); $("[data-clock]").textContent = `${fmt.format(n)} · ${tfmt.format(n).replace(":", ".")} WIB`; };
        tick(); clearInterval(this.clock); this.clock = setInterval(tick, 15000);
    },
    async logout() {
        if (this.leaveGuard && !(await this.leaveGuard())) return;
        this.leaveGuard = null; this.cleanup?.(); this.cleanup = null;
        try { await api("/api/auth/logout", {method: "POST"}); } catch {}
        Session.token = null; Session.user = null;
        location.hash = ""; this.showLogin();
    },
    loginShell(inner) {
        clearInterval(this.clock); // jam top bar sudah tidak ada di halaman ini
        document.title = "Masuk · PANTAU" + (this.web === "admin" ? " Admin" : "");
        document.body.innerHTML = html`<main class="p-login"><div class="p-login-card"><img src="/shared/brand/logo-full.svg" alt="Pantau" width="86" height="40">${inner}</div></main>`;
    },
    showLogin(notice) {
        clearInterval(Session.timer); Session.user = null; this.leaveGuard = null;
        Session.warning = null; this.cleanup?.(); this.cleanup = null; // sesi habis di tengah halaman: pewaktu halaman ikut dibersihkan
        this.loginShell(html`<div><h1>Masuk${this.web === "admin" ? " ke admin-pantau" : ""}</h1><p class="p-login-desc">${this.web === "admin" ? "Khusus akun internal yang mengelola data. Gunakan nama pengguna dan kata sandi akun Anda." : "Gunakan nama pengguna dan kata sandi akun Anda. Akun BU memakai Kode BU 8 digit."}</p></div>${notice ? html`<p class="p-alert p-alert-warning" role="status">${notice}</p>` : ""}<form novalidate><div class="p-field"><label class="p-label" for="lgUser">Nama Pengguna</label><div class="p-control"><input id="lgUser" name="username" autocomplete="username" required autocapitalize="off" spellcheck="false"></div></div><div class="p-field" id="lgPassField"><label class="p-label" for="lgPass">Kata Sandi</label><div class="p-control"><input id="lgPass" name="password" type="password" autocomplete="current-password" required><button type="button" class="p-search-clear" aria-label="Tampilkan kata sandi" aria-pressed="false">${icon("eye")}</button></div><p class="p-hint" id="lgError" role="alert" hidden></p></div><button type="submit" class="p-btn p-btn-primary p-btn-lg p-btn-block">Masuk</button></form>`);
        bindEye($("#lgPassField"));
        const form = $("form"), err = $("#lgError"), submit = $("button[type=submit]", form);
        const sync = () => { submit.disabled = !form.username.value.trim() || !form.password.value; };
        form.addEventListener("input", () => { sync(); err.hidden = true; $("#lgPassField").classList.remove("p-field-error"); });
        sync();
        form.addEventListener("submit", async e => {
            e.preventDefault();
            if (submit.disabled) return;
            submit.disabled = true; submit.textContent = "Memeriksa...";
            try {
                const r = await api("/api/auth/login", {method: "POST", body: {username: form.username.value.trim(), password: form.password.value, web: this.web}});
                Session.token = r.token; Session.user = r.user;
                this.start();
            } catch (ex) {
                err.textContent = ex.message; err.hidden = false;
                $("#lgPassField").classList.add("p-field-error");
                submit.textContent = "Masuk"; sync(); form.password.select();
            }
        });
        $("#lgUser").focus();
    },
    // Wajib ganti kata sandi (login pertama / setelah reset).
    showPassword() {
        this.loginShell(html`<div><h1>Ganti Kata Sandi</h1><p class="p-login-desc">Kata sandi awal harus diganti sebelum Anda melanjutkan.</p></div>${passwordForm(true)}`);
        bindPasswordForm($("form"), async () => {
            Session.user = await api("/api/auth/me");
            this.start(); // shell menggantikan body, jadi toast dibuat sesudahnya
            toast("Kata sandi berhasil diganti.");
        });
    },
    changePasswordModal() {
        const m = openModal({title: "Ganti Kata Sandi", body: passwordForm(false), footer: []});
        bindPasswordForm($("form", m.body), () => { m.close(); toast("Kata sandi berhasil diganti."); }, m.close);
    },
    fatal(e) {
        clearInterval(this.clock); clearInterval(Session.timer);
        document.body.innerHTML = "";
        const main = document.createElement("main"); main.className = "p-login";
        main.append(errorState(e, () => location.reload()));
        document.body.append(main);
    },
};
function bindEye(field) {
    const b = $(".p-search-clear", field), input = $("input", field);
    b.addEventListener("click", () => {
        const show = input.type === "password"; input.type = show ? "text" : "password";
        b.setAttribute("aria-pressed", String(show)); b.setAttribute("aria-label", show ? "Sembunyikan kata sandi" : "Tampilkan kata sandi");
        $("use", b).setAttribute("href", "/shared/icons.svg#i-" + (show ? "eye-off" : "eye"));
    });
}
function passwordForm(first) {
    const pw = (id, label, ac) => html`<div class="p-field" id="${id}F"><label class="p-label" for="${id}">${label}</label><div class="p-control"><input id="${id}" type="password" autocomplete="${ac}" required><button type="button" class="p-search-clear" aria-label="Tampilkan kata sandi" aria-pressed="false">${icon("eye")}</button></div><p class="p-hint" role="alert" hidden></p></div>`;
    return html`<form novalidate>${pw("pwOld", first ? "Kata Sandi Awal" : "Kata Sandi Lama", "current-password")}${pw("pwNew", "Kata Sandi Baru", "new-password")}${pw("pwNew2", "Ulangi Kata Sandi Baru", "new-password")}<div class="p-modal-actions" style="display:flex;gap:12px;justify-content:flex-end">${first ? "" : raw('<button type="button" class="p-btn p-btn-secondary" data-cancel>Batal</button>')}<button type="submit" class="p-btn p-btn-primary${first ? " p-btn-lg p-btn-block" : ""}">Simpan kata sandi</button></div></form>`;
}
function bindPasswordForm(form, onDone, onCancel) {
    $$(".p-field", form).forEach(bindEye);
    $("[data-cancel]", form)?.addEventListener("click", onCancel);
    const setErr = (id, msg) => { const f = $(`#${id}F`, form); f.classList.toggle("p-field-error", !!msg); const h = $(".p-hint", f); h.hidden = !msg; h.textContent = msg || ""; };
    form.addEventListener("input", e => { const f = e.target.closest(".p-field"); if (f?.classList.contains("p-field-error")) setErr(f.id.slice(0, -1), ""); });
    form.addEventListener("submit", async e => {
        e.preventDefault();
        const o = $("#pwOld", form).value, n = $("#pwNew", form).value, n2 = $("#pwNew2", form).value;
        ["pwOld", "pwNew", "pwNew2"].forEach(id => setErr(id, ""));
        if (!o) return setErr("pwOld", "Isi kata sandi saat ini.");
        if (n.length < 8) return setErr("pwNew", "Kata sandi baru minimal 8 karakter.");
        if (n === o) return setErr("pwNew", "Kata sandi baru harus berbeda dari kata sandi saat ini.");
        if (n !== n2) return setErr("pwNew2", "Kata sandi baru tidak sama.");
        const btn = $("button[type=submit]", form); btn.disabled = true;
        try { const r = await api("/api/auth/password", {method: "POST", body: {old: o, new: n}}); if (r?.token) Session.token = r.token; await onDone(); }
        catch (ex) { setErr(/tidak sesuai|awal/i.test(ex.message) ? "pwOld" : "pwNew", ex.message); }
        finally { btn.disabled = false; }
    });
    $("#pwOld", form).focus();
}

// Filter periode di Page head: Dari bulan s.d. bulan (nama bulan saja; tahun dari Top bar).
function periodFilter({months, from, to, onChange}) {
    const wrap = document.createElement("div");
    wrap.className = "p-page-actions p-period";
    const list = months?.length ? months : MONTHS;
    const a = selectField({label: "Dari Bulan", options: list, value: from});
    const b = selectField({label: "Sampai Dengan", options: list, value: to});
    const sa = $("select", a), sb = $("select", b);
    const fire = which => {
        if (list.indexOf(sa.value) > list.indexOf(sb.value)) (which === "a" ? sb : sa).value = which === "a" ? sa.value : sb.value;
        onChange(sa.value, sb.value);
    };
    sa.addEventListener("change", () => fire("a")); sb.addEventListener("change", () => fire("b"));
    wrap.append(a, b);
    return wrap;
}
// Filter satu bulan (BU L2/L3, PPU BU, PPU PN): label "Bulan", onChange(bulan). Perilaku = rentang dari=sampai=bulan itu.
function monthFilter({months, value, onChange}) {
    const wrap = document.createElement("div");
    wrap.className = "p-page-actions p-period is-single";
    const f = selectField({label: "Bulan", options: months?.length ? months : MONTHS, value});
    $("select", f).addEventListener("change", e => onChange(e.target.value));
    wrap.append(f);
    return wrap;
}
function pageHead(title, desc, actions = []) {
    const el = document.createElement("div");
    el.className = "p-page-head";
    el.innerHTML = html`<div><h1 class="p-page-title">${title}</h1>${desc ? html`<p class="p-page-desc">${desc}</p>` : ""}</div>`;
    const acts = actions.filter(Boolean);
    if (acts.length) {
        const holder = acts.length === 1 && acts[0].classList?.contains("p-page-actions") ? acts[0] : Object.assign(document.createElement("div"), {className: "p-page-actions"});
        if (holder !== acts[0]) holder.append(...acts);
        el.append(holder);
    }
    return el;
}
