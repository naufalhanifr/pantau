// Spreadsheet (Tabulator): seleksi rentang, salin/tempel ala Excel, edit dengan klik dua kali.
const SPREADSHEET_OPTIONS = {
    layout: "fitColumns",
    renderVertical: "virtual",
    selectableRange: 1,
    selectableRangeColumns: true,
    selectableRangeRows: true,
    selectableRangeClearCells: true,
    // Jangan fokus otomatis ke sel pertama setelah data dimuat: fokus itu menggulir halaman ke tabel.
    selectableRangeAutoFocus: false,
    editTriggerEvent: "dblclick",
    clipboard: true,
    clipboardCopyStyled: false,
    clipboardCopyConfig: {rowHeaders: false, columnHeaders: false},
    clipboardCopyRowRange: "range",
    clipboardPasteParser: "range",
    clipboardPasteAction: "range",
    rowHeader: {resizable: false, frozen: true, width: 56, hozAlign: "center", formatter: "rownum", editor: false, headerSort: false},
    columnDefaults: {headerSort: false, resizable: "header", editor: "input", minWidth: 90},
    placeholder: "Belum ada baris.",
};

// Terima angka maupun teks seperti "Rp 1.234.567" (sama dengan parser backend). Teks yang bukan angka dikembalikan
// apa adanya: grid menandainya dan server menolaknya, supaya salah ketik tidak tersimpan sebagai 0.
function parseAmount(value) {
    if (value === null || value === undefined || value === "") return 0;
    if (typeof value === "number") return Math.round(value);
    let text = String(value).replace(/Rp/gi, "").replace(/\s/g, "");
    if (text.includes(".") && text.includes(",")) {
        // Pemisah yang muncul terakhir adalah desimal; yang lain pemisah ribuan.
        const decimal = text.lastIndexOf(",") > text.lastIndexOf(".") ? "," : ".";
        text = text.replaceAll(decimal === "," ? "." : ",", "").replace(decimal, ".");
    } else text = text.replace(/[.,]/g, "");
    const number = Number(text);
    return Number.isFinite(number) ? Math.round(number) : value;
}

// Kolom angka: tampil format Indonesia, isi tempelan "1.234.567" otomatis jadi angka.
function numberColumn(title, field, extra = {}) {
    return {
        title, field, hozAlign: "right", headerHozAlign: "right",
        mutator: value => parseAmount(value),
        formatter: cell => {
            const value = cell.getValue();
            cell.getElement().classList.toggle("ws-cell-invalid", typeof value !== "number" || value < 0);
            return typeof value === "number" ? formatNumber(value) : escapeHtml(value);
        },
        ...extra,
    };
}

function createSpreadsheet(element, columns, data, options = {}) {
    element.classList.add("a-grid");
    const table = new Tabulator(element, {...SPREADSHEET_OPTIONS, columns, data, ...options});
    // Tabulator selalu memilih sel pertama setelah data dimuat; sembunyikan sampai pengguna benar-benar memilih sel.
    markSpreadsheetIdle(table);
    table.on("dataProcessed", () => markSpreadsheetIdle(table));
    table.on("cellEditing", () => table.element.classList.remove("spreadsheet-idle"));
    ["pointerdown", "keydown"].forEach(type => table.element.addEventListener(type, () => table.element.classList.remove("spreadsheet-idle"), true));
    return table;
}
function markSpreadsheetIdle(table) { table.element.classList.add("spreadsheet-idle"); }
function hasSpreadsheetSelection(table) { return !table.element.classList.contains("spreadsheet-idle"); }
