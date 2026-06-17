/**
 * Mailbox Client Logic
 * Handles Import, Documents, Contacts, and Drawer interactions.
 */

// CSRF Token helper
function getCsrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute('content') : '';
}

// Global State
const state = {
    invoice: null,
    contact: null,
    context: null,
    row: null,
    validation: null,
    prefs: null,
    createContactUrl: null,
    assignContactUrl: null,
    contactUpdateUrl: null,
    manual: {
        pdfFile: null,
        pdfUrl: null,
        pdfName: '',
        contact: null,
        contactId: null,
    },
    dirty: {
        header: {},
        items: {},
        contact: {},
    },
};

// Localization Helpers
const formatText = (template, params = {}) => {
    if (typeof template !== 'string' || !template) {
        return template;
    }
    return template.replace(/\{(\w+)\}/g, (_, key) => (
        Object.prototype.hasOwnProperty.call(params, key) ? params[key] : `{${key}}`
    ));
};

// Helper: Format Invoice ID
function formatInvoiceIdValue(value) {
    if (value === null || value === undefined || value === '') return '-';
    const num = Number(value);
    if (Number.isFinite(num)) {
        return String(Math.trunc(num)).padStart(4, '0');
    }
    const text = String(value).trim();
    return text ? text.padStart(4, '0') : '-';
}

// Helper: Normalize Date
function normalizeDateString(value) {
    if (value === null || value === undefined) return '';
    if (value instanceof Date) {
        const yyyy = String(value.getFullYear()).padStart(4, '0');
        const mm = String(value.getMonth() + 1).padStart(2, '0');
        const dd = String(value.getDate()).padStart(2, '0');
        return `${dd}/${mm}/${yyyy}`;
    }
    const raw = String(value).trim();
    if (!raw) return '';
    if (raw === '__/__/____' || /^_+\/_+\/_+$/.test(raw)) return '';
    if (/^\d{2}\/\d{2}\/\d{4}$/.test(raw)) return raw;
    const isoMatch = raw.match(/^(\d{4})[-\/\.](\d{2})[-\/\.](\d{2})/);
    if (isoMatch) return `${isoMatch[3]}/${isoMatch[2]}/${isoMatch[1]}`;
    return raw;
}



// Drawer Performance Metrics
const drawerPerf = (() => {
    const getUrl = () => window.PERF_METRICS_URL;
    if (typeof window === 'undefined') {
        return { opened() { }, hydrated() { }, pdfVisible() { }, cancel() { }, prefetchRows() { }, observeRow() { } };
    }
    const marks = new Map();
    let meta = null;
    let flushTimer = null;
    const prefetchedRows = new Set(); // Track which rows have been prefetched

    function sendPayload(payload) {
        const url = getUrl();
        if (!url) return;
        const body = JSON.stringify({ metrics: [payload] });
        if (navigator.sendBeacon) { navigator.sendBeacon(url, body); return; }
        fetch(url, { method: 'POST', body, headers: { 'Content-Type': 'application/json' }, keepalive: true }).catch(() => { });
    }

    /* Optimized Prefetch Implementation */
    return {
        opened(details) { meta = details; },
        hydrated() { },
        pdfVisible() { },
        cancel() { meta = null; },
        prefetchRows(rows) {
            // OPTIMIZATION: Only prefetch the first 2-3 visible rows to reduce initial load
            // This reduces ~500KB-2MB of unnecessary transfers on page load
            if (!rows || rows.length === 0) return;

            const visibleRows = rows.slice(0, 3); // Only prefetch first 3 rows
            visibleRows.forEach(row => {
                if (!row || !row.id) return;

                const rowKey = `${row.id}`;
                if (prefetchedRows.has(rowKey)) return; // Skip if already prefetched

                prefetchedRows.add(rowKey);

                // Only prefetch form.json, NOT PDFs (they're too large)
                const formUrl = `/mailbox/${window.MAILBOX_ID || 'unknown'}/documentos/${row.id}/form.json`;
                fetch(formUrl, {
                    method: 'GET',
                    cache: 'force-cache',
                    priority: 'low' // Use low priority to not interfere with critical resources
                }).catch(() => {
                    // Silently fail prefetch errors
                    prefetchedRows.delete(rowKey);
                });
            });
        },
        observeRow(el) {
            // Simplified implementation - just track the element
            // Could implement IntersectionObserver here for more advanced prefetching
        }
    };
})();

// Manual State & Helpers
function resetManualState() {
    if (!state || !state.manual) return;
    if (state.manual.pdfUrl) {
        try { URL.revokeObjectURL(state.manual.pdfUrl); } catch (e) { }
    }
    state.manual = { pdfFile: null, pdfUrl: null, pdfName: '', contact: null, contactId: null };
}

function resetDirty(configureSaveButton) {
    state.dirty = { header: {}, items: {}, contact: {} };
    if (typeof configureSaveButton === 'function') {
        configureSaveButton();
    }
}

// --- OPTIMISTIC TABLE ---
class OptimisticTable {
    constructor(tableSelector, emptySelector, options = {}) {
        this.table = document.querySelector(tableSelector);
        this.emptyMsg = document.querySelector(emptySelector);
        this.tbody = this.table ? this.table.querySelector('tbody') : null;
        this.options = options;
        this.idAttr = options.idAttribute || 'data-id';
    }

    getRow(id) {
        if (!this.tbody) return null;
        return this.tbody.querySelector(`tr[${this.idAttr}="${id}"]`);
    }

    removeRow(id) {
        const row = this.getRow(id);
        if (row) {
            row.remove();
            this.checkEmpty();
        }
    }

    prependRow(rowHtml) {
        if (!this.tbody) return;
        if (typeof rowHtml === 'string') {
            this.tbody.insertAdjacentHTML('afterbegin', rowHtml);
        } else if (rowHtml instanceof HTMLElement) {
            this.tbody.insertBefore(rowHtml, this.tbody.firstChild);
        }
        this.checkEmpty();
    }

    checkEmpty() {
        if (!this.tbody) return;
        const count = this.tbody.querySelectorAll('tr').length;
        if (count === 0) {
            if (this.table) this.table.style.display = 'none';
            if (this.emptyMsg) {
                this.emptyMsg.removeAttribute('hidden');
                this.emptyMsg.style.display = '';
            }
        } else {
            if (this.table) this.table.style.display = '';
            if (this.emptyMsg) {
                this.emptyMsg.setAttribute('hidden', '');
                this.emptyMsg.style.display = 'none';
            }
        }
        return count === 0;
    }
}

window.OptimisticTable = OptimisticTable;

// --- ICONS & CONSTANTS ---
const ACTION_ICONS = {
    edit: '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"></path><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"></path></svg>',
    delete: '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"></polyline><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path><line x1="10" y1="11" x2="10" y2="17"></line><line x1="14" y1="11" x2="14" y2="17"></line></svg>',
    archive: '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="21 8 21 21 3 21 3 8"></polyline><rect x="1" y="3" width="22" height="5"></rect><line x1="10" y1="12" x2="14" y2="12"></line></svg>',
    reprocess: '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M23 4v6h-6"></path><path d="M1 20v-6h6"></path><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"></path></svg>',
    restore: '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="15 14 20 9 25 14"></polyline><path d="M4 20v-7a4 4 0 0 1 4-4h12"></path></svg>'
};

// --- DOCUMENTS MANAGER ---
class DocumentsManager {
    constructor(mailboxId, tableSelector, emptySelector, options = {}) {
        this.mailboxId = mailboxId;
        this.table = new OptimisticTable(tableSelector, emptySelector, { idAttribute: 'data-invoice-id' });
        this.onShowInvoice = options.onShowInvoice || (() => { });
        this.labels = options.labels || window.ACTION_LABELS || {};
        this.icons = window.ACTION_ICONS || ACTION_ICONS;
        this.setupDelegation();
    }

    setupDelegation() {
        if (!this.table.table) return;
        this.table.table.addEventListener('click', (e) => this.handleClick(e));
    }

    async handleClick(e) {
        const btn = e.target.closest('button[data-action]');
        if (btn) {
            e.stopPropagation();
            const action = btn.dataset.action;
            const id = btn.dataset.invoiceId;
            if (!id) return;

            if (action === 'edit') {
                const row = btn.closest('tr.doc-row');
                if (row) this.onShowInvoice(row);
                return;
            }
            if (action === 'delete') await this.handleDelete(id);
            if (action === 'archive') await this.handleArchive(id);
            if (action === 'reprocess') await this.handleReprocess(id);
        } else {
            const row = e.target.closest('tr.doc-row');
            if (row) {
                this.onShowInvoice(row);
            }
        }
    }

    buildButton(cls, iconKey, title, action, row) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = cls;
        btn.setAttribute('data-action', action);
        btn.setAttribute('data-invoice-number', row?.invoice_number || '');
        if (row?.id != null) {
            btn.setAttribute('data-invoice-id', row.id);
        }
        btn.setAttribute('data-doc-name', row?.doc_name || '');
        btn.setAttribute('title', this.labels[iconKey] || title);
        btn.setAttribute('aria-label', title);
        btn.innerHTML = this.icons[iconKey] || '';
        return btn;
    }

    buildRow(row) {
        const tr = document.createElement('tr');
        tr.className = 'doc-row';
        tr.style.cursor = 'pointer';
        tr.setAttribute('data-invoice-number', row?.invoice_number || '');
        tr.setAttribute('data-invoice-id', (row?.id == null ? '' : row.id));
        const idUserVal = (row?.id_user == null ? '' : row.id_user);
        if (idUserVal !== '') {
            tr.setAttribute('data-invoice-id-user', String(idUserVal));
        }
        tr.setAttribute('data-doc-name', row?.doc_name || '');

        // ID Cell
        const idCell = document.createElement('td');
        idCell.className = 'col-id';
        const idVal = (row?.id_user === null || row?.id_user === undefined) ? row?.id : row?.id_user;
        idCell.textContent = formatInvoiceIdValue(idVal);
        tr.appendChild(idCell);

        // Doc Name
        const docCell = document.createElement('td');
        const docLabel = document.createElement('span');
        docLabel.className = 'doc-label';
        docLabel.textContent = row?.doc_name || '-';
        docCell.appendChild(docLabel);
        tr.appendChild(docCell);

        // Issue Date
        const issueCell = document.createElement('td');
        issueCell.textContent = normalizeDateString(row?.issue_date) || '-';
        tr.appendChild(issueCell);

        // Due Date
        const dueCell = document.createElement('td');
        dueCell.textContent = normalizeDateString(row?.due_date) || '-';
        tr.appendChild(dueCell);


        // Contact
        const contactCell = document.createElement('td');
        const contactDiv = document.createElement('div');
        const contact = row?.contact || {};
        contactDiv.textContent = contact.name || row?.contact_name || '-';
        contactCell.appendChild(contactDiv);
        tr.appendChild(contactCell);

        // Gross Worth
        const grossCell = document.createElement('td');
        const grossVal = row?.gross_worth;
        grossCell.textContent = (grossVal === null || grossVal === undefined) ? '-' : grossVal;
        tr.appendChild(grossCell);

        // Actions
        const actionsCell = document.createElement('td');
        actionsCell.className = 'actions-cell';
        const stack = document.createElement('div');
        stack.className = 'actions-stack';
        actionsCell.appendChild(stack);

        stack.appendChild(this.buildButton('action-btn action-edit', 'edit', this.labels.edit || 'Editar', 'edit', row));
        stack.appendChild(this.buildButton('action-btn action-delete', 'delete', this.labels.delete || 'Eliminar', 'delete', row));
        // Reprocess button
        stack.appendChild(this.buildButton('action-btn action-reprocess', 'reprocess', this.labels.reprocess || 'Reprocesar', 'reprocess', row));

        tr.appendChild(actionsCell);

        // Wiring for prefetch
        if (window.drawerPerf && window.drawerPerf.observeRow) window.drawerPerf.observeRow(tr);

        return tr;
    }

    appendRows(rows) {
        if (!this.table.tbody || !rows) return;
        rows.forEach((row) => {
            if (!row) return;
            this.table.tbody.appendChild(this.buildRow(row));
        });
        if (window.drawerPerf && window.drawerPerf.prefetchRows) {
            window.drawerPerf.prefetchRows(rows);
        }
        this.table.checkEmpty();
    }

    render(rows, options = {}) {
        if (!this.table.tbody) return;
        this.table.tbody.innerHTML = '';
        this.appendRows(rows);

        const highlightId = options.highlightId ? String(options.highlightId) : null;
        if (highlightId) {
            const tr = this.table.getRow(highlightId);
            if (tr) {
                tr.classList.add('row-recent');
                setTimeout(() => tr.classList.remove('row-recent'), 3500);
            }
        }
    }

    prepend(row) {
        if (!this.table.tbody || !row) return;
        this.table.prependRow(this.buildRow(row));
    }

    async handleDelete(id) {
        if (!confirm(this.labels.delete_confirm || "Are you sure you want to delete this document?")) return;
        const originalRow = this.table.getRow(id);
        const originalHtml = originalRow ? originalRow.outerHTML : null;
        this.table.removeRow(id);
        try {
            const resp = await fetch(`/mailbox/${this.mailboxId}/documentos/${id}`, {
                method: 'DELETE',
                headers: {
                    'X-Requested-With': 'XMLHttpRequest',
                    'X-CSRF-Token': getCsrfToken()
                }
            });
            if (!resp.ok) throw new Error('Delete failed');
        } catch (err) {
            console.error(err);
            alert('Error deleting document: ' + err.message);
            if (originalHtml) window.location.reload();
        }
    }

    async handleArchive(id) {
        // Placeholder - Archive route not found for documents
        console.warn('Archive not implemented for documents');
    }

    async handleReprocess(id) {
        if (!confirm(this.labels.reprocess_confirm || "Reprocess this document?")) return;
        const row = this.table.getRow(id);
        if (row) row.style.opacity = '0.5';

        try {
            const resp = await fetch(`/mailbox/${this.mailboxId}/documentos/${id}/reprocesar`, {
                method: 'POST',
                headers: {
                    'X-Requested-With': 'XMLHttpRequest',
                    'X-CSRF-Token': getCsrfToken()
                }
            });
            const data = await resp.json();
            if (!resp.ok || !data.ok) throw new Error(data.error || 'Reprocess failed');

            if (data.invoice && row) {
                const newRow = this.buildRow(data.invoice);
                row.replaceWith(newRow);
            } else if (row) {
                // If no invoice returned, maybe it was removed?
                // Or successful but no data. Restore opacity.
                row.style.opacity = '';
            }
        } catch (err) {
            console.error(err);
            alert('Error reprocessing: ' + err.message);
            if (row) row.style.opacity = '';
        }
    }
}

// Export functionality for global use
window.mailboxState = state;
window.drawerPerf = drawerPerf;
window.resetManualState = resetManualState;
window.resetDirty = resetDirty;
window.ACTION_ICONS = ACTION_ICONS;
window.DocumentsManager = DocumentsManager;
window.normalizeDateString = normalizeDateString;
window.formatInvoiceIdValue = formatInvoiceIdValue;
