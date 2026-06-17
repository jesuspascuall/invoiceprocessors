/**
 * Export Tab Module - Lazy loaded for Export functionality
 * Handles export customization modal, column management, and preview
 */
(function (window) {
  'use strict';

  // Export initialization function
  function initExportTab(context) {
    // Check if already initialized
    if (window.__EXPORT_TAB_INITIALIZED__) {
      return;
    }
    window.__EXPORT_TAB_INITIALIZED__ = true;

    // Extract context variables
    const MAILBOX_ID = context.MAILBOX_ID;
    const EXPORT_PREFS_URL = context.EXPORT_PREFS_URL;
    const EXPORT_PREVIEW_URL = context.EXPORT_PREVIEW_URL;
    const REQUIRED_FIELDS = context.REQUIRED_FIELDS;
    const FIELD_LABELS = context.FIELD_LABELS;
    const tExport = context.tExport;
    const tCommon = context.tCommon;
    const tTable = context.tTable;
    const boolLabel = context.boolLabel;

    // Original export tab code starts here
    const exportCustomizeButton = document.getElementById('btn-export-customize');
    const exportCustomizeModal = document.getElementById('export-customize-modal');
    if (exportCustomizeButton && exportCustomizeModal) {
      const modalDialog = exportCustomizeModal.querySelector('.export-modal');
      if (modalDialog && !modalDialog.hasAttribute('tabindex')) {
        modalDialog.setAttribute('tabindex', '-1');
      }
      const modalBody = document.getElementById('export-modal-body');
      const statusEl = document.getElementById('export-modal-status');
      const statusText = document.getElementById('export-modal-status-text');
      const errorBox = document.getElementById('export-modal-error');
      const errorText = document.getElementById('export-modal-error-text');
      const retryBtn = document.getElementById('export-modal-retry');
      const emptyBox = document.getElementById('export-modal-empty');
      const emptyRetryBtn = document.getElementById('export-modal-empty-retry');
      const tableWrap = document.getElementById('export-table-wrap');
      const groupHeadRow = document.getElementById('export-columns-group-head');
      const headRow = document.getElementById('export-columns-head');
      const body = document.getElementById('export-columns-body');
      const columnPicker = document.getElementById('export-column-picker');
      const toast = document.getElementById('export-customize-toast');
      const closeBtn = document.getElementById('export-customize-close');
      const cancelBtn = document.getElementById('export-customize-cancel');
      const resetBtn = document.getElementById('export-customize-reset');
      const saveBtn = document.getElementById('export-customize-save');
      const feedbackEl = document.getElementById('export-modal-feedback');
      const ghost = document.getElementById('export-column-ghost');
      const addColumnsBtn = document.getElementById('export-add-columns');
      const repeatToggle = document.getElementById('export-repeat-toggle');
      if (addColumnsBtn) {
        addColumnsBtn.disabled = true;
      }

      const storageKey = `export-customize::${MAILBOX_ID || 'default'}`;
      const saveChangesLabel = tExport('save_changes', 'Save changes');
      const defaultSaveLabel = saveBtn ? saveBtn.textContent.trim() || saveChangesLabel : saveChangesLabel;

      const baseRequired = new Set();
      Object.values(REQUIRED_FIELDS || {}).forEach((arr) => {
        (arr || []).forEach((field) => baseRequired.add(field));
      });
      const GROUP_INVOICES = 'invoices';
      const GROUP_ITEMS = 'invoice_items';

      const state = {
        ready: false,
        loading: false,
        columns: [],
        baseOrder: [],
        defaultOrder: [],
        columnOrder: [],
        baseHidden: [],
        hidden: [],
        groups: {},
        columnGroups: {},
        groupLabels: {},
        groupColors: {},
        baseRows: [],
        rows: [],
        labels: {},
        baseLabels: {},
        displayLabels: {},
        savedOrder: [],
        savedHidden: [],
        savedLabels: {},
        required: baseRequired,
        dirty: false,
        serverOrder: [],
        serverUpdatedAt: null,
        repeatInvoiceData: true,
        baseRepeatInvoiceData: true,
        savedRepeatInvoiceData: true,
        showInvoiceItemsGroup: true,
      };

      let dragField = null;
      let toastTimer = null;
      let previousOverflow = '';
      let isSaving = false;
      let columnPickerAnchor = null;
      let columnPickerOutsideHandler = null;

      function updateRepeatToggle() {
        if (repeatToggle) {
          repeatToggle.checked = !!state.repeatInvoiceData;
        }
      }

      function getPreviewRows() {
        const sourceRows = Array.isArray(state.baseRows) ? state.baseRows : Array.isArray(state.rows) ? state.rows : [];
        if (!sourceRows.length) {
          return [];
        }
        let invoiceFieldList = (state.groups && state.groups[GROUP_INVOICES]) || [];
        if (!invoiceFieldList.length) {
          invoiceFieldList = Object.keys(state.columnGroups || {}).filter((field) => (state.columnGroups[field] || GROUP_INVOICES) !== GROUP_ITEMS);
        }
        const isEmptyValue = (val) => val === undefined || val === null || val === '';
        const combined = [];
        let currentInvoiceSignature = null;
        let currentInvoice = {};
        let invoiceRowIndex = 0;
        sourceRows.forEach((row) => {
          const entry = Object.assign({}, row);
          const invoiceValues = invoiceFieldList.map((field) => entry[field]);
          const hasInvoiceValues = invoiceValues.some((val) => !isEmptyValue(val));
          if (hasInvoiceValues) {
            const signature = JSON.stringify(invoiceValues);
            if (signature !== currentInvoiceSignature) {
              currentInvoiceSignature = signature;
              currentInvoice = {};
              invoiceFieldList.forEach((field, idx) => {
                currentInvoice[field] = invoiceValues[idx];
              });
              invoiceRowIndex = 0;
            }
          }
          if (state.repeatInvoiceData && Object.keys(currentInvoice).length) {
            invoiceFieldList.forEach((field) => {
              const val = entry[field];
              if (isEmptyValue(val) && currentInvoice[field] !== undefined) {
                entry[field] = currentInvoice[field];
              }
            });
          } else if (currentInvoiceSignature !== null && invoiceRowIndex > 0) {
            invoiceFieldList.forEach((field) => {
              if (field in entry) {
                entry[field] = '';
              }
            });
          }
          combined.push(entry);
          if (currentInvoiceSignature !== null) {
            invoiceRowIndex += 1;
          }
        });
        return combined;
      }

      exportCustomizeButton.addEventListener('click', () => {
        openModal();
      });
      closeBtn?.addEventListener('click', () => {
        if (state.ready) {
          restoreFromSaved();
        }
        closeModal();
      });
      cancelBtn?.addEventListener('click', () => {
        if (state.ready) {
          restoreFromSaved();
        }
        closeModal();
      });
      exportCustomizeModal.addEventListener('click', (ev) => {
        if (ev.target === exportCustomizeModal) {
          if (state.ready) {
            restoreFromSaved();
          }
          closeModal();
        }
      });
      resetBtn?.addEventListener('click', () => {
        if (state.ready) {
          resetToDefault();
        }
      });
      addColumnsBtn?.addEventListener('click', (ev) => {
        ev.preventDefault();
        openColumnPicker(addColumnsBtn);
      });
      repeatToggle?.addEventListener('change', () => {
        state.repeatInvoiceData = !!repeatToggle.checked;
        renderTable(true);
        markDirty();
      });
      saveBtn?.addEventListener('click', async () => {
        if (state.ready) {
          await handleSave();
        }
      });
      retryBtn?.addEventListener('click', () => loadPreview(true));
      emptyRetryBtn?.addEventListener('click', () => loadPreview(true));

      function handleKeydown(ev) {
        if (ev.key === 'Escape') {
          if (columnPicker && columnPicker.classList.contains('show')) {
            ev.preventDefault();
            closeColumnPicker();
            return;
          }
          ev.preventDefault();
          if (state.ready) {
            restoreFromSaved();
          }
          closeModal();
        }
      }

      function openModal() {
        if (exportCustomizeModal.classList.contains('show')) {
          return;
        }
        exportCustomizeModal.classList.add('show');
        exportCustomizeModal.setAttribute('aria-hidden', 'false');
        previousOverflow = document.body.style.overflow;
        document.body.style.overflow = 'hidden';
        // Hide sidebar and toggle button when modal opens
        const sidebar = document.getElementById('appSidebar');
        const sidebarToggle = document.querySelector('[data-role="sidebar-toggle"]');
        if (sidebar) {
          sidebar.style.display = 'none';
        }
        if (sidebarToggle) {
          sidebarToggle.style.display = 'none';
        }
        document.addEventListener('keydown', handleKeydown);
        errorBox.hidden = true;
        emptyBox.hidden = true;
        if (state.ready) {
          restoreFromSaved();
          modalDialog?.focus();
        } else {
          loadPreview();
        }
      }

      function closeModal() {
        exportCustomizeModal.classList.remove('show');
        exportCustomizeModal.setAttribute('aria-hidden', 'true');
        document.body.style.overflow = previousOverflow || '';
        // Restore sidebar and toggle button visibility when modal closes
        const sidebar = document.getElementById('appSidebar');
        const sidebarToggle = document.querySelector('[data-role="sidebar-toggle"]');
        if (sidebar) {
          sidebar.style.display = '';
        }
        if (sidebarToggle) {
          sidebarToggle.style.display = '';
        }
        document.removeEventListener('keydown', handleKeydown);
        closeColumnPicker();
        clearDropIndicators();
        toast?.classList.remove('show');
      }

      async function loadPreview(force = false) {
        if ((state.loading && !force) || isSaving) {
          return;
        }
        setLoading(true, tExport('loading_preview', 'Loading preview…'));
        try {
          const resp = await fetch(`${EXPORT_PREVIEW_URL}?limit=10`, { cache: 'no-store' });
          if (!resp.ok) {
            throw new Error(tExport('error_loading', 'Could not load preview.'));
          }
          const data = await resp.json();
          if (data && data.ok === false) {
            throw new Error(data.error || tExport('error_loading', 'Could not load preview.'));
          }
          let serverPrefs = null;
          if (data && Array.isArray(data.distribution_order)) {
            serverPrefs = {
              order: data.distribution_order,
              updated_at: data.distribution_updated_at || null,
            };
          } else {
            serverPrefs = await loadServerPreferences();
          }
          applyPreviewData(data || {}, serverPrefs);
          const previewRows = getPreviewRows();
          setLoading(false);
          if (!previewRows.length) {
            emptyBox.hidden = true;
            tableWrap.hidden = false;
            renderTable();
          }
          markDirty();
          modalDialog?.focus();
        } catch (err) {
          const message = err && err.message ? err.message : tExport('error_loading', 'Could not load preview.');
          setError(message);
        }
      }

      async function loadServerPreferences() {
        try {
          const resp = await fetch(EXPORT_PREFS_URL, { cache: 'no-store' });
          if (!resp.ok) {
            throw new Error(tExport('load_preferences_error', 'We couldn\'t load the export preferences.'));
          }
          const data = await resp.json();
          if (data && data.ok === false) {
            throw new Error(data.error || tExport('load_preferences_error', 'We couldn\'t load the export preferences.'));
          }
          return {
            order: Array.isArray(data.order) ? data.order : [],
            updated_at: data.updated_at || null,
            show_invoice_items_group: data.show_invoice_items_group !== undefined
              ? !!data.show_invoice_items_group
              : true,
            repeat_invoice_data: data.repeat_invoice_data !== undefined ? !!data.repeat_invoice_data : true,
          };
        } catch (err) {
          console.warn(tExport('load_preferences_error', 'We couldn\'t load the export preferences.'), err);
          return { order: [], updated_at: null };
        }
      }

      async function saveServerPreferences(order, extraPrefs = {}) {
        const payload = Object.assign({ order }, extraPrefs || {});
        const csrfToken = document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '';
        const resp = await fetch(EXPORT_PREFS_URL, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-CSRF-Token': csrfToken
          },
          body: JSON.stringify(payload),
        });
        let data = null;
        try {
          data = await resp.json();
        } catch (e) {
          data = null;
        }
        if (!resp.ok || (data && data.ok === false)) {
          const detail = data && (data.error || data.detail || data.message);
          throw new Error(detail || tExport('save_error', 'We couldn\'t save the preferences.'));
        }
        return {
          order: Array.isArray(data.order) ? data.order : order,
          show_invoice_items_group: data ? data.show_invoice_items_group : payload.show_invoice_items_group,
          repeat_invoice_data: data && data.repeat_invoice_data !== undefined
            ? !!data.repeat_invoice_data
            : !!payload.repeat_invoice_data,
        };
      }

      function applyPreviewData(data, serverPrefs) {
        const columns = Array.isArray(data.columns) ? data.columns.slice() : [];
        const defaultOrder = Array.isArray(data.default_order) ? data.default_order.slice() : columns.slice();
        const rows = Array.isArray(data.rows) ? data.rows.map((row) => row || {}) : [];
        const labels = Object.assign({}, FIELD_LABELS || {}, data.labels || {});
        const required = Array.isArray(data.required) ? data.required : [];
        const defaultsHidden = Array.isArray(data.hidden) ? data.hidden : [];

        state.columns = columns;
        state.baseOrder = defaultOrder.slice();
        state.defaultOrder = defaultOrder.slice();
        state.columnOrder = enforceGroupOrder(columns.slice());
        state.baseHidden = defaultsHidden.slice();
        state.hidden = defaultsHidden.slice();
        state.defaultHidden = Array.isArray(data.default_hidden) ? data.default_hidden.slice() : [];
        state.groups = data.groups || {};
        state.columnGroups = data.column_groups || {};
        state.groupLabels = data.group_labels || {};
        state.groupColors = data.group_colors || {};
        state.repeatInvoiceData = data.repeat_invoice_data !== undefined ? !!data.repeat_invoice_data : state.repeatInvoiceData;
        state.showInvoiceItemsGroup = data.show_invoice_items_group !== undefined ? !!data.show_invoice_items_group : state.showInvoiceItemsGroup;
        state.baseRepeatInvoiceData = state.repeatInvoiceData;
        state.baseRows = rows;
        state.rows = rows;
        state.labels = labels;
        state.baseLabels = {};
        const labelFields = [...new Set(defaultOrder.concat(columns))];
        labelFields.forEach((field) => {
          state.baseLabels[field] = labels[field] || formatKey(field);
        });
        required.forEach((field) => state.required.add(field));

        const stored = loadFromStorage();
        applyStoredPreferences(serverPrefs, stored);

        if (!state.displayLabels || !Object.keys(state.displayLabels).length) {
          state.displayLabels = Object.assign({}, state.baseLabels);
        }

        updateRepeatToggle();
        renderTable();
        state.serverOrder = Array.isArray(serverPrefs?.order) ? serverPrefs.order.slice() : [];
        state.serverUpdatedAt = serverPrefs ? serverPrefs.updated_at || null : null;
        snapshotSaved();
        state.ready = true;
      }

      function enforceGroupOrder(order) {
        const fieldGroups = state.columnGroups || {};
        const invoices = [];
        const items = [];
        (order || []).forEach((field) => {
          const grp = fieldGroups[field] || GROUP_INVOICES;
          if (grp === GROUP_ITEMS) {
            if (!items.includes(field)) {
              items.push(field);
            }
          } else if (!invoices.includes(field)) {
            invoices.push(field);
          }
        });
        return invoices.concat(items);
      }

      function applyStoredPreferences(serverPrefs, stored) {
        const serverOrder = (serverPrefs && Array.isArray(serverPrefs.order)) ? serverPrefs.order : [];
        const storedOrder = (stored && Array.isArray(stored.order)) ? stored.order : [];
        const storedHidden = (stored && Array.isArray(stored.hidden)) ? stored.hidden : [];
        const storedLabels = (stored && typeof stored.labels === 'object') ? stored.labels : {};
        if (serverPrefs && serverPrefs.repeat_invoice_data !== undefined) {
          state.repeatInvoiceData = !!serverPrefs.repeat_invoice_data;
        }
        if (serverPrefs && serverPrefs.show_invoice_items_group !== undefined) {
          state.showInvoiceItemsGroup = !!serverPrefs.show_invoice_items_group;
        }
        const baseSet = new Set(state.baseOrder);
        const seen = new Set();
        const validOrder = [];
        const sourceOrder = serverOrder.length ? serverOrder : storedOrder;
        sourceOrder.forEach((field) => {
          if (baseSet.has(field) && !seen.has(field)) {
            seen.add(field);
            validOrder.push(field);
          }
        });
        state.baseOrder.forEach((field) => {
          if (!seen.has(field)) {
            seen.add(field);
            validOrder.push(field);
          }
        });
        state.columnOrder = enforceGroupOrder(validOrder);
        if (serverOrder.length) {
          const hiddenFromServer = state.baseOrder.filter((field) => !serverOrder.includes(field));
          state.hidden = uniqueList(hiddenFromServer);
        } else if (storedHidden.length) {
          state.hidden = uniqueList(storedHidden.filter((field) => state.baseOrder.includes(field)));
        } else {
          state.hidden = state.baseHidden.slice();
        }
        if (state.hidden.length) {
          const hiddenSet = new Set(state.hidden);
          state.columnOrder = enforceGroupOrder(state.columnOrder.filter((field) => !hiddenSet.has(field)));
        }
        state.displayLabels = {};
        state.baseOrder.forEach((field) => {
          state.displayLabels[field] = storedLabels[field] || state.baseLabels[field] || formatKey(field);
        });
        state.serverOrder = serverOrder.slice();
      }

      function resetToDefault() {
        const defaultOrder = (state.defaultOrder && state.defaultOrder.length)
          ? state.defaultOrder.slice()
          : state.baseOrder.slice();
        state.columnOrder = enforceGroupOrder(defaultOrder);
        // Use factory default hidden fields if available, otherwise fall back to baseHidden
        if (state.defaultHidden) {
          state.hidden = state.defaultHidden.slice();
        } else {
          state.hidden = state.baseHidden.slice().filter((field) => {
            const groupName = state.columnGroups[field] || GROUP_INVOICES;
            return groupName !== GROUP_ITEMS;
          });
        }
        state.displayLabels = Object.assign({}, state.baseLabels);
        if (state.hidden.length) {
          const hiddenSet = new Set(state.hidden);
          state.columnOrder = enforceGroupOrder(state.columnOrder.filter((field) => !hiddenSet.has(field)));
        }
        state.repeatInvoiceData = state.baseRepeatInvoiceData;
        updateRepeatToggle();
        renderTable();
        markDirty();
      }

      async function handleSave() {
        if (isSaving) {
          return;
        }
        const hiddenSet = new Set(state.hidden);
        const visibleOrder = state.columnOrder.filter((field) => !hiddenSet.has(field));
        const hasVisibleItems = visibleOrder.some((field) => (state.columnGroups[field] || GROUP_INVOICES) === GROUP_ITEMS);
        const prefsPayload = {
          repeat_invoice_data: !!state.repeatInvoiceData,
          show_invoice_items_group: hasVisibleItems,
        };
        if (saveBtn) {
          saveBtn.disabled = true;
          saveBtn.classList.add('loading');
          saveBtn.textContent = tCommon('saving', 'Saving...');
        }
        if (feedbackEl) {
          feedbackEl.textContent = tExport('saving_preferences', 'Saving preferences...');
        }
        isSaving = true;
        try {
          const savedPrefs = await saveServerPreferences(visibleOrder, prefsPayload);
          state.serverOrder = Array.isArray(savedPrefs?.order) ? savedPrefs.order.slice() : [];
          if (savedPrefs && savedPrefs.repeat_invoice_data !== undefined) {
            state.repeatInvoiceData = !!savedPrefs.repeat_invoice_data;
          }
          const storedLabelsPayload = { labels: Object.assign({}, state.displayLabels) };
          saveToStorage(storedLabelsPayload);
          if (state.serverOrder.length) {
            applyStoredPreferences(
              {
                order: state.serverOrder,
                repeat_invoice_data: savedPrefs.repeat_invoice_data,
                show_invoice_items_group: savedPrefs.show_invoice_items_group,
              },
              storedLabelsPayload,
            );
            renderTable();
          }
          snapshotSaved();
          showToast('Preferencias guardadas');
          if (feedbackEl) {
            feedbackEl.textContent = '';
          }
        } catch (err) {
          const message = err && err.message ? err.message : tExport('save_error', 'We couldn\'t save the preferences.');
          if (feedbackEl) {
            feedbackEl.textContent = message;
          } else {
            window.alert(message);
          }
        } finally {
          isSaving = false;
          if (saveBtn) {
            saveBtn.classList.remove('loading');
            saveBtn.textContent = defaultSaveLabel;
          }
          markDirty();
        }
      }

      function snapshotSaved() {
        state.savedOrder = state.columnOrder.slice();
        state.savedHidden = state.hidden.slice();
        state.savedLabels = Object.assign({}, state.displayLabels);
        state.savedRepeatInvoiceData = state.repeatInvoiceData;
        markDirty();
      }

      function restoreFromSaved() {
        if (!state.ready) {
          return;
        }
        if (state.savedOrder && state.savedOrder.length) {
          state.columnOrder = state.savedOrder.slice();
        } else {
          state.columnOrder = state.baseOrder.slice();
        }
        state.columnOrder = enforceGroupOrder(state.columnOrder);
        if (state.savedHidden) {
          state.hidden = state.savedHidden.slice();
        } else {
          state.hidden = state.baseHidden.slice();
        }
        if (state.hidden.length) {
          const hiddenSet = new Set(state.hidden);
          state.columnOrder = enforceGroupOrder(state.columnOrder.filter((field) => !hiddenSet.has(field)));
        }
        const hasSavedLabels = state.savedLabels && Object.keys(state.savedLabels).length > 0;
        state.displayLabels = Object.assign({}, hasSavedLabels ? state.savedLabels : state.baseLabels);
        if (state.savedRepeatInvoiceData !== undefined) {
          state.repeatInvoiceData = state.savedRepeatInvoiceData;
        }
        updateRepeatToggle();
        renderTable();
        markDirty();
      }

      function renderTable(preserveScroll = false) {
        if (!headRow || !body) {
          return;
        }
        if (columnPickerAnchor && !document.contains(columnPickerAnchor)) {
          closeColumnPicker();
        }
        const rows = getPreviewRows();
        const hiddenSet = new Set(state.hidden);
        const visibleColumns = state.columnOrder.filter((field) => !hiddenSet.has(field));

        // Save scroll position if requested
        const savedScrollLeft = preserveScroll ? tableWrap.scrollLeft : 0;
        const savedScrollTop = preserveScroll ? tableWrap.scrollTop : 0;

        headRow.innerHTML = '';
        if (groupHeadRow) {
          groupHeadRow.innerHTML = '';
        }
        body.innerHTML = '';

        if (rows.length === 0) {
          emptyBox.hidden = true;
          tableWrap.hidden = false;
          syncColumnControls();
        }

        if (!visibleColumns.length) {
          tableWrap.hidden = true;
          emptyBox.hidden = false;
          emptyBox.textContent = tExport('no_visible_columns', 'No visible columns with the current selection. Adjust the filters or restore columns.');
          syncColumnControls();
          return;
        }

        emptyBox.hidden = true;
        tableWrap.hidden = false;

        // Only reset scroll if not preserving
        if (!preserveScroll) {
          modalBody?.scrollTo({ top: 0, behavior: 'auto' });
          tableWrap.scrollTop = 0;
        }

        const groupSpans = [];
        let currentGroup = null;
        let spanStart = 0;
        visibleColumns.forEach((field, idx) => {
          const groupName = state.columnGroups[field] || GROUP_INVOICES;
          if (currentGroup === null) {
            currentGroup = groupName;
            spanStart = idx;
          } else if (groupName !== currentGroup) {
            groupSpans.push({ group: currentGroup, start: spanStart, end: idx - 1 });
            currentGroup = groupName;
            spanStart = idx;
          }
        });
        if (currentGroup !== null) {
          groupSpans.push({ group: currentGroup, start: spanStart, end: visibleColumns.length - 1 });
        }

        if (groupHeadRow) {
          groupSpans.forEach(({ group, start, end }) => {
            const thGroup = document.createElement('th');
            thGroup.className = 'export-group-header';
            thGroup.dataset.group = group;
            thGroup.colSpan = Math.max((end - start + 1), 1);
            const wrap = document.createElement('div');
            wrap.className = 'export-group-header__inner';
            const label = document.createElement('span');
            label.className = 'export-group-title';
            label.textContent = state.groupLabels[group] || formatKey(group);
            wrap.appendChild(label);
            const removeBtn = document.createElement('button');
            removeBtn.type = 'button';
            removeBtn.className = 'export-group-remove';
            removeBtn.textContent = tExport('remove_group', 'Remove');
            removeBtn.addEventListener('click', (ev) => {
              ev.preventDefault();
              ev.stopPropagation();
              hideGroup(group);
            });
            wrap.appendChild(removeBtn);
            thGroup.appendChild(wrap);
            groupHeadRow.appendChild(thGroup);
          });
        }

        visibleColumns.forEach((field) => {
          const th = document.createElement('th');
          th.setAttribute('draggable', 'true');
          th.dataset.field = field;
          th.dataset.group = state.columnGroups[field] || GROUP_INVOICES;

          const labelWrap = document.createElement('div');
          labelWrap.className = 'export-header-label';
          labelWrap.addEventListener('dblclick', () => startHeaderEdit(field));

          const labelText = state.displayLabels[field] || deriveLabel(field);
          const titleSpan = document.createElement('span');
          titleSpan.textContent = labelText;
          labelWrap.appendChild(titleSpan);
          labelWrap.title = labelText;
          th.setAttribute('aria-label', labelText);

          th.appendChild(labelWrap);

          const actions = document.createElement('div');
          actions.className = 'export-header-actions';

          if (state.required.has(field)) {
            const lock = document.createElement('span');
            lock.className = 'export-required-lock';
            lock.innerHTML = '&#128274; Obligatorio';
            actions.appendChild(lock);
          } else {
            const hideBtn = document.createElement('button');
            hideBtn.type = 'button';
            hideBtn.dataset.action = 'hide';
            hideBtn.textContent = tExport('remove_column', 'Remove');
            hideBtn.className = 'export-header-remove';
            actions.appendChild(hideBtn);
          }

          th.appendChild(actions);
          const headerColor = state.groupColors && state.groupColors[th.dataset.group];
          if (headerColor) {
            const accent = headerColor.startsWith('#') ? headerColor : `#${headerColor}`;
            th.style.borderTop = `3px solid ${accent}`;
            th.classList.add('export-header--grouped');
          }

          th.addEventListener('click', (ev) => {
            const actionBtn = ev.target.closest('button[data-action]');
            if (actionBtn && actionBtn.dataset.action === 'hide') {
              hideColumn(field);
              ev.stopPropagation();
            }
          });

          th.addEventListener('dragstart', (ev) => {
            dragField = field;
            th.classList.add('dragging');
            if (ev.dataTransfer) {
              ev.dataTransfer.effectAllowed = 'move';
              try { ev.dataTransfer.setData('text/plain', field); } catch (e) { }
            }
          });
          th.addEventListener('dragover', (ev) => {
            if (!dragField || dragField === field) {
              return;
            }
            const dragGroup = state.columnGroups[dragField] || GROUP_INVOICES;
            const targetGroup = state.columnGroups[field] || GROUP_INVOICES;
            if (dragGroup !== targetGroup) {
              return;
            }
            ev.preventDefault();
            const rect = th.getBoundingClientRect();
            const after = (ev.clientX - rect.left) > (rect.width / 2);
            th.dataset.dropPosition = after ? 'after' : 'before';
          });
          th.addEventListener('dragleave', () => {
            th.removeAttribute('data-drop-position');
          });
          th.addEventListener('drop', (ev) => {
            if (!dragField || dragField === field) {
              return;
            }
            const dragGroup = state.columnGroups[dragField] || GROUP_INVOICES;
            const targetGroup = state.columnGroups[field] || GROUP_INVOICES;
            if (dragGroup !== targetGroup) {
              return;
            }
            ev.preventDefault();
            const rect = th.getBoundingClientRect();
            const after = (ev.clientX - rect.left) > (rect.width / 2);
            reorderColumns(dragField, field, after ? 'after' : 'before');
          });
          th.addEventListener('dragend', () => {
            dragField = null;
            clearDropIndicators();
          });

          headRow.appendChild(th);
        });

        const addTh = document.createElement('th');
        addTh.className = 'export-add-column-header';
        addTh.dataset.field = '__add__';
        addTh.setAttribute('draggable', 'false');
        if (groupHeadRow) {
          addTh.rowSpan = 2;
        }
        const addBtn = document.createElement('button');
        addBtn.type = 'button';
        addBtn.className = 'export-add-column-button';
        addBtn.setAttribute('aria-label', tExport('add_column', 'Add column'));
        addBtn.setAttribute('aria-haspopup', 'menu');
        addBtn.setAttribute('aria-controls', 'export-column-picker');
        addBtn.textContent = '+';
        addBtn.addEventListener('click', (ev) => {
          ev.preventDefault();
          ev.stopPropagation();
          openColumnPicker(addBtn);
        });
        if (!getRemovedFields().length) {
          addBtn.disabled = true;
        }
        addTh.appendChild(addBtn);
        if (groupHeadRow) {
          groupHeadRow.appendChild(addTh);
        } else {
          headRow.appendChild(addTh);
        }

        rows.forEach((row) => {
          const tr = document.createElement('tr');
          visibleColumns.forEach((field) => {
            const td = document.createElement('td');
            const formatted = formatCellValue(row[field]);
            td.textContent = formatted;
            td.title = formatted;
            tr.appendChild(td);
          });
          const addTd = document.createElement('td');
          addTd.className = 'export-add-column-cell';
          tr.appendChild(addTd);
          body.appendChild(tr);
        });

        clearDropIndicators();
        syncColumnControls();

        // Restore scroll position if we saved it
        if (preserveScroll) {
          tableWrap.scrollLeft = savedScrollLeft;
          tableWrap.scrollTop = savedScrollTop;
        }
      }

      function getRemovedFields() {
        const baseSet = new Set(state.baseOrder);
        return uniqueList((state.hidden || []).filter((field) => baseSet.has(field) && !state.columnOrder.includes(field)));
      }

      function renderColumnPickerItems() {
        if (!columnPicker) {
          return [];
        }
        columnPicker.innerHTML = '';
        const removed = getRemovedFields();
        if (!removed.length) {
          const empty = document.createElement('div');
          empty.className = 'export-column-picker__empty';
          empty.textContent = tExport('no_removed_columns', 'No removed columns.');
          columnPicker.appendChild(empty);
          return removed;
        }

        removed.forEach((field) => {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.setAttribute('role', 'menuitem');
          btn.dataset.field = field;
          btn.textContent = state.displayLabels[field] || deriveLabel(field);
          btn.addEventListener('click', () => addColumnFromPicker(field));
          columnPicker.appendChild(btn);
        });
        return removed;
      }

      function openColumnPicker(anchor) {
        if (!columnPicker || !anchor) {
          return;
        }
        const removed = renderColumnPickerItems();
        if (!removed.length) {
          syncColumnControls();
          return;
        }
        columnPickerAnchor = anchor;
        columnPicker.style.left = '0px';
        columnPicker.style.top = '0px';
        columnPicker.classList.add('show');
        columnPicker.hidden = false;
        columnPicker.setAttribute('aria-hidden', 'false');
        const modalRect = modalDialog?.getBoundingClientRect();
        const pickerRect = columnPicker.getBoundingClientRect();
        let left = 0;
        let top = 0;
        if (modalRect) {
          const anchorRect = anchor.getBoundingClientRect();
          left = anchorRect.left - modalRect.left;
          top = anchorRect.bottom - modalRect.top + 8;
          const maxLeft = Math.max(16, modalRect.width - pickerRect.width - 16);
          left = Math.max(16, Math.min(left, maxLeft));
          const maxTop = Math.max(16, modalRect.height - pickerRect.height - 16);
          top = Math.max(16, Math.min(top, maxTop));
        }
        columnPicker.style.left = `${left}px`;
        columnPicker.style.top = `${top}px`;
        const firstOption = columnPicker.querySelector('button[data-field]');
        if (firstOption && typeof firstOption.focus === 'function') {
          firstOption.focus();
        }
        if (!columnPickerOutsideHandler) {
          columnPickerOutsideHandler = (event) => {
            const target = event.target;
            if (columnPicker.contains(target)) {
              return;
            }
            if (columnPickerAnchor && typeof columnPickerAnchor.contains === 'function' && columnPickerAnchor.contains(target)) {
              return;
            }
            closeColumnPicker();
          };
          setTimeout(() => document.addEventListener('click', columnPickerOutsideHandler, true), 0);
        }
      }

      function closeColumnPicker() {
        if (!columnPicker) {
          return;
        }
        columnPicker.classList.remove('show');
        columnPicker.hidden = true;
        columnPicker.setAttribute('aria-hidden', 'true');
        columnPicker.style.left = '';
        columnPicker.style.top = '';
        const anchor = columnPickerAnchor;
        columnPickerAnchor = null;
        if (columnPickerOutsideHandler) {
          document.removeEventListener('click', columnPickerOutsideHandler, true);
          columnPickerOutsideHandler = null;
        }
        if (anchor && typeof anchor.focus === 'function' && !anchor.disabled) {
          anchor.focus();
        }
      }

      function addColumnFromPicker(field) {
        if (!field) {
          return;
        }
        const idx = state.hidden.indexOf(field);
        if (idx !== -1) {
          state.hidden.splice(idx, 1);
        }
        if (!state.columnOrder.includes(field)) {
          // Determine the group of the field being added
          const fieldGroup = state.columnGroups[field] || GROUP_INVOICES;

          // Find the last index of a field from the same group
          let insertIndex = -1;
          for (let i = state.columnOrder.length - 1; i >= 0; i--) {
            const currentFieldGroup = state.columnGroups[state.columnOrder[i]] || GROUP_INVOICES;
            if (currentFieldGroup === fieldGroup) {
              insertIndex = i + 1;
              break;
            }
          }

          // If no field from the same group exists, insert at appropriate position:
          // - Invoice fields go at the beginning (index 0)
          // - Item fields go at the end
          if (insertIndex === -1) {
            if (fieldGroup === GROUP_INVOICES) {
              insertIndex = 0;
            } else {
              insertIndex = state.columnOrder.length;
            }
          }

          state.columnOrder.splice(insertIndex, 0, field);
        }
        closeColumnPicker();
        renderTable(true);
        markDirty();
      }

      function syncColumnControls() {
        const removed = getRemovedFields();
        if (addColumnsBtn) {
          addColumnsBtn.disabled = removed.length === 0;
        }
        if (!removed.length) {
          closeColumnPicker();
        }
      }

      function startHeaderEdit(field) {
        const headerCell = headRow.querySelector(`th[data-field="${field}"] .export-header-label`);
        if (!headerCell || headerCell.dataset.editing === '1') {
          return;
        }
        const th = headRow.querySelector(`th[data-field="${field}"]`);
        if (th) {
          th.setAttribute('draggable', 'false');
        }
        headerCell.dataset.editing = '1';
        const current = state.displayLabels[field] || deriveLabel(field);
        const input = document.createElement('input');
        input.type = 'text';
        input.className = 'export-header-input';
        input.value = current;
        headerCell.innerHTML = '';
        headerCell.appendChild(input);
        input.focus();
        input.select();

        const finish = (commit) => {
          if (headerCell.dataset.editing !== '1') {
            return;
          }
          headerCell.dataset.editing = '0';
          if (th) {
            th.setAttribute('draggable', 'true');
          }
          if (commit) {
            const next = input.value.trim() || deriveLabel(field);
            state.displayLabels[field] = next;
            markDirty();
          }
          renderTable();
        };

        input.addEventListener('keydown', (ev) => {
          if (ev.key === 'Enter') {
            ev.preventDefault();
            finish(true);
          } else if (ev.key === 'Escape') {
            ev.preventDefault();
            finish(false);
          }
        });
        input.addEventListener('blur', () => finish(true));
      }

      function hideColumn(field) {
        if (state.required.has(field)) {
          return;
        }
        if (!state.hidden.includes(field)) {
          state.hidden.push(field);
        }
        const idx = state.columnOrder.indexOf(field);
        if (idx !== -1) {
          state.columnOrder.splice(idx, 1);
        }
        renderTable(true);
        markDirty();
      }

      function hideGroup(groupName) {
        const fields = (state.groups && state.groups[groupName]) || [];
        if (!fields.length) {
          return;
        }
        const hiddenSet = new Set(state.hidden || []);
        fields.forEach((field) => {
          if (!state.required.has(field)) {
            hiddenSet.add(field);
          }
        });
        state.hidden = Array.from(hiddenSet);
        const remaining = state.columnOrder.filter((field) => !hiddenSet.has(field));
        state.columnOrder = enforceGroupOrder(remaining);
        renderTable(true);
        markDirty();
      }



      function reorderColumns(source, target, position) {
        if (source === target) {
          clearDropIndicators();
          return;
        }
        const srcGroup = state.columnGroups[source] || GROUP_INVOICES;
        const targetGroup = state.columnGroups[target] || GROUP_INVOICES;
        if (srcGroup !== targetGroup) {
          clearDropIndicators();
          return;
        }
        const order = state.columnOrder.slice();
        const srcIndex = order.indexOf(source);
        const targetIndex = order.indexOf(target);
        if (srcIndex === -1 || targetIndex === -1) {
          clearDropIndicators();
          return;
        }
        order.splice(srcIndex, 1);
        let insertIndex = order.indexOf(target);
        if (position === 'after') {
          insertIndex += 1;
        }
        if (insertIndex < 0) {
          insertIndex = order.length;
        }
        order.splice(insertIndex, 0, source);
        state.columnOrder = enforceGroupOrder(order);
        renderTable(true); // Preserve scroll position when reordering
        markDirty();
      }

      function clearDropIndicators() {
        headRow.querySelectorAll('th').forEach((cell) => {
          cell.removeAttribute('data-drop-position');
          cell.classList.remove('dragging');
        });
        if (ghost) {
          ghost.style.display = 'none';
        }
      }

      function markDirty() {
        const dirty = !isCurrentEqualSaved();
        state.dirty = dirty;
        if (saveBtn) {
          if (isSaving) {
            saveBtn.disabled = true;
          } else {
            saveBtn.disabled = !dirty;
          }
        }
        updateFeedback();
      }

      function isCurrentEqualSaved() {
        if (!arraysEqual(state.columnOrder, state.savedOrder)) {
          return false;
        }
        if (!arraysEqual(state.hidden, state.savedHidden)) {
          return false;
        }
        if (!labelsEqual(state.displayLabels, state.savedLabels)) {
          return false;
        }
        if (state.repeatInvoiceData !== state.savedRepeatInvoiceData) {
          return false;
        }
        return true;
      }

      function arraysEqual(a, b) {
        if (!Array.isArray(a) || !Array.isArray(b)) {
          return false;
        }
        if (a.length !== b.length) {
          return false;
        }
        for (let i = 0; i < a.length; i += 1) {
          if (a[i] !== b[i]) {
            return false;
          }
        }
        return true;
      }

      function labelsEqual(a, b) {
        const keys = new Set([...Object.keys(a || {}), ...Object.keys(b || {})]);
        for (const key of keys) {
          const valA = (a && a[key]) || '';
          const valB = (b && b[key]) || '';
          if (valA !== valB) {
            return false;
          }
        }
        return true;
      }

      function updateFeedback() {
        if (!feedbackEl || isSaving) {
          return;
        }
        const defaultMsg = tExport('unsaved_changes', 'You have unsaved changes.');
        if (state.dirty) {
          if (!feedbackEl.textContent || feedbackEl.textContent === defaultMsg) {
            feedbackEl.textContent = defaultMsg;
          }
        } else if (feedbackEl.textContent === defaultMsg) {
          feedbackEl.textContent = '';
        }
      }

      function showToast(message) {
        if (!toast) {
          return;
        }
        toast.textContent = message;
        toast.classList.add('show');
        if (toastTimer) {
          clearTimeout(toastTimer);
        }
        toastTimer = setTimeout(() => {
          toast.classList.remove('show');
        }, 2200);
      }

      function saveToStorage(payload) {
        try {
          window.localStorage.setItem(storageKey, JSON.stringify(payload));
        } catch (e) { /* ignore storage errors */ }
      }

      function loadFromStorage() {
        try {
          const raw = window.localStorage.getItem(storageKey);
          if (!raw) {
            return null;
          }
          return JSON.parse(raw);
        } catch (e) {
          return null;
        }
      }

      function uniqueList(list) {
        const out = [];
        const seen = new Set();
        (list || []).forEach((item) => {
          if (item && !seen.has(item)) {
            seen.add(item);
            out.push(item);
          }
        });
        return out;
      }

      function setLoading(flag, message) {
        state.loading = !!flag;
        if (flag) {
          modalBody?.classList.add('loading');
          if (statusEl) {
            statusEl.removeAttribute('hidden');
            statusEl.style.display = 'flex';
            statusText.textContent = message || tExport('loading_preview', 'Loading preview…');
          }
          tableWrap.hidden = true;
          errorBox.hidden = true;
          emptyBox.hidden = true;
          closeColumnPicker();
          if (addColumnsBtn) {
            addColumnsBtn.disabled = true;
          }
        } else {
          modalBody?.classList.remove('loading');
          if (statusEl) {
            statusEl.setAttribute('hidden', '');
            statusEl.style.display = 'none';
          }
          syncColumnControls();
        }
      }

      function setError(message) {
        setLoading(false);
        errorText.textContent = message || tExport('error_loading', 'Could not load preview.');
        errorBox.hidden = false;
        tableWrap.hidden = true;
        emptyBox.hidden = true;
        syncColumnControls();
      }

      function showEmpty(message) {
        setLoading(false);
        emptyBox.hidden = false;
        emptyBox.textContent = message || tTable('no_data', 'No data to display.');
        tableWrap.hidden = true;
        syncColumnControls();
      }

      function formatCellValue(value) {
        if (value === null || value === undefined || value === '') {
          return '';
        }
        if (typeof value === 'boolean') {
          return boolLabel(!!value);
        }
        return String(value);
      }

      function deriveLabel(field) {
        return state.baseLabels[field] || state.labels[field] || formatKey(field);
      }

      function formatKey(key) {
        if (!key) {
          return '';
        }
        return String(key).replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
      }
    } // end of if exportCustomizeButton check
  } // end of initExportTab

  // Export the init function
  window.initExportTab = initExportTab;

})(window);
