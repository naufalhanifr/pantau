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
    const d = new Date(String(value).length === 10 ? value + "T00:00:00" : value);
    return isNaN(d) ? String(value) : d.toLocaleDateString("id-ID", {day: "2-digit", month: "long", year: "numeric", timeZone: "Asia/Jakarta"});
}
function formatDateTime(value) {
    if (!value) return "-";
    // Waktu server tanpa zona ("2026-12-12 13:05:00") sudah WIB.
    const text = String(value), naive = /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2})?$/.test(text);
    const d = new Date(naive ? text.replace(" ", "T") + "+07:00" : text);
    return isNaN(d) ? text : d.toLocaleString("id-ID", {day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Jakarta"}).replace(/\./g, ".") + " WIB";
}
// Alamat dua web: produksi beda subdomain, dev (localhost/IP) satu host dengan admin di /admin.
const APP_URL = location.hostname.endsWith(".evora-studio.com")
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
    if (Array.isArray(detail)) detail = detail.map(item => item?.msg ?? item).join("\n");
    if (typeof detail === "string" && detail) return detail;
    return PANTAU_ERROR_MESSAGES[status] || PANTAU_ERROR_MESSAGES[status >= 500 ? 500 : 400];
}

// ---------- Sesi akun ----------
// Token disimpan di sessionStorage per tab: muat ulang tetap masuk, tutup tab = keluar. Refresh token tiap 10 menit selama ada aktivitas.
const Session = {
    web: "pantau", user: null, lastActivity: Date.now(), timer: null,
    get key() { return `pantau.${this.web}.token`; },
    get token() { try { return sessionStorage.getItem(this.key); } catch { return null; } },
    set token(v) { try { v ? sessionStorage.setItem(this.key, v) : sessionStorage.removeItem(this.key); } catch {} },
    can(menu, aksi = "lihat") { return !!this.user?.hak?.[menu]?.[aksi]; },
    canEdit(menu) { return ["tambah", "ubah", "hapus"].some(a => this.can(menu, a)); },
    get internal() { return ["superadmin", "pegawai"].includes(this.user?.jenis); },
    startRefresh() {
        clearInterval(this.timer);
        ["click", "keydown", "scroll"].forEach(ev => addEventListener(ev, () => { this.lastActivity = Date.now(); }, {passive: true}));
        this.timer = setInterval(async () => {
            if (!this.token || Date.now() - this.lastActivity > 25 * 60 * 1000) return;
            try { const r = await api("/api/auth/refresh", {method: "POST"}); if (r?.token) this.token = r.token; } catch {}
        }, 10 * 60 * 1000);
    },
};

async function apiRaw(path, {method = "GET", body, query, form} = {}) {
    const url = new URL(path, location.origin);
    Object.entries(query || {}).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, v); });
    const headers = {};
    if (Session.token) headers.Authorization = `Bearer ${Session.token}`;
    if (body !== undefined) headers["Content-Type"] = "application/json";
    let response;
    try {
        response = await fetch(url, {method, headers, body: form || (body !== undefined ? JSON.stringify(body) : undefined)});
    } catch {
        throw Object.assign(new TypeError(PANTAU_ERROR_MESSAGES[0]), {status: 0});
    }
    if (!response.ok) {
        const text = await response.text();
        const err = Object.assign(new Error(pantauErrorMessage(response.status, text)), {status: response.status});
        try { err.detail = JSON.parse(text)?.detail; } catch {}
        if (response.status === 401 && Session.token && !path.startsWith("/api/auth/login")) { Session.token = null; App.showLogin("Sesi berakhir. Silakan masuk kembali."); }
        if (response.status === 403 && /Ganti kata sandi/.test(err.message)) App.showPassword();
        throw err;
    }
    return response;
}
async function api(path, opts) {
    const response = await apiRaw(path, opts);
    try { return await response.json(); } catch { throw new Error(PANTAU_UNREADABLE); }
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
function toast(message, tone = "success") {
    let host = $(".p-toast-host");
    if (!host) { host = document.createElement("div"); host.className = "p-toast-host"; host.setAttribute("role", "status"); document.body.append(host); }
    const el = document.createElement("div");
    el.className = `p-alert p-alert-${tone}`; el.textContent = message;
    host.append(el); setTimeout(() => el.remove(), tone === "error" ? 8000 : 4000);
}

// openModal({title, size: sm|md|lg, body: html|Node, footer: [{label, kind, onClick, close}], onClose}) → {dialog, body, close}
function openModal({title, size = "sm", body = "", footer = [{label: "Tutup", kind: "secondary", close: true}], onClose} = {}) {
    const dialog = document.createElement("dialog");
    dialog.className = `p-modal${size !== "sm" ? " p-modal-" + size : ""}`;
    dialog.setAttribute("aria-labelledby", "pModalTitle" + Date.now());
    dialog.innerHTML = html`<div class="p-modal-header"><h2 class="p-modal-title" id="${dialog.getAttribute("aria-labelledby")}">${title}</h2><button type="button" class="p-modal-close" aria-label="Tutup">${icon("close", "p-icon-24")}</button></div><div class="p-modal-body"></div>${footer.length ? raw('<div class="p-modal-footer"></div>') : ""}`;
    const bodyEl = $(".p-modal-body", dialog);
    if (body instanceof Node) bodyEl.append(body); else bodyEl.innerHTML = String(body);
    const close = () => { if (dialog.open) dialog.close(); };
    footer.forEach(b => {
        const btn = document.createElement("button");
        btn.type = "button"; btn.className = `p-btn p-btn-${b.kind || "primary"}`; btn.textContent = b.label;
        if (b.id) btn.id = b.id;
        btn.addEventListener("click", async () => {
            if (b.onClick) { btn.disabled = true; try { if (await b.onClick({dialog, body: bodyEl, close, button: btn}) === false) return; } finally { btn.disabled = false; } }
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
function confirmDialog({title, message, confirmText = "Lanjutkan", tone = "primary"}) {
    return new Promise(resolve => {
        let ok = false;
        openModal({title, body: html`<p class="p-pre">${message}</p>`, onClose: () => resolve(ok), footer: [
            {label: "Batal", kind: "secondary"},
            {label: confirmText, kind: tone === "danger" ? "destructive" : "primary", onClick: () => { ok = true; }},
        ]});
    });
}

// Menu dropdown di bawah/atas pemicu. items: [{label, onClick, danger, selected}] atau node kustom.
let openMenuEl = null;
function closeMenu() { openMenuEl?.remove(); openMenuEl?._trigger?.setAttribute("aria-expanded", "false"); openMenuEl = null; }
function placeMenu(menu, trigger, matchWidth) {
    const r = trigger.getBoundingClientRect();
    if (matchWidth) menu.style.minWidth = r.width + "px";
    document.body.append(menu);
    const h = menu.offsetHeight, w = menu.offsetWidth;
    const below = innerHeight - r.bottom - 8 >= h || r.top < h;
    menu.style.top = (below ? r.bottom + 4 : r.top - h - 4) + "px";
    menu.style.left = Math.max(8, Math.min(r.right - w, innerWidth - w - 8, matchWidth ? r.left : r.right - w)) + "px";
    if (matchWidth) menu.style.left = Math.max(8, Math.min(r.left, innerWidth - w - 8)) + "px";
}
function openMenu(trigger, items) {
    if (openMenuEl?._trigger === trigger) return closeMenu();
    closeMenu();
    const menu = document.createElement("div");
    menu.className = "p-menu"; menu.setAttribute("role", "menu"); menu._trigger = trigger;
    items.forEach(it => {
        const b = document.createElement("button");
        b.type = "button"; b.className = "p-menu-item" + (it.danger ? " is-danger" : ""); b.setAttribute("role", "menuitem"); b.textContent = it.label;
        b.addEventListener("click", () => { closeMenu(); it.onClick?.(); });
        menu.append(b);
    });
    placeMenu(menu, trigger, false);
    trigger.setAttribute("aria-expanded", "true");
    openMenuEl = menu; menu.querySelector("button")?.focus();
}
document.addEventListener("click", e => { if (openMenuEl && !openMenuEl.contains(e.target) && !openMenuEl._trigger.contains(e.target)) closeMenu(); });
document.addEventListener("keydown", e => {
    if (!openMenuEl) return;
    const items = $$(".p-menu-item", openMenuEl), i = items.indexOf(document.activeElement);
    if (e.key === "Escape") { const t = openMenuEl._trigger; closeMenu(); t.focus(); }
    else if (e.key === "ArrowDown") { e.preventDefault(); items[(i + 1) % items.length]?.focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); items[(i - 1 + items.length) % items.length]?.focus(); }
});
addEventListener("resize", closeMenu);
document.addEventListener("scroll", e => { if (openMenuEl && !openMenuEl.contains(e.target)) closeMenu(); }, true);

// Combobox: Select yang bisa dicari. options: [{value, label}]. Mengembalikan elemen .p-field.
// search(q) → Promise<options>: opsi diambil dari server saat mengetik (mis. daftar BU).
function combobox({label, options = [], value = "", placeholder = "Semua", allLabel = "Semua", onChange, id, search}) {
    const field = document.createElement("div");
    field.className = "p-field p-combo";
    const cid = id || "cb" + Math.random().toString(36).slice(2, 8);
    field.innerHTML = html`<label class="p-label" for="${cid}">${label}</label><button type="button" class="p-control" id="${cid}" aria-haspopup="listbox" aria-expanded="false"><span class="p-combo-value"></span>${icon("chevron-down")}</button>`;
    const btn = $("button", field), out = $(".p-combo-value", field);
    let current = value, opts = options;
    const render = () => {
        const o = opts.find(x => String(x.value) === String(current));
        out.textContent = o ? o.label : (current ? current : placeholder);
        out.classList.toggle("is-placeholder", !o && !current);
    };
    field.setOptions = list => { opts = list; render(); };
    field.setValue = v => { current = v ?? ""; render(); };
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
            list.innerHTML = shown.length ? shown.map(o => html`<button type="button" class="p-menu-item" role="option" aria-selected="${String(String(o.value) === String(current))}" data-v="${o.value}">${o.label}</button>`).join("") : '<p class="p-menu-empty">Tidak ada yang cocok</p>';
            if (all.length > shown.length) list.insertAdjacentHTML("beforeend", `<p class="p-menu-empty">${all.length - shown.length} lainnya, ketik untuk mempersempit.</p>`);
        };
        list.addEventListener("click", e => {
            const b = e.target.closest("[data-v]"); if (!b) return;
            current = b.dataset.v; render(); closeMenu(); btn.focus(); onChange?.(current);
        });
        const remote = debounce(async () => {
            const q = input.value.trim();
            try { const list2 = await search(q); if (input.value.trim() === q) { opts = list2; draw(); } } catch (e) { list.innerHTML = html`<p class="p-menu-empty">${e.message}</p>`; }
        });
        input.addEventListener("input", search ? remote : draw);
        if (search) remote();
        input.addEventListener("keydown", e => { if (e.key === "ArrowDown") { e.preventDefault(); $(".p-menu-item", list)?.focus(); } });
        draw(); placeMenu(menu, btn, true); btn.setAttribute("aria-expanded", "true"); openMenuEl = menu; input.focus();
    });
    render();
    return field;
}

// Select native bergaya DS.
function selectField({label, options, value = "", id, onChange, placeholder}) {
    const sid = id || "sel" + Math.random().toString(36).slice(2, 8);
    const field = document.createElement("div");
    field.className = "p-field";
    field.innerHTML = html`<label class="p-label" for="${sid}">${label}</label><div class="p-control p-select"><select id="${sid}">${placeholder !== undefined ? html`<option value="">${placeholder}</option>` : ""}${options.map(o => { const v = typeof o === "object" ? o.value : o, l = typeof o === "object" ? o.label : o; return html`<option value="${v}">${l}</option>`; })}</select></div>`;
    const sel = $("select", field); sel.value = value;
    if (onChange) sel.addEventListener("change", () => onChange(sel.value));
    return field;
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
    f.error = msg => { f.classList.toggle("p-field-error", !!msg); const h = $(".p-hint", f); h.hidden = !msg; h.textContent = msg || ""; };
    return f;
}
function textareaField(label, value = "", {placeholder = ""} = {}) {
    const fid = "f" + Math.random().toString(36).slice(2, 8);
    const f = document.createElement("div");
    f.className = "p-field";
    f.innerHTML = html`<label class="p-label" for="${fid}">${label}</label><div class="p-control p-control-textarea"><textarea id="${fid}" rows="3" maxlength="5000" placeholder="${placeholder}"></textarea></div><p class="p-hint" role="alert" hidden></p>`;
    f.input = $("textarea", f); f.input.value = value ?? "";
    f.error = msg => { f.classList.toggle("p-field-error", !!msg); const h = $(".p-hint", f); h.hidden = !msg; h.textContent = msg || ""; };
    return f;
}
// Pilihan radio dalam fieldset; nilai "" = belum dipilih.
function radioField(label, options, value = "") {
    const name = "r" + Math.random().toString(36).slice(2, 8);
    const f = document.createElement("fieldset");
    f.className = "p-field p-radio-group";
    f.innerHTML = html`<legend class="p-label">${label}</legend><div class="p-radio-row">${options.map(o => html`<label class="p-check"><input type="radio" name="${name}" value="${o}"${o === value ? raw(" checked") : ""}><span>${o}</span></label>`)}</div><p class="p-hint" role="alert" hidden></p>`;
    Object.defineProperty(f, "value", {get: () => $("input:checked", f)?.value || ""});
    f.error = msg => { f.classList.toggle("p-field-error", !!msg); const h = $(".p-hint", f); h.hidden = !msg; h.textContent = msg || ""; };
    return f;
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
// columns: [{key, label, num, center, strong, width, sortable=true, render(row,i) → html}]
// Mode klien: setRows(rows). Mode server: fetch({page,size,sort,dir}) → {total, rows}.
function dataTable({columns, pageSize = 10, sizes = [10, 20, 50, 100], fetch: fetcher, sort = null, dir = "desc", emptyTitle, emptyDesc, rowNo = true, pagination = true, lazy = false}) {
    const root = document.createElement("div");
    const state = {rows: [], total: 0, page: 1, size: pageSize, sort, dir, loading: true, error: null};
    const cols = rowNo ? [{key: "_no", label: "No", width: 64, sortable: false}, ...columns] : columns;
    // Fixed layout squeezes auto columns to 0 on narrow screens; reserve 200px each so the wrap scrolls instead.
    const minW = cols.reduce((n, c) => n + (c.width || 200), 0);
    root.innerHTML = html`<div class="p-table-wrap"><table class="p-table" style="min-width:${minW}px"><colgroup>${cols.map(c => html`<col${c.width ? raw(` style="width:${c.width}px"`) : ""}>`)}</colgroup><thead><tr>${cols.map(c => html`<th scope="col" class="${c.num ? "is-num" : c.center ? "is-center" : ""}">${c.sortable === false ? c.label : html`<button type="button" class="p-sort" data-key="${c.key}">${c.label}${icon("sort", "p-icon-16")}</button>`}</th>`)}</tr></thead><tbody></tbody></table></div>${pagination ? raw('<div class="p-pagination"></div>') : ""}`;
    const tbody = $("tbody", root), pag = $(".p-pagination", root);
    const cmp = (a, b) => {
        const x = a[state.sort], y = b[state.sort];
        const r = typeof x === "number" || typeof y === "number" ? (Number(x) || 0) - (Number(y) || 0) : String(x ?? "").localeCompare(String(y ?? ""), "id", {numeric: true});
        return state.dir === "asc" ? r : -r;
    };
    const cell = (c, row, i) => {
        const v = c.key === "_no" ? (state.page - 1) * state.size + i + 1 : c.render ? c.render(row, i) : row[c.key];
        const title = !c.render && c.key !== "_no" && v != null ? html` title="${v}"` : "";
        return html`<td class="${[c.num && "is-num", c.center && "is-center", c.strong && "is-strong"].filter(Boolean).join(" ")}"${title}>${v ?? "-"}</td>`;
    };
    function draw() {
        $$(".p-sort", root).forEach(b => {
            const on = b.dataset.key === state.sort;
            b.toggleAttribute("data-sort", on);
            b.closest("th").setAttribute("aria-sort", on ? (state.dir === "asc" ? "ascending" : "descending") : "none");
            b.querySelector("use").setAttribute("href", "/shared/icons.svg#i-" + (on ? (state.dir === "asc" ? "chevron-up" : "chevron-down") : "sort"));
        });
        const span = cols.length;
        if (state.loading) { tbody.innerHTML = Array.from({length: Math.min(state.size, 5)}, () => `<tr>${cols.map(() => '<td><span class="p-skeleton"></span></td>').join("")}</tr>`).join(""); tbody.parentElement.classList.remove("p-table-state"); }
        else if (state.error || !state.total) {
            tbody.innerHTML = `<tr class="p-table-state"><td colspan="${span}"></td></tr>`;
            tbody.querySelector("td").append(state.error ? errorState(state.error, load) : emptyState({title: emptyTitle || "Tidak ada data yang cocok", desc: emptyDesc}));
        } else {
            const rows = fetcher ? state.rows : [...state.rows].sort(state.sort ? cmp : () => 0).slice((state.page - 1) * state.size, state.page * state.size);
            tbody.innerHTML = rows.map((row, i) => `<tr>${cols.map(c => cell(c, row, i)).join("")}</tr>`).join("");
            rows.forEach((row, i) => columns.forEach((c, ci) => c.mount?.(tbody.rows[i].cells[ci + (rowNo ? 1 : 0)], row)));
        }
        if (!pag) return;
        const pages = Math.max(1, Math.ceil(state.total / state.size));
        const from = state.total ? (state.page - 1) * state.size + 1 : 0, to = Math.min(state.total, state.page * state.size);
        const nums = [];
        for (let p = 1; p <= pages; p++) if (p === 1 || p === pages || Math.abs(p - state.page) <= 1) nums.push(p); else if (nums.at(-1) !== "…") nums.push("…");
        pag.innerHTML = html`<div class="p-pagination-info">${sizes.length > 1 ? html`<div class="p-control p-select p-pagination-size"><select aria-label="Jumlah per halaman">${sizes.map(s => html`<option${s === state.size ? raw(" selected") : ""}>${s}</option>`)}</select></div>` : ""}<span>Menampilkan ${from}–${to} dari ${formatNumber(state.total)} data</span></div><div class="p-pages"><button type="button" class="p-page-nav" data-p="${state.page - 1}" aria-label="Halaman sebelumnya"${state.page <= 1 ? raw(" disabled") : ""}>${icon("chevron-left")}</button>${nums.map(p => p === "…" ? raw('<span class="p-page" aria-hidden="true">…</span>') : html`<button type="button" class="p-page" data-p="${p}"${p === state.page ? raw(' aria-current="page"') : ""}>${p}</button>`)}<button type="button" class="p-page-nav" data-p="${state.page + 1}" aria-label="Halaman berikutnya"${state.page >= pages ? raw(" disabled") : ""}>${icon("chevron-right")}</button></div>`;
    }
    async function load() {
        if (!fetcher) return draw();
        state.loading = true; state.error = null; draw();
        try {
            const r = await fetcher({page: state.page, size: state.size, sort: state.sort, dir: state.dir});
            state.rows = r.rows || []; state.total = r.total ?? state.rows.length;
        } catch (e) { state.error = e; state.rows = []; state.total = 0; }
        state.loading = false; draw();
    }
    root.addEventListener("click", e => {
        const s = e.target.closest(".p-sort");
        if (s) { state.dir = state.sort === s.dataset.key && state.dir === "desc" ? "asc" : "desc"; state.sort = s.dataset.key; state.page = 1; return load(); }
        const p = e.target.closest("[data-p]");
        if (p && !p.disabled) { state.page = Number(p.dataset.p); load(); }
    });
    root.addEventListener("change", e => { if (e.target.closest(".p-pagination-size")) { state.size = Number(e.target.value); state.page = 1; load(); } });
    root.setRows = rows => { state.rows = rows || []; state.total = state.rows.length; state.loading = false; state.error = null; state.page = Math.min(state.page, Math.max(1, Math.ceil(state.total / state.size))); draw(); };
    root.setLoading = () => { state.loading = true; draw(); };
    root.setError = err => { state.error = err; state.loading = false; state.total = 0; draw(); };
    root.reload = (resetPage = true) => { if (resetPage) state.page = 1; return load(); };
    root.state = state;
    draw();
    if (fetcher && !lazy) load();
    return root;
}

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
function toolbar(filters = [], actions = []) {
    const el = document.createElement("div");
    el.className = "p-toolbar";
    el.innerHTML = '<div class="p-toolbar-filters"></div>';
    $(".p-toolbar-filters", el).append(...filters.filter(Boolean));
    if (actions.length) { const a = document.createElement("div"); a.className = "p-toolbar-actions"; a.append(...actions.filter(Boolean)); el.append(a); }
    return el;
}
function metricCards(items) {
    const el = document.createElement("div");
    el.className = "p-metrics";
    el.innerHTML = items.map(m => html`<div class="p-metric"><div class="p-metric-top">${icon(m.icon, m.tone ? "is-" + m.tone : "")}<span>${m.label}</span></div><p class="p-metric-value">${m.value ?? raw('<span class="p-skeleton" style="width:70%"></span>')}</p>${m.note ? html`<p class="p-metric-note">${m.note}</p>` : ""}</div>`).join("");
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
function statusBadge(text, tone) { return html`<span class="p-badge p-badge-dot p-badge-${tone}">${text}</span>`; }

// Grafik garis Chart.js dengan token DS.
function cssVar(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
function lineChart(canvas, {labels, series, money = true}) {
    const fmt = v => money ? (Math.abs(v) >= 1e9 ? (v / 1e9).toLocaleString("id-ID", {maximumFractionDigits: 2}) + " M" : Math.abs(v) >= 1e6 ? (v / 1e6).toLocaleString("id-ID", {maximumFractionDigits: 1}) + " jt" : formatNumber(v)) : formatNumber(v);
    return new Chart(canvas, {
        type: "line",
        data: {labels, datasets: series.map(s => ({label: s.label, data: s.data, borderColor: cssVar(s.color), backgroundColor: cssVar(s.color), borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, tension: 0.25, hidden: s.hidden}))},
        options: {
            responsive: true, maintainAspectRatio: false, interaction: {mode: "index", intersect: false},
            plugins: {legend: {display: false}, tooltip: {callbacks: {label: c => `${c.dataset.label}: ${money ? formatRupiah(c.parsed.y) : formatNumber(c.parsed.y)}`}}},
            scales: {
                x: {grid: {display: false}, ticks: {color: cssVar("--pantau-text-tertiary"), font: {family: "Inter", size: 12}}},
                y: {beginAtZero: true, border: {display: false}, grid: {color: cssVar("--pantau-border-default")}, ticks: {color: cssVar("--pantau-text-tertiary"), font: {family: "Inter", size: 12}, callback: fmt}},
            },
        },
    });
}
function chartLegend(chart, series) {
    const el = document.createElement("div");
    el.className = "p-legend";
    el.innerHTML = series.map((s, i) => html`<button type="button" class="p-legend-item" style="--dot:var(${s.color})" aria-pressed="${String(!s.hidden)}" data-i="${i}">${s.label}</button>`).join("");
    el.addEventListener("click", e => {
        const b = e.target.closest("[data-i]"); if (!b) return;
        const ds = chart.data.datasets[b.dataset.i]; ds.hidden = !ds.hidden;
        b.setAttribute("aria-pressed", String(!ds.hidden)); chart.update();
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
    },
    async setYear(y) {
        const prev = this.year;
        this.year = Number(y);
        if (await this.route() === false) { this.year = prev; $(".p-topbar-year select").value = prev; return; }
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
        closeMenu();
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
        $$(".p-nav-group").forEach(g => { const has = !!g.querySelector('[aria-current="page"]'); g.classList.toggle("has-active", has); g.dataset.open = String(has); g.firstElementChild.setAttribute("aria-expanded", String(has)); });
        $(".p-app")?.classList.remove("is-nav-open");
        this.cleanup?.(); this.cleanup = null;
        const content = $("#pContent");
        content.innerHTML = "";
        const r = this.routes[path];
        document.title = `${r.title} | PANTAU${this.web === "admin" ? " Admin" : ""}`;
        try { const c = r.render(content, params); this.cleanup = typeof c === "function" ? c : null; } catch (e) { console.error(e); content.append(errorState(e, () => this.route())); }
        window.scrollTo(0, 0);
    },
    renderForbidden() {
        $("#pContent").replaceChildren(emptyState({title: "Tidak ada menu untuk akun ini", desc: "Akun Anda belum diberi hak Lihat di menu mana pun. Hubungi pengelola user PANTAU.", error: true}));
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
                return html`<div class="p-nav-group" data-open="false"><button type="button" class="p-nav-item${depth ? " is-sub" : ""}" data-depth="${depth}" aria-expanded="false" title="${it.label}">${depth ? "" : icon(it.icon)}<span>${it.label}</span>${icon("chevron-down", "p-nav-chevron")}</button><div class="p-nav-sub">${raw(kids)}</div></div>`;
            }
            return this.allowed(it.route) ? html`<a class="p-nav-item${depth ? " is-sub" : ""}" data-depth="${depth}" title="${it.label}" href="#/${it.route}" data-route="${it.route}">${depth ? "" : icon(it.icon)}<span>${it.label}</span></a>` : "";
        };
        const navHtml = this.nav.map(sec => {
            const items = sec.items.map(it => item(it, 0)).join("");
            return items ? html`${sec.label ? html`<p class="p-nav-section">${sec.label}</p>` : ""}${raw(items)}` : "";
        }).join("");
        document.body.innerHTML = html`<a class="p-sr" href="#pContent">Lewati ke konten</a><div class="p-app"><aside class="p-sidebar" id="pSidebar" aria-label="Menu utama"><div class="p-sidebar-brand"><img class="p-brand-full" src="/shared/brand/logo-full.svg" alt="Pantau${this.web === "admin" ? " Admin" : ""}" width="86" height="40"><img class="p-brand-mark" src="/shared/brand/logo-mark.svg" alt="Pantau${this.web === "admin" ? " Admin" : ""}" width="40" height="40"></div><nav>${raw(navHtml)}</nav></aside><div class="p-main"><header class="p-topbar"><button type="button" class="p-btn p-btn-tertiary p-topbar-toggle" aria-controls="pSidebar" aria-expanded="true">${icon("sidebar")}<span>Menu</span></button><p class="p-topbar-clock" data-clock></p><div class="p-control p-select p-topbar-year"><select aria-label="Tahun data">${(u.years?.length ? u.years : [this.year]).map(y => html`<option value="${y}">Tahun ${y}</option>`)}</select></div><span class="p-topbar-divider" aria-hidden="true"></span><button type="button" class="p-user" aria-haspopup="menu" aria-expanded="false"><span class="p-avatar" aria-hidden="true">${initials(u.nama || u.username)}</span><span class="p-user-text"><span class="p-user-name">${u.nama || u.username}</span><span class="p-user-role">${role}</span></span>${icon("chevron-down")}</button></header><main class="p-content" id="pContent" tabindex="-1"></main></div></div>`;
        const yearSel = $(".p-topbar-year select");
        yearSel.value = this.year;
        yearSel.addEventListener("change", () => this.setYear(yearSel.value));
        // Tombol Menu: desktop = sidebar ciut 68px/lebar (disimpan), layar sempit = laci.
        const app = $(".p-app"), toggle = $(".p-topbar-toggle"), narrow = () => matchMedia("(max-width: 1023px)").matches;
        const setCollapsed = c => { app.classList.toggle("is-nav-collapsed", c); localStorage.setItem("pantau.nav.collapsed", c ? "1" : ""); toggle.setAttribute("aria-expanded", String(!c)); };
        app.classList.toggle("is-nav-collapsed", localStorage.getItem("pantau.nav.collapsed") === "1");
        toggle.setAttribute("aria-expanded", String(narrow() ? false : !app.classList.contains("is-nav-collapsed")));
        toggle.addEventListener("click", () => {
            if (narrow()) toggle.setAttribute("aria-expanded", String(app.classList.toggle("is-nav-open")));
            else setCollapsed(!app.classList.contains("is-nav-collapsed"));
        });
        $$(".p-nav-group > .p-nav-item").forEach(b => b.addEventListener("click", () => {
            const g = b.parentElement;
            if (!narrow() && app.classList.contains("is-nav-collapsed")) { setCollapsed(false); g.dataset.open = "true"; b.setAttribute("aria-expanded", "true"); return; }
            const open = g.dataset.open !== "true";
            g.dataset.open = String(open); b.setAttribute("aria-expanded", String(open));
        }));
        $(".p-user").addEventListener("click", e => openMenu(e.currentTarget, [
            {label: "Ganti kata sandi", onClick: () => this.changePasswordModal()},
            this.web === "pantau" && Session.internal && Object.keys(u.hak || {}).some(m => Session.canEdit(m)) ? {label: "Buka admin-pantau", onClick: () => { location.href = APP_URL.admin; }} : null,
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
        document.title = "Masuk | PANTAU" + (this.web === "admin" ? " Admin" : "");
        document.body.innerHTML = html`<main class="p-login"><div class="p-login-card"><img src="/shared/brand/logo-full.svg" alt="Pantau" width="86" height="40">${inner}</div></main>`;
    },
    showLogin(notice) {
        clearInterval(Session.timer); Session.user = null; this.leaveGuard = null;
        this.loginShell(html`<div><h1>Masuk${this.web === "admin" ? " ke admin-pantau" : ""}</h1><p class="p-login-desc">${this.web === "admin" ? "Khusus akun internal yang mengelola data. Gunakan nama pengguna dan kata sandi akun Anda." : "Gunakan nama pengguna dan kata sandi akun Anda. Akun BU memakai Kode BU 8 digit."}</p></div>${notice ? html`<p class="p-alert p-alert-warning" role="status">${notice}</p>` : ""}<form novalidate><div class="p-field"><label class="p-label" for="lgUser">Nama pengguna</label><div class="p-control"><input id="lgUser" name="username" autocomplete="username" required autocapitalize="off" spellcheck="false"></div></div><div class="p-field" id="lgPassField"><label class="p-label" for="lgPass">Kata sandi</label><div class="p-control"><input id="lgPass" name="password" type="password" autocomplete="current-password" required><button type="button" class="p-search-clear" aria-label="Tampilkan kata sandi" aria-pressed="false">${icon("eye")}</button></div><p class="p-hint" id="lgError" role="alert" hidden></p></div><button type="submit" class="p-btn p-btn-primary p-btn-lg p-btn-block">Masuk</button></form>`);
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
        this.loginShell(html`<div><h1>Ganti kata sandi</h1><p class="p-login-desc">Kata sandi awal harus diganti sebelum Anda melanjutkan.</p></div>${passwordForm(true)}`);
        bindPasswordForm($("form"), async () => {
            Session.user = await api("/api/auth/me");
            toast("Kata sandi berhasil diganti.");
            this.start();
        });
    },
    changePasswordModal() {
        const m = openModal({title: "Ganti kata sandi", body: passwordForm(false), footer: []});
        bindPasswordForm($("form", m.body), () => { m.close(); toast("Kata sandi berhasil diganti."); }, m.close);
    },
    fatal(e) {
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
    return html`<form novalidate>${pw("pwOld", first ? "Kata sandi awal" : "Kata sandi lama", "current-password")}${pw("pwNew", "Kata sandi baru", "new-password")}${pw("pwNew2", "Ulangi kata sandi baru", "new-password")}<div class="p-modal-actions" style="display:flex;gap:12px;justify-content:flex-end">${first ? "" : raw('<button type="button" class="p-btn p-btn-secondary" data-cancel>Batal</button>')}<button type="submit" class="p-btn p-btn-primary${first ? " p-btn-lg p-btn-block" : ""}">Simpan kata sandi</button></div></form>`;
}
function bindPasswordForm(form, onDone, onCancel) {
    $$(".p-field", form).forEach(bindEye);
    $("[data-cancel]", form)?.addEventListener("click", onCancel);
    const setErr = (id, msg) => { const f = $(`#${id}F`, form); f.classList.toggle("p-field-error", !!msg); const h = $(".p-hint", f); h.hidden = !msg; h.textContent = msg || ""; };
    form.addEventListener("submit", async e => {
        e.preventDefault();
        const o = $("#pwOld", form).value, n = $("#pwNew", form).value, n2 = $("#pwNew2", form).value;
        ["pwOld", "pwNew", "pwNew2"].forEach(id => setErr(id, ""));
        if (!o) return setErr("pwOld", "Isi kata sandi saat ini.");
        if (n.length < 8) return setErr("pwNew", "Kata sandi baru minimal 8 karakter.");
        if (n === o) return setErr("pwNew", "Kata sandi baru harus berbeda dari kata sandi saat ini.");
        if (n !== n2) return setErr("pwNew2", "Kata sandi baru tidak sama.");
        const btn = $("button[type=submit]", form); btn.disabled = true;
        try { await api("/api/auth/password", {method: "POST", body: {old: o, new: n}}); await onDone(); }
        catch (ex) { setErr(ex.status === 401 || /lama|awal|sesuai/i.test(ex.message) ? "pwOld" : "pwNew", ex.message); }
        finally { btn.disabled = false; }
    });
    $("#pwOld", form).focus();
}

// Filter periode di Page head: Dari bulan s.d. bulan (nama bulan saja; tahun dari Top bar).
function periodFilter({months, from, to, onChange}) {
    const wrap = document.createElement("div");
    wrap.className = "p-page-actions";
    const list = months?.length ? months : MONTHS;
    const a = selectField({label: "Dari bulan", options: list, value: from});
    const b = selectField({label: "s.d. bulan", options: list, value: to});
    const sa = $("select", a), sb = $("select", b);
    const fire = which => {
        if (list.indexOf(sa.value) > list.indexOf(sb.value)) (which === "a" ? sb : sa).value = which === "a" ? sa.value : sb.value;
        onChange(sa.value, sb.value);
    };
    sa.addEventListener("change", () => fire("a")); sb.addEventListener("change", () => fire("b"));
    wrap.append(a, b);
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
