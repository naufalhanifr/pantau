// Data PPU BU dari /api/data (per BU per bulan, sudah dibatasi lingkup akun di server) dan PPU PN per bulan. Cache per tahun.
const BuData = {
    cache: {},
    async load(year = App.year) {
        if (!this.cache[year]) this.cache[year] = api("/api/data", {query: {tahun: year}}).then(r => (r.data || []).map(row => ({...row, month: Number(row.month), tagihan: Number(row.tagihan) || 0, bayar: Number(row.bayar) || 0})))
            .catch(e => { delete this.cache[year]; throw e; });
        return this.cache[year];
    },
    months(rows) { return [...new Set(rows.map(r => r.month))].sort((a, b) => a - b).map(m => MONTHS[m - 1]); },
    // Rentang bawaan: bulan awal s.d. bulan akhir yang ada datanya.
    defaultRange(rows) { const m = this.months(rows); return m.length ? [m[0], m.at(-1)] : [MONTHS[0], MONTHS[new Date().getMonth()]]; },
    // Per BU pada rentang: tagihan dan sisa = posisi bulan akhir, pembayaran = jumlah dari bulan awal s.d. akhir (aturan lama tetap).
    aggregate(rows, from, to) {
        const start = MONTHS.indexOf(from) + 1, end = MONTHS.indexOf(to) + 1;
        const map = new Map();
        rows.forEach(r => {
            if (r.month < start || r.month > end) return;
            const a = map.get(r.kode_bu) || {kode_bu: r.kode_bu, nama_bu: r.nama_bu, tagihan: 0, bayar: 0, sisa: 0};
            a.bayar += r.bayar;
            if (r.month === end) { a.tagihan = r.tagihan; a.sisa = Math.max(0, r.tagihan - r.bayar); a.nama_bu = r.nama_bu; }
            map.set(r.kode_bu, a);
        });
        return [...map.values()];
    },
    // Total per bulan untuk grafik tren (dan tabel per bulan akun BU).
    perMonth(rows, from, to, kode) {
        const start = MONTHS.indexOf(from) + 1, end = MONTHS.indexOf(to) + 1, out = [];
        for (let m = start; m <= end; m++) {
            const list = rows.filter(r => r.month === m && (!kode || r.kode_bu === kode));
            const tagihan = list.reduce((s, r) => s + r.tagihan, 0), bayar = list.reduce((s, r) => s + r.bayar, 0);
            out.push({month: m, bulan: MONTHS[m - 1], has: list.length > 0, tagihan, bayar, sisa: Math.max(0, tagihan - bayar)});
        }
        return out;
    },
};
const PnData = {
    cache: {},
    async satker(bulan = "", year = App.year) {
        const key = `${year}|${bulan}`;
        if (!this.cache[key]) this.cache[key] = api("/api/ppu-pn/satker", {query: {tahun: year, bulan}}).catch(e => { delete this.cache[key]; throw e; });
        return this.cache[key];
    },
    skpdRows(data) {
        const map = new Map();
        (data.rows || []).forEach(r => {
            const a = map.get(r.skpd) || {skpd: r.skpd, satker: 0, peserta: 0, tunggakan: 0, daftar: []};
            a.satker++; a.peserta += Number(r.peserta) || 0; a.tunggakan += Number(r.tunggakan) || 0; a.daftar.push(r.satker);
            map.set(r.skpd, a);
        });
        return [...map.values()].map(a => ({...a, daftar_satker: a.daftar.join(", ")}));
    },
};
// Periode halaman dibagi antarmenu selama tahun sama (Dari bulan s.d. bulan).
const Period = {
    state: {},
    get(key, months, fallback) {
        const s = this.state[key];
        if (s && s.year === App.year && months.includes(s.from) && months.includes(s.to)) return [s.from, s.to];
        return fallback;
    },
    set(key, from, to) { this.state[key] = {year: App.year, from, to}; },
};
