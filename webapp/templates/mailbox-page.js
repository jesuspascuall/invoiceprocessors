// @ts-nocheck
/* eslint-disable */
(function () {
  const MAILBOX_ID = {{ mailbox_id | tojson
}};
const CONTACT_SUGGEST_URL = {{ url_for('mailbox.mailbox_contact_suggestions', mailbox_id = mailbox_id) | tojson }};
const CONTACT_FIELDS_URL = {{ url_for('mailbox.mailbox_contact_fields_json', mailbox_id = mailbox_id) | tojson }};
const EXPORT_PREFS_URL = {{ url_for('mailbox.mailbox_exportar_preferences', mailbox_id = mailbox_id) | tojson }};
const EXPORT_PREVIEW_URL = {{ url_for('mailbox.mailbox_exportar_preview', mailbox_id = mailbox_id) | tojson }};
const CSRF_TOKEN = {{ csrf_token() | tojson }};

const IS_SPANISH = ((window.CURRENT_LANG === 'es') || (document.documentElement.lang === 'es'));

// Helper to add CSRF token to fetch requests
function csrfFetch(url, options = {}) {
  const method = (options.method || 'GET').toUpperCase();
  if (['POST', 'PUT', 'DELETE', 'PATCH'].includes(method)) {
    options.headers = options.headers || {};
    if (options.headers instanceof Headers) {
      options.headers.set('X-CSRF-Token', CSRF_TOKEN);
    } else {
      options.headers['X-CSRF-Token'] = CSRF_TOKEN;
    }
  }
  return fetch(url, options);
}

const LOCALE = window.APP_I18N || {};
const COMMON_I18N = LOCALE.common || {};
const IMPORT_I18N = LOCALE.import || {};
const DOCUMENTS_I18N = LOCALE.documents || {};
const EXPORT_I18N = LOCALE.export || {};
const CONTACTS_I18N = LOCALE.contacts || {};
const DRAWER_I18N = LOCALE.drawer || {};
const FIELDS_I18N = LOCALE.fields || {};
const VALIDATION_I18N = LOCALE.validation || {};
const TABLE_I18N = LOCALE.table || {};
const ACTIONS_I18N = LOCALE.actions || {};
const MAILBOX_I18N = LOCALE.mailbox || {};
const MESSAGE_ERRORS_I18N = (LOCALE.messages && LOCALE.messages.errors) || {};
const MESSAGE_SUCCESS_I18N = (LOCALE.messages && LOCALE.messages.success) || {};
const formatText = (template, params = {}) => {
  if (typeof template !== 'string' || !template) {
    return template;
  }
  return template.replace(/\{(\w+)\}/g, (_, key) => (
    Object.prototype.hasOwnProperty.call(params, key) ? params[key] : `{${key}}`
  ));
};

const tCommon = (key, fallback) => COMMON_I18N[key] || fallback;
const tImport = (key, fallback) => IMPORT_I18N[key] || fallback;
const tDocuments = (key, fallback) => DOCUMENTS_I18N[key] || fallback;
const tExport = (key, fallback) => EXPORT_I18N[key] || fallback;
const tContacts = (key, fallback) => CONTACTS_I18N[key] || fallback;
const tDrawer = (key, fallback) => DRAWER_I18N[key] || fallback;
const tFields = (key, fallback) => FIELDS_I18N[key] || fallback;
const tValidation = (key, fallback) => VALIDATION_I18N[key] || fallback;
const tTable = (key, fallback) => TABLE_I18N[key] || fallback;
const tActions = (key, fallback) => ACTIONS_I18N[key] || fallback;
const tMailbox = (key, fallback) => MAILBOX_I18N[key] || fallback;
const tError = (key, fallback) => MESSAGE_ERRORS_I18N[key] || fallback;
const tSuccess = (key, fallback) => MESSAGE_SUCCESS_I18N[key] || fallback;
const boolLabel = (value) => (value ? tCommon('yes', 'Yes') : tCommon('no', 'No'));
const ACTION_LABELS = {
  edit: tActions('edit', 'Edit'),
  delete: tActions('delete', 'Delete'),
  reprocess: tActions('reprocess', 'Reprocess'),
  archive: tActions('archive', 'Archive'),
  restore: tActions('restore', 'Unarchive'),
};
const PROCESS_LABELS = {
  base: tImport('process', 'Process'),
  withCount: tImport('process_with_count', 'Process ({count})'),
};
const formatProcessLabel = (count) => {
  const total = Number(count) || 0;
  if (total > 0) {
    return formatText(PROCESS_LABELS.withCount, { count: total });
  }
  return PROCESS_LABELS.base;
};

async function loadFieldPrefs() {
  try {
    const url = `{{ url_for('mailbox.mailbox_campos_json', mailbox_id=mailbox_id) }}`;
    const resp = await fetch(url, { cache: 'no-store' });
    if (!resp.ok) return null;
    return await resp.json();
  } catch (e) {
    return null;
  }
}

// Contact fields cache
let _contactFieldsCache = null;
let _contactFieldsCacheTime = 0;
const CONTACT_FIELDS_CACHE_TTL = 60000; // 1 minute

async function loadContactFields(forceRefresh = false) {
  const now = Date.now();
  if (!forceRefresh && _contactFieldsCache && (now - _contactFieldsCacheTime) < CONTACT_FIELDS_CACHE_TTL) {
    return _contactFieldsCache;
  }
  try {
    const resp = await fetch(CONTACT_FIELDS_URL, { cache: 'no-store' });
    if (!resp.ok) return null;
    const data = await resp.json();
    if (data && data.ok && Array.isArray(data.fields)) {
      _contactFieldsCache = data.fields;
      _contactFieldsCacheTime = now;
      return data.fields;
    }
    return null;
  } catch (e) {
    console.error('Failed to load contact fields:', e);
    return null;
  }
}

// Default fallback contact fields (used if API fails)
const DEFAULT_CONTACT_FIELDS = [
  { key: 'name', label: tDrawer('contact_name_label', 'Name'), type: 'text', required: true, autocomplete: 'organization' },
  { key: 'tax_id', label: tDrawer('contact_tax_id_label', 'Tax ID'), type: 'text', required: true, autocomplete: 'off' },
];

// Pre-load contact fields early so they're available when the drawer opens
loadContactFields().catch(() => {});

const camposPanel = document.getElementById('campos-panel');
const camposRoot = document.getElementById('campos-root');
if (camposPanel && camposRoot) {
  // API URLs
  const customFieldsBaseUrl = `/mailbox/${MAILBOX_ID}/custom-fields`;
  const feedbackEl = document.getElementById('campos-feedback');

  // Modal elements
  const addModal = document.getElementById('add-field-modal');
  const editModal = document.getElementById('edit-field-modal');
  const deleteModal = document.getElementById('delete-field-modal');

  // State
  let currentGroup = null;
  let selectedDefaults = new Set();

  // Helper: Show feedback message
  function showCamposFeedback(message, isError = false) {
    if (!feedbackEl) return;
    feedbackEl.textContent = message || '';
    feedbackEl.style.color = isError ? 'var(--error)' : 'var(--muted)';
    if (message) {
      setTimeout(() => {
        if (feedbackEl.textContent === message) feedbackEl.textContent = '';
      }, 3000);
    }
  }

  // Helper: Open modal
  function openModal(modal) {
    if (!modal) return;
    modal.hidden = false;
    modal.setAttribute('aria-hidden', 'false');
    modal.querySelector('.modal-dialog')?.focus();
  }

  // Helper: Close modal
  function closeModal(modal) {
    if (!modal) return;
    modal.hidden = true;
    modal.setAttribute('aria-hidden', 'true');
  }

  // Helper: Switch tab in add modal
  function switchTab(tabName) {
    if (!addModal) return;
    addModal.querySelectorAll('.modal-tab').forEach(tab => {
      tab.classList.toggle('active', tab.dataset.tab === tabName);
    });
    addModal.querySelectorAll('.modal-tab-content').forEach(content => {
      content.classList.toggle('active', content.dataset.tab === tabName);
    });
    const submitBtn = document.getElementById('add-field-submit');
    if (submitBtn) {
      if (tabName === 'defaults') {
        submitBtn.textContent = tFields('add_selected', 'Add Selected Fields');
        submitBtn.disabled = selectedDefaults.size === 0;
      } else {
        submitBtn.textContent = tFields('create_field', 'Create Field');
        updateCreateButtonState();
      }
    }
  }

  // Helper: Update create button state
  function updateCreateButtonState() {
    const nameInput = document.getElementById('custom-field-name');
    const descInput = document.getElementById('custom-field-description');
    const submitBtn = document.getElementById('add-field-submit');
    if (!submitBtn) return;
    const activeTab = addModal?.querySelector('.modal-tab.active')?.dataset.tab;
    if (activeTab === 'custom') {
      const nameValid = nameInput && nameInput.value.trim().length >= 3;
      const descValid = descInput && descInput.value.trim().length >= 10;
      submitBtn.disabled = !nameValid || !descValid;
    }
  }

  // Helper: Load available default fields
  async function loadAvailableDefaults(group) {
    const listEl = document.getElementById('available-defaults-list');
    if (!listEl) return;
    listEl.innerHTML = '<div class="defaults-loading">' + tCommon('loading', 'Loading...') + '</div>';
    selectedDefaults.clear();

    try {
      const resp = await csrfFetch(`${customFieldsBaseUrl}/available-defaults?group=${encodeURIComponent(group)}`);
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        throw new Error(data.error || 'Failed to load defaults');
      }
      if (!data.fields || data.fields.length === 0) {
        listEl.innerHTML = '<div class="defaults-empty">' + tFields('no_defaults', 'No default fields available for this group.') + '</div>';
        return;
      }
      listEl.innerHTML = data.fields.map(f => `
        <div class="defaults-item" data-field-id="${f.id}">
          <input type="checkbox" id="default-${f.id}" data-field-id="${f.id}" />
          <div class="defaults-item-info">
            <div class="defaults-item-name">${f.field_display_name || f.field_name}</div>
            <div class="defaults-item-desc">${f.field_description || ''}</div>
          </div>
        </div>
      `).join('');
    } catch (err) {
      listEl.innerHTML = '<div class="defaults-empty">' + (err.message || tFields('load_error', 'Failed to load fields.')) + '</div>';
    }
  }

  // Helper: Convert to snake_case
  function toSnakeCase(str) {
    return str
      .replace(/[\s-]+/g, '_')
      .replace(/([a-z])([A-Z])/g, '$1_$2')
      .replace(/[^a-zA-Z0-9_]/g, '')
      .toLowerCase();
  }

  // Event: Add field button click
  camposRoot.addEventListener('click', async (ev) => {
    const addBtn = ev.target.closest('.add-field-btn');
    if (addBtn) {
      currentGroup = addBtn.dataset.group;
      document.getElementById('custom-field-group').value = currentGroup;
      switchTab('defaults');
      await loadAvailableDefaults(currentGroup);
      openModal(addModal);
      return;
    }

    // Toggle field active state (both default and custom fields)
    const checkbox = ev.target.matches('input[type="checkbox"][data-field-id]') ? ev.target : null;
    if (checkbox) {
      const fieldId = checkbox.dataset.fieldId;
      if (!fieldId) return;
      const isActive = checkbox.checked;
      try {
        const resp = await csrfFetch(`${customFieldsBaseUrl}/${fieldId}/toggle`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ is_active: isActive })
        });
        const data = await resp.json();
        if (!resp.ok || !data.ok) {
          throw new Error(data.error || 'Failed to toggle field');
        }
        const fieldItem = checkbox.closest('.field-item');
        if (fieldItem) {
          fieldItem.classList.toggle('field-inactive', !isActive);
        }
        showCamposFeedback(tFields('field_updated', 'Field updated.'));
      } catch (err) {
        checkbox.checked = !isActive;
        showCamposFeedback(err.message || tFields('save_error', 'Failed to save change.'), true);
      }
      return;
    }

    // Edit field button
    const editBtn = ev.target.closest('.action-edit-field');
    if (editBtn) {
      const fieldId = editBtn.dataset.fieldId;
      if (!fieldId) return;
      try {
        const resp = await csrfFetch(`${customFieldsBaseUrl}/${fieldId}`);
        const data = await resp.json();
        if (!resp.ok || !data.ok) {
          throw new Error(data.error || 'Failed to load field');
        }
        const field = data.field;
        document.getElementById('edit-field-id').value = field.id;
        document.getElementById('edit-field-name-display').textContent = field.field_name;
        document.getElementById('edit-field-display-name').value = field.field_display_name || '';
        document.getElementById('edit-field-type').value = field.field_type || 'string';
        document.getElementById('edit-field-description').value = field.field_description || '';
        openModal(editModal);
      } catch (err) {
        showCamposFeedback(err.message || tFields('load_error', 'Failed to load field.'), true);
      }
      return;
    }

    // Delete field button
    const deleteBtn = ev.target.closest('.action-delete-field');
    if (deleteBtn) {
      const fieldId = deleteBtn.dataset.fieldId;
      const fieldItem = deleteBtn.closest('.field-item');
      const fieldName = fieldItem?.dataset.fieldName || '';
      if (!fieldId) return;
      document.getElementById('delete-field-id').value = fieldId;
      document.getElementById('delete-field-name').textContent = fieldName;
      openModal(deleteModal);
      return;
    }
  });

  // Event: Modal tab clicks
  addModal?.addEventListener('click', (ev) => {
    const tab = ev.target.closest('.modal-tab');
    if (tab) {
      switchTab(tab.dataset.tab);
    }
  });

  // Event: Default field checkbox change
  document.getElementById('available-defaults-list')?.addEventListener('change', (ev) => {
    const checkbox = ev.target.closest('input[type="checkbox"]');
    if (!checkbox) return;
    const fieldId = checkbox.dataset.fieldId;
    if (checkbox.checked) {
      selectedDefaults.add(fieldId);
    } else {
      selectedDefaults.delete(fieldId);
    }
    const submitBtn = document.getElementById('add-field-submit');
    if (submitBtn && addModal?.querySelector('.modal-tab.active')?.dataset.tab === 'defaults') {
      submitBtn.disabled = selectedDefaults.size === 0;
    }
  });

  // Event: Select all / Clear defaults
  document.getElementById('defaults-select-all')?.addEventListener('click', () => {
    const checkboxes = document.querySelectorAll('#available-defaults-list input[type="checkbox"]');
    checkboxes.forEach(cb => {
      cb.checked = true;
      selectedDefaults.add(cb.dataset.fieldId);
    });
    const submitBtn = document.getElementById('add-field-submit');
    if (submitBtn) submitBtn.disabled = selectedDefaults.size === 0;
  });

  document.getElementById('defaults-clear')?.addEventListener('click', () => {
    const checkboxes = document.querySelectorAll('#available-defaults-list input[type="checkbox"]');
    checkboxes.forEach(cb => {
      cb.checked = false;
    });
    selectedDefaults.clear();
    const submitBtn = document.getElementById('add-field-submit');
    if (submitBtn) submitBtn.disabled = true;
  });

  // Event: Custom field form input
  document.getElementById('custom-field-name')?.addEventListener('input', updateCreateButtonState);
  document.getElementById('custom-field-description')?.addEventListener('input', updateCreateButtonState);

  // Event: Add field submit
  document.getElementById('add-field-submit')?.addEventListener('click', async () => {
    const activeTab = addModal?.querySelector('.modal-tab.active')?.dataset.tab;

    if (activeTab === 'defaults') {
      // Enable selected default fields
      if (selectedDefaults.size === 0) return;
      try {
        const resp = await csrfFetch(`${customFieldsBaseUrl}/enable-defaults`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ field_ids: Array.from(selectedDefaults).map(Number) })
        });
        const data = await resp.json();
        if (!resp.ok || !data.ok) {
          throw new Error(data.error || 'Failed to enable fields');
        }
        showCamposFeedback(tFields('fields_enabled', 'Fields enabled. Refreshing...'));
        closeModal(addModal);
        setTimeout(() => location.reload(), 500);
      } catch (err) {
        showCamposFeedback(err.message || tFields('save_error', 'Failed to save changes.'), true);
      }
    } else {
      // Create custom field
      const fieldName = document.getElementById('custom-field-name')?.value?.trim();
      const fieldDisplayName = document.getElementById('custom-field-display-name')?.value?.trim();
      const fieldType = document.getElementById('custom-field-type')?.value || 'string';
      const fieldDescription = document.getElementById('custom-field-description')?.value?.trim();
      const fieldGroup = document.getElementById('custom-field-group')?.value;

      if (!fieldName || !fieldDescription || !fieldGroup) {
        showCamposFeedback(tFields('fill_required', 'Please fill all required fields.'), true);
        return;
      }

      try {
        const resp = await csrfFetch(customFieldsBaseUrl, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            field_group: fieldGroup,
            field_name: toSnakeCase(fieldName),
            field_display_name: fieldDisplayName || fieldName,
            field_type: fieldType,
            field_description: fieldDescription
          })
        });
        const data = await resp.json();
        if (!resp.ok || !data.ok) {
          throw new Error(data.error || 'Failed to create field');
        }
        showCamposFeedback(tFields('field_created', 'Field created. Refreshing...'));
        closeModal(addModal);
        setTimeout(() => location.reload(), 500);
      } catch (err) {
        showCamposFeedback(err.message || tFields('save_error', 'Failed to create field.'), true);
      }
    }
  });

  // Event: Edit field submit
  document.getElementById('edit-field-submit')?.addEventListener('click', async () => {
    const fieldId = document.getElementById('edit-field-id')?.value;
    const fieldDisplayName = document.getElementById('edit-field-display-name')?.value?.trim();
    const fieldType = document.getElementById('edit-field-type')?.value;
    const fieldDescription = document.getElementById('edit-field-description')?.value?.trim();

    if (!fieldId) return;

    try {
      const resp = await csrfFetch(`${customFieldsBaseUrl}/${fieldId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          field_display_name: fieldDisplayName,
          field_type: fieldType,
          field_description: fieldDescription
        })
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        throw new Error(data.error || 'Failed to update field');
      }
      showCamposFeedback(tFields('field_updated', 'Field updated. Refreshing...'));
      closeModal(editModal);
      setTimeout(() => location.reload(), 500);
    } catch (err) {
      showCamposFeedback(err.message || tFields('save_error', 'Failed to update field.'), true);
    }
  });

  // Event: Delete field confirm
  document.getElementById('delete-field-confirm')?.addEventListener('click', async () => {
    const fieldId = document.getElementById('delete-field-id')?.value;
    if (!fieldId) return;

    try {
      const resp = await csrfFetch(`${customFieldsBaseUrl}/${fieldId}`, {
        method: 'DELETE'
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        throw new Error(data.error || 'Failed to delete field');
      }
      showCamposFeedback(tFields('field_deleted', 'Field deleted. Refreshing...'));
      closeModal(deleteModal);
      setTimeout(() => location.reload(), 500);
    } catch (err) {
      showCamposFeedback(err.message || tFields('save_error', 'Failed to delete field.'), true);
    }
  });

  // Event: Modal close buttons
  document.querySelectorAll('.modal-close, #add-field-cancel, #edit-field-cancel, #delete-field-cancel').forEach(btn => {
    btn.addEventListener('click', () => {
      closeModal(addModal);
      closeModal(editModal);
      closeModal(deleteModal);
    });
  });

  // Event: Close modal on backdrop click
  [addModal, editModal, deleteModal].forEach(modal => {
    modal?.addEventListener('click', (ev) => {
      if (ev.target === modal) {
        closeModal(modal);
      }
    });
  });

  // Event: Close modal on Escape key
  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape') {
      closeModal(addModal);
      closeModal(editModal);
      closeModal(deleteModal);
    }
  });

  // Don't return early - continue to other page sections
}

const contactosRoot = document.getElementById('contactos-root');
const contactsTable = contactosRoot ? contactosRoot.querySelector('#contacts-table') : null;
const contactsEmptyMessage = contactosRoot ? contactosRoot.querySelector('#contacts-empty') : null;
const CONTACTS_API = contactosRoot ? contactosRoot.getAttribute('data-fetch-url') : null;
const contactsPageLimit = contactosRoot ? Number(contactosRoot.getAttribute('data-limit') || '300') : 300;
const CONTACT_ARCHIVE_URL_TEMPLATE = `{{ url_for('mailbox.mailbox_contact_archive', mailbox_id=mailbox_id, contact_id='__CONTACT__') }}`;
const CONTACT_UNARCHIVE_URL_TEMPLATE = `{{ url_for('mailbox.mailbox_contact_unarchive', mailbox_id=mailbox_id, contact_id='__CONTACT__') }}`;
const CONTACTS_ARCHIVED_API = `{{ url_for('mailbox.mailbox_contactos_archivados_list_json', mailbox_id=mailbox_id) }}`;
let contactsRefreshPromise = null;
let contactsArchivedRefreshPromise = null;
const docsEmptyMessage = document.getElementById('docs-empty');
const docsAddBtn = document.getElementById('docs-add-manual');
const contactsAddBtn = document.getElementById('contacts-add-manual');
const contactsArchivedToggleBtn = document.getElementById('contacts-view-archived');
const contactsArchivedPanel = document.getElementById('contacts-archived-panel');
const contactsArchivedTable = contactsArchivedPanel ? contactsArchivedPanel.querySelector('#contacts-archived-table') : null;
const contactsArchivedEmpty = document.getElementById('contacts-archived-empty');
const contactsArchivedCloseBtn = document.getElementById('contacts-archived-close');
const archivedContactsLabel = tContacts('archived_title', 'Archived contacts');
const contactsArchivedButtonLabel = contactsArchivedToggleBtn
  ? (contactsArchivedToggleBtn.textContent || archivedContactsLabel).trim() || archivedContactsLabel
  : archivedContactsLabel;

const panel = document.getElementById('sidepanel');
const drawer = document.getElementById('drawer');
const pdfFrame = document.getElementById('pdf-frame');
const closeBtn = document.getElementById('drawer-close');
const pagesList = document.getElementById('pages-list');
const PERF_METRICS_URL = {{ url_for('mailbox.mailbox_perf_metrics', mailbox_id = mailbox_id) | tojson }};
const PROCESSOR_IDENTITIES_URL = {{ url_for('home.api_get_processor_identities', processor_id = mailbox_id) | tojson }};

let processorIdentities = [];
async function loadProcessorIdentities() {
  try {
    const resp = await fetch(PROCESSOR_IDENTITIES_URL, { cache: 'no-store' });
    if (resp.ok) {
      const data = await resp.json();
      if (data && data.ok && Array.isArray(data.identities)) {
        processorIdentities = data.identities;
      }
    }
  } catch (e) { console.error('Error loading identities', e); }
}
loadProcessorIdentities();
if (panel) {
  panel.style.display = 'none';
  panel.setAttribute('hidden', '');
}

drawer.innerHTML = `
        <div class="drawer-header">
          <div class="drawer-title">
            <div id="drawer-title-main">{{ trans('drawer.invoice_details', default='Invoice details') }}</div>
            <div id="drawer-meta" class="drawer-meta"></div>
          </div>
          <div class="drawer-actions">
            <button id="drawer-view-pdf" class="btn ghost mobile-pdf-btn" type="button">{{ trans('drawer.view_pdf', default='View PDF') }}</button>
            <button id="drawer-save" class="btn save" type="button" style="display:none">{{ trans('drawer.save_record', default='Save') }}</button>
            <button id="drawer-primary" class="btn primary btn-create" type="button">{{ trans('drawer.create_record', default='Create record') }}</button>
          </div>
        </div>
        <div id="drawer-body" class="drawer-body">
          <div class="muted">{{ trans('drawer.select_row_hint', default='Select a row to view details.') }}</div>
        </div>
      `;

const drawerBody = drawer.querySelector('#drawer-body');
const primaryBtn = drawer.querySelector('#drawer-primary');
const saveBtn = drawer.querySelector('#drawer-save');
const viewPdfBtn = drawer.querySelector('#drawer-view-pdf');
const metaEl = drawer.querySelector('#drawer-meta');
const titleMain = drawer.querySelector('#drawer-title-main');
let drawerFeedbackEl = null;
let validationRunner = null;
let duplicateCheckRunner = null;
let duplicateCheckResult = null; // Stores { is_duplicate: bool, duplicates: [] }

if (viewPdfBtn) {
  viewPdfBtn.addEventListener('click', () => {
    if (currentPdfUrl) {
      window.open(currentPdfUrl, '_blank');
    }
  });
}

let closeTimer = null;
let currentPdfUrl = null;
let currentPage = 1;
let pdfLoadSession = 0;
let pendingPdfToken = null;

// Use shared state from mailbox.js
const state = window.mailboxState || {
  invoice: null,
  contact: null,
  context: null,
  row: null,
  validation: null,
  prefs: null,
  manual: {},
  dirty: {},
  activeFields: []
};

// Expose URL for drawerPerf in mailbox.js
window.PERF_METRICS_URL = PERF_METRICS_URL;
const drawerPerf = window.drawerPerf || {
  opened() { }, hydrated() { }, pdfVisible() { }, cancel() { }
};

if (pdfFrame) {
  pdfFrame.addEventListener('load', () => {
    if (!currentPdfUrl || !pendingPdfToken) {
      return;
    }
    const tokenAttr = pdfFrame.getAttribute('data-pdf-token');
    if (tokenAttr && tokenAttr === String(pendingPdfToken)) {
      pendingPdfToken = null;
      drawerPerf.pdfVisible();
    }
  });
}

const resetManualState = window.resetManualState || (() => { });

function setDrawerFeedback(message, type) {
  if (!drawerFeedbackEl) return;
  if (message) {
    drawerFeedbackEl.textContent = message;
    drawerFeedbackEl.setAttribute('data-visible', '1');
    if (type === 'error') {
      drawerFeedbackEl.style.color = '#dc2626';
      drawerFeedbackEl.style.fontWeight = '500';
    } else {
      drawerFeedbackEl.style.color = '';
      drawerFeedbackEl.style.fontWeight = '';
    }
    drawerFeedbackEl.scrollIntoView({ behavior: 'smooth', block: 'start' });
  } else {
    drawerFeedbackEl.textContent = '';
    drawerFeedbackEl.removeAttribute('data-visible');
    drawerFeedbackEl.style.color = '';
  }
}

function collectManualInvoicePayload() {
  const payload = {};
  if (!drawerBody) return payload;
  drawerBody.querySelectorAll('.kv-row input[name]').forEach((input) => {
    if (!input || !input.name) return;
    let raw = input.value;
    if (input.dataset && input.dataset.mask === 'date-ddmmyyyy') {
      raw = getDateInputSubmissionValue(input);
    }
    payload[input.name] = raw && raw.trim() ? raw.trim() : null;
  });
  return payload;
}

function collectContactFormValues() {
  const payload = {};
  if (!drawerBody) return payload;
  drawerBody.querySelectorAll('.contact-field-block .contact-input').forEach((input) => {
    if (!input || !input.name) return;
    const raw = input.value;
    payload[input.name] = raw && raw.trim() ? raw.trim() : null;
  });
  return payload;
}

function buildManualPdfSection() {
  const section = document.createElement('div');
  section.className = 'section manual-pdf-section';
  const pdfTitle = tDrawer('manual_pdf_title', 'PDF file');
  const pdfHint = tDrawer('manual_pdf_hint', 'You can manually attach the invoice PDF.');
  const pdfSelectLabel = tDrawer('manual_pdf_select', 'Select PDF');
  const pdfReplaceLabel = tDrawer('manual_pdf_replace', 'Replace PDF');
  const pdfRemoveLabel = tDrawer('manual_pdf_remove', 'Remove file');
  const pdfDefaultName = tDrawer('manual_pdf_default_name', 'document.pdf');
  const title = document.createElement('h3');
  title.textContent = pdfTitle;
  section.appendChild(title);
  const info = document.createElement('div');
  info.className = 'manual-pdf-info';
  section.appendChild(info);
  const actions = document.createElement('div');
  actions.className = 'manual-pdf-actions';
  section.appendChild(actions);
  const selectBtn = document.createElement('button');
  selectBtn.type = 'button';
  selectBtn.className = 'btn';
  actions.appendChild(selectBtn);
  const clearBtn = document.createElement('button');
  clearBtn.type = 'button';
  clearBtn.className = 'btn ghost';
  clearBtn.textContent = pdfRemoveLabel;
  actions.appendChild(clearBtn);
  const input = document.createElement('input');
  input.type = 'file';
  input.accept = '.pdf';
  input.hidden = true;
  section.appendChild(input);

  const sync = () => {
    if (state.manual.pdfFile) {
      info.classList.remove('muted');
      info.textContent = state.manual.pdfName || state.manual.pdfFile.name || pdfDefaultName;
      clearBtn.style.display = '';
      selectBtn.textContent = pdfReplaceLabel;
    } else {
      info.classList.add('muted');
      info.textContent = pdfHint;
      clearBtn.style.display = 'none';
      selectBtn.textContent = pdfSelectLabel;
    }
  };
  sync();

  selectBtn.addEventListener('click', () => input.click());
  input.addEventListener('change', () => {
    const file = input.files && input.files[0];
    if (!file) {
      return;
    }
    const name = file.name || '';
    const type = (file.type || '').toLowerCase();
    if (type !== 'application/pdf' && !name.toLowerCase().endsWith('.pdf')) {
      window.alert(tImport('invalid_pdf', 'Select a valid PDF file.'));
      input.value = '';
      return;
    }
    if (state.manual.pdfUrl) {
      try { URL.revokeObjectURL(state.manual.pdfUrl); } catch (e) { /* ignore */ }
    }
    state.manual.pdfFile = file;
    state.manual.pdfName = file.name || pdfDefaultName;
    state.manual.pdfUrl = URL.createObjectURL(file);
    setPDF(state.manual.pdfUrl);
    configurePrimaryButton();
    sync();
  });

  clearBtn.addEventListener('click', () => {
    if (state.manual.pdfUrl) {
      try { URL.revokeObjectURL(state.manual.pdfUrl); } catch (e) { /* ignore */ }
    }
    state.manual.pdfFile = null;
    state.manual.pdfName = '';
    state.manual.pdfUrl = null;
    input.value = '';
    setPDF(null);
    configurePrimaryButton();
    sync();
  });

  return section;
}

function updateManualContactCard(contact) {
  if (!drawerBody) return;
  const card = drawerBody.querySelector('.contact-card');
  if (!card) return;
  const nameEl = card.querySelector('.contact-name');
  const taxEl = card.querySelector('.contact-tax');
  const statusEl = card.querySelector('.contact-status');
  const verified = asBoolFlag(contact?.verified);
  if (nameEl) {
    nameEl.textContent = contact?.name || state.invoice?.contact_name || tDrawer('contact_name_missing', 'No name');
  }
  if (taxEl) {
    taxEl.textContent = contact?.tax_id || state.invoice?.contact_tax_id || '-';
  }
  card.classList.remove('ok', 'pending');
  card.classList.add(verified ? 'ok' : 'pending');
  if (statusEl) {
    statusEl.textContent = verified ? tDrawer('status_verified', 'Verified') : tDrawer('status_pending', 'Pending');
  }
}

function applyManualContact(contact) {
  const info = contact ? Object.assign({}, contact) : null;
  state.manual.contact = info;
  state.manual.contactId = info && info.id != null ? info.id : null;
  state.invoice = state.invoice || {};
  state.invoice.contact = info;
  if (info) {
    if (info.name) { state.invoice.contact_name = info.name; }
    if (info.tax_id) { state.invoice.contact_tax_id = info.tax_id; }
    if (info.id != null) { state.invoice.contact_id = info.id; }
  }
  updateManualContactCard(info || {});

  // Re-check duplicates when contact changes
  if (typeof scheduleDuplicateCheckRefresh === 'function') {
    scheduleDuplicateCheckRefresh();
  }

  configurePrimaryButton();
}

function shouldShowValidation() {
  return !!(state && state.validation);
}

const resetDirty = window.resetDirty || (() => { });

function markHeaderDirty(key, value, original) {
  if (!state.dirty) { resetDirty(); }
  const baseline = original ?? '';
  const current = value ?? '';
  if (current !== baseline) {
    state.dirty.header[key] = current;
  } else {
    delete state.dirty.header[key];
  }
  configurePrimaryButton();
  configureSaveButton();
}

function markItemDirty(line, key, value, original) {
  if (!state.dirty) { resetDirty(); }
  const lineKey = String(line ?? '');
  if (!lineKey) { return; }
  const baseline = original ?? '';
  const current = value ?? '';
  if (current !== baseline) {
    if (!state.dirty.items[lineKey]) { state.dirty.items[lineKey] = {}; }
    state.dirty.items[lineKey][key] = current;
  } else if (state.dirty.items[lineKey]) {
    delete state.dirty.items[lineKey][key];
    if (Object.keys(state.dirty.items[lineKey]).length === 0) {
      delete state.dirty.items[lineKey];
    }
  }
  configurePrimaryButton();
  configureSaveButton();
}

function markContactDirty(key, value, original) {
  if (!state.dirty) { resetDirty(); }
  const baseline = original ?? '';
  const current = value ?? '';
  if (current !== baseline) {
    state.dirty.contact[key] = current;
  } else {
    delete state.dirty.contact[key];
  }
  configurePrimaryButton();
  configureSaveButton();
}

function hasInvoiceDirty() {
  const headerDirty = state.dirty && Object.keys(state.dirty.header || {}).length > 0;
  const itemDirty = state.dirty && Object.keys(state.dirty.items || {}).some((line) => {
    const entry = state.dirty.items[line];
    return entry && Object.keys(entry).length > 0;
  });
  return headerDirty || itemDirty;
}

function hasContactDirty() {
  return state.dirty && Object.keys(state.dirty.contact || {}).length > 0;
}

function hasPendingChanges() {
  if (state.context === 'documents') {
    return hasInvoiceDirty();
  }
  if (state.context === 'contactos') {
    return hasContactDirty();
  }
  return false;
}

function openPanel() {
  if (!panel) return;
  if (closeTimer) {
    clearTimeout(closeTimer);
    closeTimer = null;
  }
  panel.removeAttribute('hidden');
  panel.style.display = 'flex';
  setDrawerFeedback('');
  requestAnimationFrame(() => {
    panel.classList.add('open');
    panel.setAttribute('aria-hidden', 'false');
    drawer.setAttribute('aria-hidden', 'false');
  });
}
function closePanel() {
  if (!panel) return;
  const closingContext = state ? state.context : null;
  panel.setAttribute('aria-hidden', 'true');
  panel.classList.remove('open');
  drawer.setAttribute('aria-hidden', 'true');
  drawer.removeAttribute('data-current-invoice');
  drawer.removeAttribute('data-current-contact');
  drawer.removeAttribute('data-context');
  setPDF(null);
  if (validationRunner && typeof validationRunner.reset === 'function') {
    validationRunner.reset();
  }
  if (duplicateCheckRunner && typeof duplicateCheckRunner.reset === 'function') {
    duplicateCheckRunner.reset();
  }
  duplicateCheckResult = null;
  drawerPerf.cancel();
  resetManualState();
  setDrawerFeedback('');
  state.invoice = null;
  state.contact = null;
  state.context = null;
  state.row = null;
  state.validation = null;
  state.prefs = null;
  state.createContactUrl = null;
  state.assignContactUrl = null;
  state.contactUpdateUrl = null;
  resetDirty();
  if (titleMain) {
    titleMain.textContent = tDrawer('invoice_details', 'Invoice details');
  }
  if (metaEl) {
    metaEl.textContent = '';
  }
  if (closeTimer) {
    clearTimeout(closeTimer);
  }
  const resetPanelAppearance = () => {
    if (!panel) return;
    panel.classList.remove('no-pdf');
    panel.classList.remove('contact-mode');
  };
  closeTimer = setTimeout(() => {
    if (panel) {
      resetPanelAppearance();
      panel.style.display = 'none';
      panel.setAttribute('hidden', '');
    }
  }, 260);
  if (closingContext === 'documents' || closingContext === 'importar') {
    window.setTimeout(() => {
      if (typeof refreshDocuments === 'function') {
        refreshDocuments({ silent: true });
      }
      if (closingContext === 'importar' && typeof refreshPending === 'function') {
        refreshPending();
      }
    }, 200);
  }
}
closeBtn?.addEventListener('click', () => {
  closePanel();
});

function frameSrcForPage(url, page) {
  const base = (url || '').split('#')[0];
  return base ? base + '#page=' + page + '&view=FitH&toolbar=1' : 'about:blank';
}

function highlightPage(page) {
  if (!pagesList) return;
  pagesList.querySelectorAll('.page-btn').forEach((btn) => {
    if (Number(btn.getAttribute('data-page')) === page) {
      btn.classList.add('active');
    } else {
      btn.classList.remove('active');
    }
  });
}

function clearPageList() {
  if (!pagesList) return;
  pagesList.innerHTML = '';
}

function renderPagesList(count) {
  if (!pagesList) return;
  pagesList.innerHTML = '';
  if (!count || count < 1) {
    clearPageList();
    return;
  }
  for (let i = 1; i <= count; i += 1) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'page-btn';
    btn.textContent = String(i);
    btn.setAttribute('data-page', String(i));
    btn.addEventListener('click', () => {
      goToPage(i);
    });
    pagesList.appendChild(btn);
  }
  highlightPage(currentPage);
}

async function loadPdfPages(url) {
  if (!pagesList) { return; }
  clearPageList();
  if (!url) {
    return;
  }
}

function goToPage(page) {
  if (!currentPdfUrl || !pdfFrame) { return; }
  currentPage = page;
  pdfFrame.src = frameSrcForPage(currentPdfUrl, currentPage);
  highlightPage(currentPage);
}

function setPDF(url) {
  currentPdfUrl = url || null;
  currentPage = 1;
  if (!pdfFrame) { return; }
  if (currentPdfUrl) {
    pdfLoadSession += 1;
    pendingPdfToken = pdfLoadSession;
    pdfFrame.setAttribute('data-pdf-token', String(pdfLoadSession));
    pdfFrame.src = frameSrcForPage(currentPdfUrl, currentPage);
    panel?.classList.remove('no-pdf');
    loadPdfPages(currentPdfUrl);
  } else {
    pendingPdfToken = null;
    pdfFrame.removeAttribute('data-pdf-token');
    pdfFrame.src = 'about:blank';
    panel?.classList.add('no-pdf');
    clearPageList();
  }
}

setPDF(null);

const FIELD_LABELS = {
  id: tFields('id', 'ID'),
  verified: tFields('verified', 'Verified'),
  invoice_number: tFields('invoice_number', 'Invoice number'),
  issue_date: tFields('issue_date', 'Issue date'),
  due_date: tFields('due_date', 'Due date'),
  language: tFields('language', 'Language'),
  doc_name: tFields('doc_name', 'Document name'),
  payment_method: tFields('payment_method', 'Payment method'),
  contact_name: tFields('contact_name', 'Contact name'),
  contact_tax_id: tFields('contact_tax_id', 'Tax ID'),
  contact_full_address: tFields('contact_full_address', 'Full address'),
  contact_address: tFields('contact_address', 'Address'),
  contact_city: tFields('contact_city', 'City'),
  contact_postal_code: tFields('contact_postal_code', 'Postal code'),
  contact_province: tFields('contact_province', 'Province'),
  contact_country: tFields('contact_country', 'Country'),
  contact_number: tFields('contact_number', 'Phone number'),
  contact_email: tFields('contact_email', 'Email'),
  net_worth: tFields('net_worth', 'Net amount'),
  total_vat: tFields('total_vat', 'Total VAT'),
  gross_worth: tFields('gross_worth', 'Gross total'),
  currency: tFields('currency', 'Currency'),
  description: tFields('description', 'Description'),
  discount_rate: tFields('discount_rate', 'Discount %'),
  net_price: tFields('net_price', 'Net unit price'),
  quantity: tFields('quantity', 'Quantity'),
  net_total: tFields('net_total', 'Net total cost'),
  vat_rate: tFields('vat_rate', 'VAT %'),
  gross_total: tFields('gross_total', 'Gross total cost'),
};

const FIELD_GROUP_LABELS = {
  invoice: tFields('group_invoice', 'Invoice'),
  contact: tFields('group_contact', 'Contact'),
  totals: tFields('group_totals', 'Totals'),
  items: tFields('group_items', 'Product list'),
};

const DEFAULT_FIELDS = {
  invoice: ['invoice_number', 'issue_date', 'due_date', 'language', 'doc_name', 'payment_method'],
  contact: ['contact_name', 'contact_tax_id', 'contact_full_address', 'contact_number', 'contact_email'],
  totals: ['net_worth', 'total_vat', 'gross_worth', 'currency'],
  items: ['description', 'net_price', 'quantity', 'discount_rate', 'net_total', 'vat_rate', 'gross_total'],
};

const REQUIRED_FIELDS = {
  invoice: [],
  contact: [],
  totals: [],
  items: [],
};

const fieldPrefStore = (() => {
  const requiredSets = Object.fromEntries(
    Object.entries(REQUIRED_FIELDS).map(([group, fields]) => [group, new Set(fields)])
  );
  let snapshot = null;

  async function fetchSnapshot() {
    try {
      const data = await loadFieldPrefs();
      const available = (data && typeof data === 'object' && data.available) || {};
      const selected = (data && typeof data === 'object' && data.selected) || {};
      snapshot = { available, selected, loadedAt: Date.now() };
    } catch (err) {
      snapshot = { available: {}, selected: {}, loadedAt: Date.now(), error: err };
    }
    return snapshot;
  }

  return {
    requiredSets,
    async ensure() {
      if (snapshot) {
        return snapshot;
      }
      return await fetchSnapshot();
    },
    getSnapshot() {
      return snapshot;
    },
    getRequired(group) {
      return requiredSets[group] || new Set();
    },
    getSelectedOrDefault(group) {
      const snap = snapshot || {};
      const list = snap.selected && Array.isArray(snap.selected[group]) ? snap.selected[group] : null;
      if (list && list.length) {
        return list.slice();
      }
      const fallback = DEFAULT_FIELDS[group] || [];
      return fallback.slice();
    },
    getAvailable(group) {
      const snap = snapshot || {};
      const list = snap.available && Array.isArray(snap.available[group]) ? snap.available[group] : null;
      return list ? list.slice() : [];
    },
    invalidate() {
      snapshot = null;
    },
  };
})();

const READONLY_KEYS = new Set(['id', 'id_user', 'verified', 'created_at', 'updated_at']);
const NUMERIC_KEYS = new Set(['net_worth', 'total_vat', 'gross_worth', 'discount_rate', 'net_price', 'quantity', 'net_total', 'vat_rate', 'gross_total']);

const CONTACT_FIELD_MAP = {
  contact_name: 'name',
  contact_tax_id: 'tax_id',
  contact_email: 'email',
  contact_number: 'contact_number',
  contact_address: 'address',
  contact_city: 'city',
  contact_postal_code: 'postal_code',
  contact_province: 'province',
  contact_country: 'country',
};

const CONTACT_ADDRESS_FIELDS = ['contact_address', 'contact_city', 'contact_postal_code', 'contact_province', 'contact_country'];

const CONTACT_PREF_CONFIG = {
  contact_name: { contactKey: 'name', editable: true, inputType: 'text', autocomplete: 'organization' },
  contact_tax_id: { contactKey: 'tax_id', editable: true, inputType: 'text', autocomplete: 'off' },
  contact_email: { contactKey: 'email', editable: true, inputType: 'email', autocomplete: 'email' },
  contact_number: { contactKey: 'contact_number', editable: true, inputType: 'tel', autocomplete: 'tel' },
  contact_address: { contactKey: 'address', editable: true, inputType: 'text', autocomplete: 'street-address' },
  contact_city: { contactKey: 'city', editable: true, inputType: 'text', autocomplete: 'address-level2' },
  contact_postal_code: { contactKey: 'postal_code', editable: true, inputType: 'text', autocomplete: 'postal-code' },
  contact_province: { contactKey: 'province', editable: true, inputType: 'text', autocomplete: 'address-level1' },
  contact_country: { contactKey: 'country', editable: true, inputType: 'text', autocomplete: 'country-name' },
  contact_full_address: {
    editable: false,
    valueGetter(contact) {
      const parts = CONTACT_ADDRESS_FIELDS.map((field) => {
        const target = CONTACT_FIELD_MAP[field];
        return target && contact ? contact[target] : '';
      });
      return formatFullAddress(parts);
    },
  },
};

const CONTACT_ADDRESS_CONTACT_KEYS = CONTACT_ADDRESS_FIELDS.map((prefKey) => {
  const cfg = CONTACT_PREF_CONFIG[prefKey];
  if (cfg && cfg.contactKey) {
    return cfg.contactKey;
  }
  return prefKey.replace(/^contact_/, '');
});



function keyLabel(key) {
  if (!key) return '';
  return FIELD_LABELS[key] || key.replace(/_/g, ' ');
}

function getInvoiceValue(invoice, key) {
  if (!invoice) return undefined;
  if (key === 'id_user') {
    const rawIdUser = invoice.id_user;
    if (rawIdUser !== null && rawIdUser !== undefined && rawIdUser !== '') {
      return rawIdUser;
    }
    if (Object.prototype.hasOwnProperty.call(invoice, 'id')) {
      return invoice.id;
    }
  }
  if (Object.prototype.hasOwnProperty.call(invoice, key)) {
    return invoice[key];
  }
  const contactKey = CONTACT_FIELD_MAP[key];
  if (contactKey) {
    const contact = invoice.contact || {};
    if (Object.prototype.hasOwnProperty.call(contact, contactKey)) {
      return contact[contactKey];
    }
  }
  // Also check custom_fields for custom extracted fields
  // Custom fields are stored with prefixes: invoice_*, contact_*, identity_*, totals_*
  const customFields = invoice.custom_fields;
  if (customFields && typeof customFields === 'object') {
    // Try with common prefixes
    const prefixes = ['invoice_', 'contact_', 'identity_', 'totals_', 'items_', ''];
    for (const prefix of prefixes) {
      const customKey = prefix + key;
      if (Object.prototype.hasOwnProperty.call(customFields, customKey)) {
        return customFields[customKey];
      }
    }
  }
  return undefined;
}

function setInvoiceValue(invoice, key, value) {
  if (!invoice) return;
  invoice[key] = value;
  const contactKey = CONTACT_FIELD_MAP[key];
  if (contactKey) {
    if (!invoice.contact) {
      invoice.contact = {};
    }
    invoice.contact[contactKey] = value;
  }
}

function asBoolFlag(value) {
  if (value === null || value === undefined) return false;
  if (typeof value === 'boolean') return value;
  if (typeof value === 'number') return value !== 0;
  if (typeof value === 'string') {
    const norm = value.trim().toLowerCase();
    if (!norm) return false;
    if (['true', '1', 'yes', 'si', 'sí', 'ok', 'verified', 't', 'y'].includes(norm)) return true;
    if (['false', '0', 'no', 'n', 'ko', 'pending', 'f'].includes(norm)) return false;
  }
  return false;
}

function formatTwoDecimals(val) {
  if (val === null || val === undefined || val === '') return '';
  const num = Number(val);
  return Number.isFinite(num) ? num.toFixed(2) : String(val);
}

const DATE_MASK_TEMPLATE = "__/__/____";
const DATE_MASK_POSITIONS = [0, 1, 3, 4, 6, 7, 8, 9];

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
  if (raw === DATE_MASK_TEMPLATE || /^_+\/_+\/_+$/.test(raw)) {
    return '';
  }
  if (/^\d{2}\/\d{2}\/\d{4}$/.test(raw)) {
    return raw;
  }
  const isoMatch = raw.match(/^(\d{4})[-\/\.](\d{2})[-\/\.](\d{2})/);
  if (isoMatch) {
    return `${isoMatch[3]}/${isoMatch[2]}/${isoMatch[1]}`;
  }
  const euroMatch = raw.match(/^(\d{2})[-\.](\d{2})[-\.](\d{4})/);
  if (euroMatch) {
    return `${euroMatch[1]}/${euroMatch[2]}/${euroMatch[3]}`;
  }
  const digits = raw.replace(/\D/g, "");
  if (digits.length === 8) {
    const dayFirst = digits.slice(0, 2);
    const monthFirst = digits.slice(2, 4);
    const yearFirst = digits.slice(4, 8);
    if (isValidDateParts(dayFirst, monthFirst, yearFirst)) {
      return `${dayFirst}/${monthFirst}/${yearFirst}`;
    }
    const yearAlt = digits.slice(0, 4);
    const monthAlt = digits.slice(4, 6);
    const dayAlt = digits.slice(6, 8);
    if (isValidDateParts(dayAlt, monthAlt, yearAlt)) {
      return `${dayAlt}/${monthAlt}/${yearAlt}`;
    }
  }
  return raw;
}

function isValidDateParts(dd, mm, yyyy) {
  const day = Number.parseInt(dd, 10);
  const month = Number.parseInt(mm, 10);
  const year = Number.parseInt(yyyy, 10);
  if (!Number.isFinite(day) || !Number.isFinite(month) || !Number.isFinite(year)) {
    return false;
  }
  const date = new Date(year, month - 1, day);
  return date.getFullYear() === year && (date.getMonth() + 1) === month && date.getDate() === day;
}

function extractDateDigits(value) {
  if (value === null || value === undefined) return '';
  return String(value).replace(/\D/g, '').slice(0, 8);
}

function dateDigitsToDisplay(digits) {
  const template = DATE_MASK_TEMPLATE.split('');
  const clean = (digits || '').replace(/\D/g, '').slice(0, 8);
  for (let i = 0; i < clean.length && i < DATE_MASK_POSITIONS.length; i += 1) {
    template[DATE_MASK_POSITIONS[i]] = clean[i];
  }
  return template.join('');
}

function dateDigitsToSubmission(digits) {
  const clean = (digits || '').replace(/\D/g, '');
  if (clean.length !== 8) {
    return '';
  }
  return `${clean.slice(0, 2)}/${clean.slice(2, 4)}/${clean.slice(4, 8)}`;
}

function updateDateInputDigits(input, nextDigits) {
  if (!input) return;
  const clean = (nextDigits || '').replace(/\D/g, '').slice(0, 8);
  input.dataset.dateDigits = clean;
  input.value = dateDigitsToDisplay(clean);
  requestAnimationFrame(() => {
    try {
      const nextPos = input.value.indexOf('_');
      const caret = nextPos === -1 ? input.value.length : nextPos;
      input.setSelectionRange(caret, caret);
    } catch (err) {
      /* ignore selection errors */
    }
  });
}

function getDateInputSubmissionValue(input) {
  if (!input || input.dataset.mask !== 'date-ddmmyyyy') {
    return input ? input.value : '';
  }
  return dateDigitsToSubmission(input.dataset.dateDigits || '');
}

function formatDisplayValue(key, value) {
  if (key === 'id_user') {
    return formatInvoiceIdValue(value);
  }
  if (key === 'verified') {
    return boolLabel(asBoolFlag(value));
  }
  if (key === 'issue_date' || key === 'due_date') {
    const normalized = normalizeDateString(value);
    return normalized || '-';
  }
  if (value === null || value === undefined || value === '') {
    return '-';
  }
  return String(value);
}

function formatFullAddress(parts) {
  return parts
    .map((part) => (part === null || part === undefined) ? '' : String(part).trim())
    .filter((part) => part.length > 0)
    .join(', ');
}

function parseAddressInput(value) {
  const pieces = (value || '').split(',').map((part) => part.trim());
  while (pieces.length < CONTACT_ADDRESS_FIELDS.length) {
    pieces.push('');
  }
  return pieces.slice(0, CONTACT_ADDRESS_FIELDS.length);
}

function makeAddressRow(label, invoice, statusMap) {
  const row = document.createElement('div');
  row.className = 'kv-row';
  row.setAttribute('data-field', 'contact_full_address');
  const statuses = CONTACT_ADDRESS_FIELDS.map((field) => statusMap?.[field]).filter(Boolean);
  if (shouldShowValidation()) {
    if (statuses.includes('fail')) {
      row.classList.add('fail');
    } else if (statuses.length && statuses.every((s) => s === 'ok')) {
      row.classList.add('ok');
    }
  }
  const k = document.createElement('div');
  k.className = 'kv-key';
  k.textContent = label;
  const v = document.createElement('div');
  v.className = 'kv-val';
  const initialParts = CONTACT_ADDRESS_FIELDS.map((field) => {
    const val = getInvoiceValue(invoice, field);
    return (val === null || val === undefined) ? '' : String(val);
  });
  const textarea = document.createElement('textarea');
  textarea.name = 'contact_full_address';
  textarea.rows = 2;
  textarea.value = formatFullAddress(initialParts);
  textarea.dataset.original = JSON.stringify(initialParts);

  function baselineParts() {
    try {
      const parsed = JSON.parse(textarea.dataset.original || '[]');
      if (Array.isArray(parsed) && parsed.length === CONTACT_ADDRESS_FIELDS.length) {
        return parsed.map((val) => (val === null || val === undefined) ? '' : String(val));
      }
    } catch (e) { /* ignore */ }
    return initialParts.slice();
  }
  if (state.context === 'documents' || state.context === 'importar') {
    const handle = () => {
      const newParts = parseAddressInput(textarea.value);
      const originalParts = baselineParts();
      CONTACT_ADDRESS_FIELDS.forEach((field, idx) => {
        const originalVal = originalParts[idx] ?? '';
        const currentVal = newParts[idx] ?? '';
        markHeaderDirty(field, currentVal, originalVal);
      });
    };
    textarea.addEventListener('input', handle);
    textarea.addEventListener('change', handle);
  } else {
    textarea.addEventListener('blur', async (ev) => {
      const newParts = parseAddressInput(ev.target.value);
      const payload = {};
      CONTACT_ADDRESS_FIELDS.forEach((field, idx) => {
        payload[field] = newParts[idx] ?? '';
      });
      try {
        const res = await saveFields(payload);
        const invUp = (res && res.invoice) || {};
        const updatedParts = CONTACT_ADDRESS_FIELDS.map((field, idx) => {
          const candidate = getInvoiceValue(invUp, field);
          const nextVal = (candidate !== undefined && candidate !== null) ? String(candidate) : (payload[field] ?? '');
          setInvoiceValue(invoice, field, nextVal);
          return nextVal;
        });
        const normalized = updatedParts.map((v) => (v === null || v === undefined) ? '' : String(v));
        textarea.value = formatFullAddress(normalized);
        textarea.dataset.original = JSON.stringify(normalized);
        if (typeof saveFields._updateRow === 'function') {
          saveFields._updateRow(invUp);
        }
      } catch (err) {
        textarea.value = formatFullAddress(baselineParts());
      }
    });
  }
  v.appendChild(textarea);
  row.appendChild(k);
  row.appendChild(v);
  return row;
}

function makeRow(label, key, invoice, statusMap, editable = true) {
  if (key === 'contact_full_address') {
    return makeAddressRow(label, invoice, statusMap);
  }
  const row = document.createElement('div');
  row.className = 'kv-row';
  row.setAttribute('data-field', key);
  const stateKey = statusMap?.[key];
  if (shouldShowValidation()) {
    if (stateKey === 'ok') row.classList.add('ok');
    if (stateKey === 'fail') row.classList.add('fail');
  }
  const k = document.createElement('div');
  k.className = 'kv-key';
  k.textContent = label;
  const v = document.createElement('div');
  v.className = 'kv-val';
  const rawValue = getInvoiceValue(invoice, key);
  const formatted = formatDisplayValue(key, rawValue);
  if (editable && !READONLY_KEYS.has(key)) {
    if (key === 'issue_date' || key === 'due_date') {
      const input = document.createElement('input');
      input.type = 'text';
      input.name = key;
      input.maxLength = 10;
      input.inputMode = 'numeric';
      input.autocomplete = 'off';
      input.placeholder = tDrawer('date_placeholder', 'dd/mm/yyyy');
      input.dataset.mask = 'date-ddmmyyyy';
      const normalizedInitial = normalizeDateString(rawValue);
      const initialDigits = extractDateDigits(normalizedInitial);
      updateDateInputDigits(input, initialDigits);
      if (!initialDigits) {
        input.value = DATE_MASK_TEMPLATE;
      }
      const initialSubmission = dateDigitsToSubmission(initialDigits);
      input.dataset.original = initialSubmission || '';
      const handleDirty = () => {
        markHeaderDirty(key, getDateInputSubmissionValue(input), input.dataset.original);
      };
      input.addEventListener('keydown', (event) => {
        if (event.metaKey || event.ctrlKey) {
          return;
        }
        if (event.key === 'Backspace') {
          event.preventDefault();
          const current = input.dataset.dateDigits || '';
          updateDateInputDigits(input, current.slice(0, -1));
          handleDirty();
          return;
        }
        if (event.key === 'Delete') {
          event.preventDefault();
          updateDateInputDigits(input, '');
          handleDirty();
          return;
        }
        if (/^[0-9]$/.test(event.key)) {
          event.preventDefault();
          const current = input.dataset.dateDigits || '';
          if (current.length >= 8) {
            return;
          }
          updateDateInputDigits(input, `${current}${event.key}`);
          handleDirty();
          return;
        }
        if (['Tab', 'ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End', 'Shift', 'Alt', 'Enter'].includes(event.key)) {
          return;
        }
        event.preventDefault();
      });
      input.addEventListener('paste', (event) => {
        event.preventDefault();
        const text = (event.clipboardData || window.clipboardData)?.getData('text') || '';
        const normalized = normalizeDateString(text);
        const digits = extractDateDigits(normalized);
        updateDateInputDigits(input, digits);
        handleDirty();
      });
      input.addEventListener('focus', () => {
        requestAnimationFrame(() => {
          try {
            const value = input.value || '';
            const idx = value.indexOf('_');
            const pos = idx === -1 ? value.length : idx;
            input.setSelectionRange(pos, pos);
          } catch (err) {
            /* ignore selection errors */
          }
        });
      });
      if (state.context === 'documents' || state.context === 'importar' || state.context === 'documents-new') {
        // Dirty tracking handled by handleDirty via key/paste events.
      } else {
        input.addEventListener('blur', async () => {
          const submission = getDateInputSubmissionValue(input);
          try {
            const res = await saveFields({ [key]: submission || null });
            const invUp = (res && res.invoice) || {};
            const updatedVal = getInvoiceValue(invUp, key);
            const nextNormalized = normalizeDateString(updatedVal || submission);
            const nextDigits = extractDateDigits(nextNormalized);
            setInvoiceValue(invoice, key, nextNormalized || null);
            updateDateInputDigits(input, nextDigits);
            const nextSubmission = dateDigitsToSubmission(nextDigits) || '';
            input.dataset.original = nextSubmission;
            if (typeof saveFields._updateRow === 'function') {
              saveFields._updateRow(invUp);
            }
            markHeaderDirty(key, nextSubmission, input.dataset.original);
          } catch (err) {
            const rollbackDigits = extractDateDigits(input.dataset.original || '');
            updateDateInputDigits(input, rollbackDigits);
          }
        });
      }
      if (shouldShowValidation()) {
        if (stateKey === 'ok') {
          input.classList.add('ok');
        } else if (stateKey === 'fail') {
          input.classList.add('fail');
        }
      }
      v.appendChild(input);
    } else {
      const input = document.createElement('input');
      input.type = 'text';
      input.name = key;
      let initialValue = (rawValue === null || rawValue === undefined) ? '' : String(rawValue);

      if (NUMERIC_KEYS.has(key)) {
        initialValue = formatTwoDecimals(initialValue);
      }

      input.value = initialValue;
      input.dataset.original = initialValue;
      if (state.context === 'documents' || state.context === 'importar' || state.context === 'documents-new') {
        const handle = () => {
          markHeaderDirty(key, input.value, input.dataset.original);
        };
        input.addEventListener('input', handle);
        input.addEventListener('change', handle);

        // Re-check duplicates when invoice_number changes
        if (key === 'invoice_number') {
          const handleDuplicateCheck = debounce(() => {
            if (state.invoice && state.invoice.id) {
              state.invoice.invoice_number = input.value;
              scheduleDuplicateCheckRefresh();
            }
          }, 800);
          input.addEventListener('input', handleDuplicateCheck);
        }
      } else {
        input.addEventListener('blur', async (ev) => {
          const newVal = ev.target.value;
          try {
            const res = await saveFields({ [key]: newVal });
            const invUp = (res && res.invoice) || {};
            const updatedVal = getInvoiceValue(invUp, key);
            const nextVal = (updatedVal !== undefined) ? updatedVal : newVal;
            setInvoiceValue(invoice, key, nextVal);
            let normalized = (nextVal === null || nextVal === undefined) ? '' : String(nextVal);
            if (NUMERIC_KEYS.has(key)) {
              normalized = formatTwoDecimals(normalized);
            }
            ev.target.value = normalized;
            ev.target.dataset.original = normalized;
            if (typeof saveFields._updateRow === 'function') {
              saveFields._updateRow(invUp);
            }
          } catch (err) {
            if (err.code === 'duplicate_invoice_number') {
              if (typeof setDrawerFeedback === 'function') {
                setDrawerFeedback(tDrawer('invoice_duplicate_error', 'Ya existe una factura con este número'), 'error');
              }
            }
            ev.target.value = input.dataset.original ?? '';
          }
        });
      }
      if (shouldShowValidation()) {
        if (stateKey === 'ok') {
          input.classList.add('ok');
        } else if (stateKey === 'fail') {
          input.classList.add('fail');
        }
      }
      v.appendChild(input);
    }
  } else {
    v.textContent = formatted;
  }
  row.appendChild(k);
  row.appendChild(v);
  return row;
}

function buildHeader(invoice, prefs, validation, context) {
  const frag = document.createDocumentFragment();
  const statusMap = (validation && validation.header) || {};
  const meta = document.createElement('div');
  meta.className = 'section meta';
  meta.setAttribute('data-validation-state', 'ready');
  meta.appendChild(makeRow(keyLabel('id'), 'id_user', invoice, statusMap, false));
  meta.appendChild(makeRow(keyLabel('verified'), 'verified', invoice, statusMap, false));
  frag.appendChild(meta);
  const selected = (prefs && prefs.selected) || {};
  const showContactFields = !(context === 'importar' || context === 'documents' || context === 'documents-new');
  const groups = showContactFields ? ['invoice', 'contact', 'totals'] : ['invoice', 'totals'];
  groups.forEach((groupKey) => {
    const hasSelection = Array.isArray(selected[groupKey]) && selected[groupKey].length;
    const baseKeys = hasSelection ? selected[groupKey] : fieldPrefStore.getSelectedOrDefault(groupKey);
    const sanitizedKeys = (baseKeys || []).filter((key) => key && key !== 'id_user');
    const requiredSet = fieldPrefStore.getRequired(groupKey);
    const requiredKeys = sanitizedKeys.filter((key) => requiredSet.has(key));
    const orderedKeys = requiredKeys.concat(sanitizedKeys.filter((key) => !requiredSet.has(key)));
    const finalKeys = (orderedKeys || []).filter((key) => {
      if (groupKey !== 'contact') {
        return true;
      }
      return !CONTACT_ADDRESS_FIELDS.includes(key);
    });
    if (!finalKeys || !finalKeys.length) return;
    const section = document.createElement('div');
    section.className = 'section';
    section.setAttribute('data-validation-state', 'ready');
    const title = document.createElement('h3');
    title.textContent = FIELD_GROUP_LABELS[groupKey] || keyLabel(groupKey);
    section.appendChild(title);
    finalKeys.forEach((key) => {
      const editable = !READONLY_KEYS.has(key);
      section.appendChild(makeRow(keyLabel(key), key, invoice, statusMap, editable));
    });
    frag.appendChild(section);
  });
  if (context === 'importar' || context === 'documents' || context === 'documents-new') {
    const identityContent = buildIdentitySection(invoice);
    if (identityContent) {
      frag.appendChild(identityContent);
    }
    frag.appendChild(buildContactSection(invoice));
  }
  return frag;
}

function buildItems(invoice, prefs, validationItems) {
  const wrap = document.createElement('div');
  wrap.className = 'section';
  wrap.classList.add('items-section');
  wrap.setAttribute('data-validation-state', 'ready');
  const title = document.createElement('h3');
  const items = invoice._items || [];
  title.textContent = formatText(tDrawer('items_count_label', 'Product list ({count})'), { count: items.length });
  wrap.appendChild(title);
  const baseItemFields = (
    prefs &&
    prefs.selected &&
    Array.isArray(prefs.selected.items) &&
    prefs.selected.items.length
  ) ? prefs.selected.items : fieldPrefStore.getSelectedOrDefault('items');
  const itemFields = baseItemFields.filter((key) => key && key !== 'line_number');
  const effectiveItemFields = itemFields.length ? itemFields : DEFAULT_FIELDS.items;
  if (items.length === 0) {
    const empty = document.createElement('div');
    empty.className = 'muted';
    empty.textContent = tDrawer('items_empty', 'No detail lines.');
    wrap.appendChild(empty);
    return wrap;
  }
  items.forEach((item, idx) => {
    const box = document.createElement('div');
    box.className = 'item-box';
    const header = document.createElement('div');
    header.className = 'muted';
    header.style.marginBottom = '6px';
    header.textContent = formatText(tDrawer('item_line_label', 'Line {number}'), { number: (item.line_number ?? '-') });
    box.appendChild(header);
    const statusMap = (validationItems && validationItems[idx]) || {};
    effectiveItemFields.forEach((key) => {
      const row = document.createElement('div');
      row.className = 'kv-row';
      if (shouldShowValidation()) {
        if (statusMap[key] === 'ok') { row.classList.add('ok'); }
        else if (statusMap[key] === 'fail') { row.classList.add('fail'); }
      }
      const k = document.createElement('div');
      k.className = 'kv-key';
      k.textContent = keyLabel(key);
      const v = document.createElement('div');
      v.className = 'kv-val';
      const input = document.createElement('input');
      input.type = 'text';
      input.name = key;
      const lineId = (item.line_number !== undefined && item.line_number !== null) ? item.line_number : idx;
      // Get value: first try direct property, then check custom_fields JSONB
      let initialValue = item[key];
      if (initialValue === undefined || initialValue === null || initialValue === '') {
        // Check custom_fields (where custom item fields are stored)
        const customFields = item.custom_fields || {};
        initialValue = customFields[key] ?? '';
      }
      initialValue = initialValue ?? '';

      if (NUMERIC_KEYS.has(key)) {
        initialValue = formatTwoDecimals(initialValue);
      }

      input.value = initialValue;
      input.dataset.original = initialValue;
      input.dataset.line = String(lineId);
      if (state.context === 'documents' || state.context === 'importar' || state.context === 'documents-new') {
        const handle = () => {
          markItemDirty(lineId, key, input.value, input.dataset.original);
        };
        input.addEventListener('input', handle);
        input.addEventListener('change', handle);
      } else {
        input.addEventListener('blur', async (ev) => {
          try {
            const res = await saveItemFields(item.line_number, { [key]: ev.target.value });
            const up = (res && res.item) || {};
            // Check if value is in direct property or in custom_fields
            let foundValue = null;
            let hasValue = false;
            if (Object.prototype.hasOwnProperty.call(up, key)) {
              foundValue = up[key];
              hasValue = true;
              item[key] = foundValue;
            } else if (up.custom_fields && Object.prototype.hasOwnProperty.call(up.custom_fields, key)) {
              // Custom field - stored in custom_fields JSONB
              foundValue = up.custom_fields[key];
              hasValue = true;
              // Update local item's custom_fields
              if (!item.custom_fields) item.custom_fields = {};
              item.custom_fields[key] = foundValue;
            }

            if (hasValue) {
              let nextVal = foundValue ?? '';
              if (NUMERIC_KEYS.has(key)) {
                nextVal = formatTwoDecimals(nextVal);
              }
              ev.target.value = nextVal;
              ev.target.dataset.original = nextVal;
            } else {
              // Fallback: store locally
              const BASE_ITEM_FIELDS = new Set(['description', 'quantity', 'net_price', 'discount_rate', 'net_total', 'vat_rate', 'gross_total']);
              if (BASE_ITEM_FIELDS.has(key)) {
                item[key] = ev.target.value;
              } else {
                if (!item.custom_fields) item.custom_fields = {};
                item.custom_fields[key] = ev.target.value;
              }
              let nextVal = ev.target.value ?? '';
              if (NUMERIC_KEYS.has(key)) {
                nextVal = formatTwoDecimals(nextVal);
              }
              ev.target.dataset.original = nextVal;
              // If we formatted it, update the input too
              if (nextVal !== ev.target.value) {
                ev.target.value = nextVal;
              }
            }
          } catch (e) { /* ignore */ }
        });
      }
      if (shouldShowValidation()) {
        if (statusMap[key] === 'ok') {
          input.classList.add('ok');
        } else if (statusMap[key] === 'fail') {
          input.classList.add('fail');
        }
      }
      v.appendChild(input);
      row.appendChild(k);
      row.appendChild(v);
      box.appendChild(row);
    });
    wrap.appendChild(box);
  });
  return wrap;
}

function formatShortDate(value) {
  if (!value) return '-';
  const date = (value instanceof Date) ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return '-';
  const yy = String(date.getFullYear()).slice(-2);
  const mm = String(date.getMonth() + 1).padStart(2, '0');
  const dd = String(date.getDate()).padStart(2, '0');
  return `${yy}/${mm}/${dd}`;
}

function buildContactView(contact, prefs) {
  const frag = document.createDocumentFragment();
  const section = document.createElement('div');
  section.className = 'section contact-detail';
  const title = document.createElement('h3');
  title.textContent = tDrawer('contact_info_title', 'Contact information');
  section.appendChild(title);
  const content = document.createElement('div');
  content.className = 'contact-lines';
  section.appendChild(content);

  const safeContact = contact || {};
  const prefKeys = resolveContactPreferenceKeys(prefs);
  const orderedKeys = Array.isArray(prefKeys) && prefKeys.length ? prefKeys.slice() : DEFAULT_FIELDS.contact.slice();
  const showFullAddress = orderedKeys.includes('contact_full_address');
  const layout = [];
  const seen = new Set();

  function pushLine(id, rawFields, split = false) {
    const normalized = [];
    (rawFields || []).forEach((field) => {
      if (!field) return;
      const contactKey = field.contactKey || field.key;
      if (!contactKey) return;
      const token = `${contactKey}|${field.key || contactKey}`;
      if (seen.has(token)) return;
      seen.add(token);
      normalized.push(field);
    });
    if (!normalized.length) return;
    layout.push({ id, fields: normalized, split: !!split });
  }

  function createStaticField(opts) {
    const base = Object.assign({}, opts || {});
    if (!base.contactKey) {
      base.contactKey = base.key;
    }
    base.editable = false;
    return base;
  }

  function createPrefField(prefKey) {
    const cfg = CONTACT_PREF_CONFIG[prefKey] || {};
    let contactKey = cfg.contactKey;
    if (!contactKey) {
      if (prefKey === 'contact_full_address') {
        contactKey = prefKey;
      } else if (prefKey && prefKey.startsWith('contact_')) {
        contactKey = prefKey.slice('contact_'.length);
      } else {
        contactKey = prefKey;
      }
    }
    return {
      key: prefKey,
      contactKey,
      label: FIELD_LABELS[prefKey] || keyLabel(prefKey),
      editable: cfg.editable !== false,
      type: cfg.inputType || 'text',
      autocomplete: cfg.autocomplete,
      valueGetter(contactData) {
        if (typeof cfg.valueGetter === 'function') {
          return cfg.valueGetter(contactData || {});
        }
        if (contactData && Object.prototype.hasOwnProperty.call(contactData, contactKey)) {
          return contactData[contactKey];
        }
        if (contactData && Object.prototype.hasOwnProperty.call(contactData, prefKey)) {
          return contactData[prefKey];
        }
        return undefined;
      },
    };
  }

  pushLine('id', [createStaticField({ key: 'id', label: 'ID', contactKey: 'id' })]);

  orderedKeys.forEach((prefKey) => {
    if (!prefKey) return;
    if (prefKey === 'contact_full_address') {
      const descriptor = createPrefField(prefKey);
      descriptor.editable = false;
      pushLine('full-address', [descriptor]);
      if (showFullAddress) {
        pushLine('address', [
          createPrefField('contact_address'),
          createPrefField('contact_postal_code'),
        ], true);
        pushLine('location', [
          createPrefField('contact_city'),
          createPrefField('contact_province'),
          createPrefField('contact_country'),
        ], true);
      }
      return;
    }
    if (CONTACT_ADDRESS_FIELDS.includes(prefKey)) {
      if (showFullAddress) {
        return;
      }
      pushLine(prefKey, [createPrefField(prefKey)]);
      return;
    }
    pushLine(prefKey, [createPrefField(prefKey)]);
  });

  pushLine('created_at', [createStaticField({ key: 'created_at', label: tContacts('creation_date', 'Creation date'), contactKey: 'created_at', formatter: formatShortDate, dataset: { format: 'short-date' } })]);
  pushLine('updated_at', [createStaticField({ key: 'updated_at', label: tContacts('updated_date', 'Last updated'), contactKey: 'updated_at', formatter: formatShortDate, dataset: { format: 'short-date' } })]);

  layout.forEach((line) => {
    const lineEl = document.createElement('div');
    lineEl.className = 'contact-line';
    if (line.id) {
      lineEl.setAttribute('data-line', line.id);
    }
    if (line.split && line.fields.length > 1) {
      lineEl.classList.add('split');
    }

    line.fields.forEach((field) => {
      const contactKey = field.contactKey || field.key;
      if (!contactKey) return;
      const block = document.createElement('div');
      block.className = 'contact-field-block';
      block.setAttribute('data-field', contactKey);
      if (field.dataset) {
        Object.entries(field.dataset).forEach(([k, v]) => {
          block.setAttribute(`data-${k}`, v);
        });
      }

      const labelEl = document.createElement('label');
      labelEl.textContent = field.label || keyLabel(field.key || contactKey);
      block.appendChild(labelEl);

      const raw = (typeof field.valueGetter === 'function')
        ? field.valueGetter(safeContact)
        : (Object.prototype.hasOwnProperty.call(safeContact, contactKey)
          ? safeContact[contactKey]
          : safeContact[field.key]);
      const normalized = (raw === null || raw === undefined) ? '' : String(raw);

      if (field.editable) {
        const input = document.createElement('input');
        input.type = field.type || 'text';
        input.name = contactKey;
        input.className = 'contact-input';
        if (field.autocomplete) { input.autocomplete = field.autocomplete; }
        input.value = normalized;
        input.dataset.original = normalized;
        const handle = () => markContactDirty(contactKey, input.value, input.dataset.original);
        input.addEventListener('input', handle);
        input.addEventListener('change', handle);
        block.appendChild(input);
      } else {
        const displayEl = document.createElement('div');
        displayEl.className = 'contact-field-static';
        let display = normalized;
        if (field.formatter) {
          display = field.formatter(raw);
        }
        if (display === null || display === undefined || display === '') {
          display = '-';
        }
        displayEl.textContent = String(display);
        block.appendChild(displayEl);
      }

      lineEl.appendChild(block);
    });

    content.appendChild(lineEl);
  });

  frag.appendChild(section);
  return frag;
}

function updateContactFieldValue(field, value) {
  if (!drawerBody) return;
  const block = drawerBody.querySelector(`.contact-field-block[data-field="${field}"]`);
  const normalized = (value === null || value === undefined) ? '' : String(value);
  if (block) {
    const input = block.querySelector('.contact-input');
    if (input) {
      input.value = normalized;
      input.dataset.original = normalized;
    } else {
      const displayEl = block.querySelector('.contact-field-static');
      if (displayEl) {
        const format = block.getAttribute('data-format');
        let display = normalized;
        if (format === 'short-date') {
          display = formatShortDate(value);
        }
        if (display === null || display === undefined || display === '') {
          display = '-';
        }
        displayEl.textContent = String(display);
      }
    }
  }
  if (CONTACT_ADDRESS_CONTACT_KEYS.includes(field)) {
    const derivedBlock = drawerBody.querySelector('.contact-field-block[data-field="contact_full_address"]');
    if (derivedBlock) {
      const displayEl = derivedBlock.querySelector('.contact-field-static');
      if (displayEl) {
        const sourceContact = (state && state.contact) || {};
        const parts = CONTACT_ADDRESS_CONTACT_KEYS.map((keyName) => {
          if (sourceContact && Object.prototype.hasOwnProperty.call(sourceContact, keyName)) {
            const part = sourceContact[keyName];
            return part === null || part === undefined ? '' : String(part);
          }
          const inputEl = drawerBody.querySelector(`.contact-field-block[data-field="${keyName}"] .contact-input`);
          if (inputEl) {
            return inputEl.value || '';
          }
          return '';
        });
        const formatted = formatFullAddress(parts);
        displayEl.textContent = formatted ? formatted : '-';
      }
    }
  }
}

async function saveFields(obj) {
  if (!saveFields._url) return;
  const resp = await csrfFetch(saveFields._url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(obj) });
  if (!resp.ok) {
    const data = await resp.json().catch(() => ({}));
    const err = new Error(data.message || (data.error === 'duplicate_invoice_number' ? 'Factura duplicada' : 'save failed'));
    err.code = data.error;
    throw err;
  }
  return await resp.json();
}

async function saveItemFields(line, obj) {
  if (!saveItemFields._tpl_current) return;
  const url = saveItemFields._tpl_current.replace('__LINE__', encodeURIComponent(String(line)));
  const resp = await csrfFetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(obj) });
  if (!resp.ok) throw new Error('save item failed');
  return await resp.json();
}

async function saveContactFields(obj) {
  if (!state.contactUpdateUrl) throw new Error('contact update unavailable');
  const resp = await csrfFetch(state.contactUpdateUrl, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(obj) });
  if (!resp.ok) throw new Error('contact update failed');
  return await resp.json();
}

function normalizeContactStatus(value) {
  if (value === null || value === undefined) return null;
  if (typeof value === 'string') {
    const v = value.trim().toLowerCase();
    if (!v) return null;
    if (['pending', 'false', 'ko', '0', 'no', 'n', 'f'].includes(v)) return 'pending';
    if (['ok', 'verified', 'true', 'sí', 'si', '1', 'yes', 'y', 't'].includes(v)) return 'ok';
    return v;
  }
  return asBoolFlag(value) ? 'ok' : 'pending';
}

function isContactVerified(invoice) {
  if (!invoice) return false;
  const contact = invoice.contact || {};
  const status = contact.verified ?? invoice.contact_verified;
  return normalizeContactStatus(status) === 'ok';
}

function getContactInitialValues(invoice) {
  const info = invoice || {};
  const type = ((info.type_invoice || '') + '').toLowerCase();
  const prefix = (type === 'sale') ? 'buyer' : 'seller';
  const fallback = {};
  const keys = ['name', 'tax_id', 'address', 'city', 'postal_code', 'province', 'country', 'email', 'contact_number'];
  keys.forEach((key) => {
    const invoiceKey = prefix + '_' + key;
    if (info[invoiceKey] !== undefined && info[invoiceKey] !== null) {
      fallback[key] = info[invoiceKey];
    }
  });
  if (info.contact_name && fallback.name === undefined) {
    fallback.name = info.contact_name;
  }
  if (info.contact_tax_id && fallback.tax_id === undefined) {
    fallback.tax_id = info.contact_tax_id;
  }
  const contact = info.contact || {};

  // Include custom_fields values at the top level
  const customFields = contact.custom_fields || {};

  const base = Object.assign({}, fallback, contact, customFields);
  const out = {};
  Object.keys(base).forEach((key) => {
    // Skip nested objects like custom_fields
    if (key === 'custom_fields') return;
    const val = base[key];
    if (val === null || val === undefined) return;
    if (typeof val === 'object') return; // Skip nested objects
    out[key] = (typeof val === 'number') ? String(val) : String(val);
  });
  return out;
}

function createContactEditor(invoice, contact) {
  const root = document.createElement('div');
  root.className = 'contact-editor';
  root.hidden = true;
  const form = document.createElement('form');
  form.className = 'contact-form';
  root.appendChild(form);

  // Use dynamic fields from cache, or fallback to defaults
  // The cache is populated by loadContactFields() called during page init
  let fields = _contactFieldsCache;
  if (!fields || !fields.length) {
    // Fallback to mandatory-only fields if cache is empty
    fields = DEFAULT_CONTACT_FIELDS;
  }

  // Apply localized labels if available (from DRAWER_I18N)
  const localizedLabelMap = {
    'name': tDrawer('contact_name_label', 'Name'),
    'tax_id': tDrawer('contact_tax_id_label', 'Tax ID'),
    'email': tDrawer('contact_email_label', 'Email'),
    'contact_number': tDrawer('contact_phone_label', 'Phone'),
    'address': tDrawer('contact_address_label', 'Address'),
    'city': tDrawer('contact_city_label', 'City'),
    'postal_code': tDrawer('contact_postal_code_label', 'Postal code'),
    'province': tDrawer('contact_province_label', 'Province'),
    'country': tDrawer('contact_country_label', 'Country'),
  };

  // Map fields to the format expected by the form builder
  fields = fields.map(f => ({
    key: f.key,
    label: localizedLabelMap[f.key] || f.label || f.key.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase()),
    type: f.type || 'text',
    required: f.required || false,
    autocomplete: f.autocomplete || 'off',
    is_custom: f.is_custom || false,
    description: f.description || '',
  }));

  const inputs = {};
  const initialValues = getContactInitialValues(invoice);
  const errorEl = document.createElement('div');
  errorEl.className = 'contact-error';
  errorEl.style.display = 'none';
  form.appendChild(errorEl);
  const suggestionsBox = document.createElement('div');
  suggestionsBox.className = 'contact-suggestions';
  suggestionsBox.hidden = true;
  const suggestionsTitle = document.createElement('div');
  suggestionsTitle.className = 'contact-suggestions-title';
  suggestionsTitle.textContent = tDrawer('matches_title', 'Matches with verified contacts');
  const suggestionsHelp = document.createElement('div');
  suggestionsHelp.className = 'contact-suggestions-help';
  const defaultHelpText = tDrawer('matches_help', 'Select a match to assign it directly to the invoice.');
  suggestionsHelp.textContent = defaultHelpText;
  const suggestionsList = document.createElement('div');
  suggestionsList.className = 'contact-suggestions-list';
  suggestionsBox.appendChild(suggestionsTitle);
  suggestionsBox.appendChild(suggestionsHelp);
  suggestionsBox.appendChild(suggestionsList);
  let suggestionsInserted = false;
  fields.forEach((field) => {
    const row = document.createElement('div');
    row.className = 'contact-field';
    const label = document.createElement('label');
    label.className = 'contact-field-label';
    const inputId = `contact-field-${field.key}`;
    label.setAttribute('for', inputId);
    label.textContent = field.label + (field.required ? ' *' : '');
    const input = document.createElement('input');
    input.id = inputId;
    input.name = field.key;
    input.type = field.type || 'text';
    if (field.required) {
      input.required = true;
    }
    if (field.autocomplete) {
      input.autocomplete = field.autocomplete;
    }
    input.value = initialValues[field.key] ?? '';
    if (!suggestionsInserted && field.key === 'name') {
      form.appendChild(suggestionsBox);
      suggestionsInserted = true;
    }
    row.appendChild(label);
    row.appendChild(input);
    form.appendChild(row);
    inputs[field.key] = input;
  });
  if (!suggestionsInserted) {
    form.appendChild(suggestionsBox);
  }
  const actions = document.createElement('div');
  actions.className = 'contact-actions';
  const cancelBtn = document.createElement('button');
  cancelBtn.type = 'button';
  cancelBtn.className = 'btn';
  cancelBtn.textContent = tCommon('cancel', 'Cancel');
  const submitBtn = document.createElement('button');
  submitBtn.type = 'submit';
  submitBtn.className = 'btn primary';
  submitBtn.textContent = tDrawer('create_contact', 'Create contact');
  actions.appendChild(cancelBtn);
  actions.appendChild(submitBtn);
  form.appendChild(actions);

  const suggestionState = {
    timer: null,
    controller: null,
    lastKey: null,
  };

  function resetSuggestionState() {
    if (suggestionState.timer) {
      clearTimeout(suggestionState.timer);
      suggestionState.timer = null;
    }
    if (suggestionState.controller) {
      suggestionState.controller.abort();
      suggestionState.controller = null;
    }
    suggestionState.lastKey = null;
  }

  function hideSuggestions() {
    resetSuggestionState();
    suggestionsList.innerHTML = '';
    suggestionsBox.hidden = true;
    suggestionsHelp.textContent = defaultHelpText;
  }

  function renderSuggestions(items) {
    suggestionsList.innerHTML = '';
    if (!items || !items.length) {
      suggestionsBox.hidden = true;
      suggestionsHelp.textContent = defaultHelpText;
      return;
    }
    suggestionsBox.hidden = false;
    suggestionsHelp.textContent = defaultHelpText;
    items.forEach((item) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'contact-suggestion';
      const nameEl = document.createElement('div');
      nameEl.className = 'contact-suggestion-name';
      nameEl.textContent = item.name || '(sin nombre)';
      const taxEl = document.createElement('div');
      taxEl.className = 'contact-suggestion-tax';
      taxEl.textContent = item.tax_id || '-';
      btn.appendChild(nameEl);
      btn.appendChild(taxEl);
      const extraBits = [];
      if (item.city) { extraBits.push(item.city); }
      if (item.province) { extraBits.push(item.province); }
      if (item.country) { extraBits.push(item.country); }
      if (item.address) { extraBits.push(item.address); }
      if (extraBits.length) {
        const extraEl = document.createElement('div');
        extraEl.className = 'contact-suggestion-extra';
        extraEl.textContent = extraBits.join(' · ');
        btn.appendChild(extraEl);
      }
      btn.addEventListener('click', async () => {
        const assignUrl = state.assignContactUrl;
        if (!assignUrl) {
          suggestionsHelp.textContent = tContacts('assign_unavailable', 'Existing contacts cannot be assigned right now.');
          return;
        }
        const contactId = item.id;
        if (contactId === null || contactId === undefined || contactId === '') {
          suggestionsHelp.textContent = tDrawer('match_missing_id', 'The match does not include a valid identifier.');
          return;
        }
        resetSuggestionState();
        suggestionsHelp.textContent = tDrawer('assigning_contact', 'Assigning verified contact...');
        btn.disabled = true;
        let assigned = false;
        try {
          const resp = await csrfFetch(assignUrl, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ contact_id: contactId }),
            cache: 'no-store',
          });
          const data = await resp.json().catch(() => ({}));
          if (!resp.ok || !data || data.ok === false) {
            const msg = (data && (data.error || data.message)) || tContacts('assign_contact_error', 'We couldn\'t assign the suggested contact.');
            throw new Error(msg);
          }
          if (state.context === 'documents-new') {
            assigned = true;
            api.close();
            applyManualContact(data.contact || item);
            configurePrimaryButton();
          } else {
            const updatedInvoice = data.invoice || {};
            updatedInvoice._items = data.items || (state.invoice && state.invoice._items) || [];
            const newValidation = data.validation || { header: {}, items: [] };
            assigned = true;
            api.close();
            renderInvoice(updatedInvoice, state.prefs, newValidation);
          }
        } catch (err) {
          suggestionsHelp.textContent = err.message || tContacts('assign_contact_error', 'We couldn\'t assign the suggested contact.');
        } finally {
          btn.disabled = false;
          if (assigned) {
            return;
          }
        }
      });
      suggestionsList.appendChild(btn);
    });
  }

  async function runSuggestionsFetch() {
    suggestionState.timer = null;
    const nameValue = (inputs.name?.value || '').trim();
    const taxValue = (inputs.tax_id?.value || '').trim();
    if (!nameValue && !taxValue) {
      hideSuggestions();
      return;
    }
    const key = `${nameValue}|${taxValue}`;
    if (suggestionState.lastKey === key) {
      return;
    }
    suggestionState.lastKey = key;
    if (suggestionState.controller) {
      suggestionState.controller.abort();
    }
    const params = new URLSearchParams();
    if (nameValue) { params.append('name', nameValue); }
    if (taxValue) { params.append('tax_id', taxValue); }
    params.append('limit', '3');
    const controller = new AbortController();
    suggestionState.controller = controller;
    try {
      const resp = await fetch(`${CONTACT_SUGGEST_URL}?${params.toString()}`, {
        signal: controller.signal,
        cache: 'no-store',
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || !data || data.ok === false) {
        renderSuggestions([]);
        return;
      }
      renderSuggestions(data.suggestions || []);
    } catch (err) {
      if (err && err.name === 'AbortError') {
        return;
      }
      renderSuggestions([]);
    } finally {
      if (suggestionState.controller === controller) {
        suggestionState.controller = null;
      }
    }
  }

  function scheduleSuggestions() {
    if (suggestionState.timer) {
      clearTimeout(suggestionState.timer);
    }
    suggestionState.timer = setTimeout(runSuggestionsFetch, 240);
  }

  function onSuggestionSourceInput() {
    if (suggestionState.controller) {
      suggestionState.controller.abort();
      suggestionState.controller = null;
    }
    suggestionState.lastKey = null;
    suggestionsHelp.textContent = defaultHelpText;
    scheduleSuggestions();
  }

  if (inputs.name) {
    inputs.name.addEventListener('input', onSuggestionSourceInput);
  }
  if (inputs.tax_id) {
    inputs.tax_id.addEventListener('input', onSuggestionSourceInput);
  }

  function applyValues(values) {
    fields.forEach((field) => {
      const input = inputs[field.key];
      if (!input) return;
      const val = values[field.key];
      input.value = val != null ? String(val) : '';
    });
  }

  function clearValues() {
    const empty = {};
    fields.forEach((field) => {
      empty[field.key] = '';
    });
    applyValues(empty);
  }

  const api = {
    root,
    suggestionsBox,
    suggestionsHelp,
    suggestionsList,
    defaultHelpText,
    showError(message) {
      if (message) {
        errorEl.textContent = message;
        errorEl.style.display = 'block';
      } else {
        errorEl.textContent = '';
        errorEl.style.display = 'none';
      }
    },
    setLoading(flag) {
      submitBtn.disabled = !!flag;
      cancelBtn.disabled = !!flag;
      submitBtn.textContent = flag ? tDrawer('creating', 'Creating...') : tDrawer('create_contact', 'Create contact');
    },
    open(options = {}) {
      const opts = options || {};
      root.hidden = false;
      root.classList.add('open');
      const target = inputs.name || inputs.tax_id || Object.values(inputs)[0];
      if (target) {
        setTimeout(() => target.focus({ preventScroll: false }), 20);
      }
      if (!opts.skipSuggestions) {
        scheduleSuggestions();
      }
    },
    close(reset = true) {
      root.hidden = true;
      root.classList.remove('open');
      hideSuggestions();
      api.showError('');
      if (reset) {
        applyValues(initialValues);
      }
    },
    toggle() {
      if (root.hidden) {
        api.open();
      } else {
        api.close(false);
      }
    },
    setOpen(flag) {
      if (flag) { api.open(); } else { api.close(); }
    },
    openBlank() {
      hideSuggestions();
      clearValues();
      api.open({ skipSuggestions: true });
    },
    openExisting() {
      resetSuggestionState();
      clearValues();
      api.suggestionsList.innerHTML = '';
      api.suggestionsHelp.textContent = tDrawer('search_contact_hint', 'Enter name or tax ID to search for a verified contact.');
      api.suggestionsBox.hidden = false;
      api.open({ skipSuggestions: true });
    },
  };

  cancelBtn.addEventListener('click', () => api.close());

  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    api.showError('');
    if (!state.createContactUrl) {
      api.showError(tContacts('create_unavailable', 'Contacts cannot be created right now.'));
      return;
    }
    const payload = {};
    let missing = null;
    fields.forEach((field) => {
      const input = inputs[field.key];
      if (!input) return;
      const raw = (input.value || '').trim();
      if (field.required && !raw) {
        if (!missing) { missing = field; }
      }
      payload[field.key] = raw || null;
    });
    if (missing) {
      api.showError(`Completa el campo ${missing.label}.`);
      inputs[missing.key]?.focus({ preventScroll: false });
      return;
    }
    resetSuggestionState();
    suggestionsBox.hidden = true;
    suggestionsList.innerHTML = '';
    suggestionsHelp.textContent = defaultHelpText;
    api.setLoading(true);
    try {
      const resp = await csrfFetch(state.createContactUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || !data.ok) {
        const msg = (data && (data.error || data.message)) || tContacts('create_error', 'We couldn\'t create the contact.');
        throw new Error(msg);
      }
      const createdContact = data.contact || {};
      await refreshContacts({
        highlightId: createdContact && createdContact.id != null ? String(createdContact.id) : null,
        silent: true,
      });
      if (state.context === 'documents-new') {
        applyManualContact(createdContact || payload);
        api.close();
        configurePrimaryButton();
      } else {
        const updatedInvoice = data.invoice || {};
        updatedInvoice._items = data.items || (state.invoice && state.invoice._items) || [];
        const newValidation = data.validation || { header: {}, items: [] };
        renderInvoice(updatedInvoice, state.prefs, newValidation);
        api.close();
      }
    } catch (err) {
      api.showError(err.message || tContacts('create_error', 'We couldn\'t create the contact.'));
    } finally {
      api.setLoading(false);
    }
  });

  return api;
}

function resolveContactPreferenceKeys(prefs) {
  const snapshot = prefs || fieldPrefStore.getSnapshot() || {};
  const selectedList = (snapshot.selected && Array.isArray(snapshot.selected.contact) && snapshot.selected.contact.length)
    ? snapshot.selected.contact.slice()
    : fieldPrefStore.getSelectedOrDefault('contact');
  const required = Array.from(fieldPrefStore.getRequired('contact') || []);
  const ordered = [];
  const pushUnique = (key) => {
    if (!key) return;
    if (ordered.includes(key)) return;
    ordered.push(key);
  };
  required.forEach(pushUnique);
  (selectedList || []).forEach(pushUnique);
  if (!ordered.length) {
    const available = fieldPrefStore.getAvailable('contact') || [];
    available.forEach(pushUnique);
  }
  return ordered;
}

function buildContactSection(invoice) {
  const section = document.createElement('div');
  section.className = 'section contact-section';
  const title = document.createElement('h3');
  title.textContent = tDrawer('contact_section_title', 'Contact');
  section.appendChild(title);
  const contact = invoice?.contact || {};
  const displayName = contact.name || invoice?.contact_name || invoice?.seller_name || invoice?.buyer_name || tDrawer('contact_name_missing', 'No name');
  const displayTax = contact.tax_id || invoice?.contact_tax_id || invoice?.seller_tax_id || invoice?.buyer_tax_id || '-';
  const verified = isContactVerified(invoice);
  const card = document.createElement('div');
  card.className = 'contact-card ' + (verified ? 'ok' : 'pending');
  if (!verified) {
    card.setAttribute('role', 'button');
    card.tabIndex = 0;
  }
  const info = document.createElement('div');
  info.className = 'contact-info';
  const nameEl = document.createElement('div');
  nameEl.className = 'contact-name';
  nameEl.textContent = displayName;
  const taxEl = document.createElement('div');
  taxEl.className = 'contact-tax';
  taxEl.textContent = displayTax;
  info.appendChild(nameEl);
  info.appendChild(taxEl);
  card.appendChild(info);
  const statusEl = document.createElement('div');
  statusEl.className = 'contact-status';
  statusEl.textContent = verified ? tDrawer('status_verified', 'Verified') : tDrawer('status_pending', 'Pending');
  card.appendChild(statusEl);
  section.appendChild(card);
  const helper = document.createElement('div');
  helper.className = 'contact-help muted';
  helper.textContent = verified
    ? (DRAWER_I18N.contact_help_verified || 'Use the buttons to create or assign a different contact.')
    : (DRAWER_I18N.contact_help_unverified || 'Click the box or use the buttons to review the data and create/assign a verified contact.');
  section.appendChild(helper);
  const editor = createContactEditor(invoice, contact);
  const quickActions = document.createElement('div');
  quickActions.className = 'contact-quick-actions';
  const quickNewBtn = document.createElement('button');
  quickNewBtn.type = 'button';
  quickNewBtn.className = 'btn';
  quickNewBtn.textContent = tDrawer('create_contact', 'Create contact');
  const quickAssignBtn = document.createElement('button');
  quickAssignBtn.type = 'button';
  quickAssignBtn.className = 'btn';
  quickAssignBtn.textContent = tDrawer('select_existing_contact', 'Select existing contact');
  quickActions.appendChild(quickNewBtn);
  quickActions.appendChild(quickAssignBtn);
  section.appendChild(quickActions);
  section.appendChild(editor.root);
  const canCreate = !!state.createContactUrl;
  const canAssign = !!state.assignContactUrl;
  if (!canCreate) {
    quickNewBtn.disabled = true;
    quickNewBtn.title = tContacts('create_unavailable', 'Contacts cannot be created right now.');
  }
  if (!canAssign) {
    quickAssignBtn.disabled = true;
    quickAssignBtn.title = tContacts('select_unavailable', 'Existing contacts cannot be selected right now.');
  }
  quickNewBtn.addEventListener('click', () => {
    if (!state.createContactUrl) {
      window.alert(tContacts('create_unavailable', 'Contacts cannot be created right now.'));
      return;
    }
    editor.openBlank();
  });
  quickAssignBtn.addEventListener('click', () => {
    if (!state.assignContactUrl) {
      window.alert(tContacts('select_unavailable', 'Existing contacts cannot be selected right now.'));
      return;
    }
    editor.openExisting();
  });
  if (!verified) {
    const trigger = () => editor.setOpen(true);
    card.addEventListener('click', trigger);
    card.addEventListener('keypress', (ev) => {
      if (ev.key === 'Enter' || ev.key === ' ') {
        ev.preventDefault();
        trigger();
      }
    });
    helper.addEventListener('click', trigger);
  }
  return section;
}

function buildIdentitySection(invoice) {
  if (!processorIdentities || processorIdentities.length <= 1) return null;

  const section = document.createElement('div');
  section.className = 'section identity-section';
  const title = document.createElement('h3');
  title.textContent = tDrawer('identity', 'Identity');
  section.appendChild(title);

  const row = document.createElement('div');
  row.className = 'kv-row';
  row.setAttribute('data-field', 'processor_identity_id');
  if (shouldShowValidation()) {
    if (invoice.processor_identity_id) {
      row.classList.add('ok');
    } else {
      row.classList.add('fail');
    }
  }
  const key = document.createElement('div');
  key.className = 'kv-key';
  key.textContent = tDrawer('identity_label', 'Identity');

  const val = document.createElement('div');
  val.className = 'kv-val';

  const select = document.createElement('select');
  select.className = 'form-select';
  select.style.width = '100%';
  select.style.minWidth = '300px';
  // Rounded borders and better styling
  select.style.padding = '8px 12px';
  select.style.borderRadius = '12px';
  select.style.border = '1px solid var(--border-color, #ccc)';

  const currentId = invoice.processor_identity_id;
  const originalId = currentId != null ? String(currentId) : '';

  processorIdentities.forEach(ident => {
    const opt = document.createElement('option');
    opt.value = ident.id;
    let label = ident.company_name;
    if (ident.company_tax_id) label += ` (${ident.company_tax_id})`;
    opt.textContent = label;
    if (String(ident.id) === String(currentId)) {
      opt.selected = true;
    }
    select.appendChild(opt);
  });

  select.dataset.original = originalId;

  select.addEventListener('change', (e) => {
    const newId = e.target.value;
    invoice.processor_identity_id = newId;
    markHeaderDirty('processor_identity_id', newId, select.dataset.original);
  });

  val.appendChild(select);
  row.appendChild(key);
  row.appendChild(val);
  section.appendChild(row);
  return section;
}

function renderInvoice(invoice, prefs, validation, contextOverride) {
  if (!drawerBody) return;
  if (contextOverride !== undefined && contextOverride !== null) {
    state.context = contextOverride;
  }
  state.contact = null;
  state.contactUpdateUrl = null;
  state.invoice = invoice || {};
  const currentInvoice = state.invoice;
  if (currentInvoice) {
    const fallbackId = currentInvoice.id ?? currentInvoice.invoice_id;
    const rawIdUser = currentInvoice.id_user;
    if (rawIdUser === null || rawIdUser === undefined || rawIdUser === '') {
      if (fallbackId !== null && fallbackId !== undefined && fallbackId !== '') {
        currentInvoice.id_user = fallbackId;
      }
    }
  }
  if (prefs) {
    state.prefs = prefs;
  } else if (!state.prefs) {
    state.prefs = fieldPrefStore.getSnapshot() || {};
  }
  state.fieldPrefs = fieldPrefStore;
  state.validation = validation || { header: {}, items: [] };
  resetDirty();
  if (titleMain) {
    titleMain.textContent = (state.context === 'documents-new')
      ? tDrawer('new_invoice', 'New invoice')
      : tDrawer('invoice_details', 'Invoice details');
  }
  if (drawer) {
    drawer.setAttribute('data-context', state.context || '');
  }
  const currentInv = currentInvoice && currentInvoice.invoice_number;
  const currentId = currentInvoice && (currentInvoice.id ?? currentInvoice.invoice_id);
  const currentIdUser = currentInvoice && getInvoiceValue(currentInvoice, 'id_user');
  const displayIdValue = (currentIdUser === null || currentIdUser === undefined || currentIdUser === '') ? currentId : currentIdUser;
  if (state.row && (state.context === 'documents' || state.context === 'importar' || state.context === 'documents-new')) {
    const attrValue = (currentIdUser === null || currentIdUser === undefined || currentIdUser === '') ? '' : String(currentIdUser);
    state.row.setAttribute('data-invoice-id-user', attrValue);
    const firstCell = state.row.querySelector('td');
    if (firstCell) {
      firstCell.textContent = formatInvoiceIdValue(displayIdValue);
    }
  }
  if (currentId != null && currentId !== '') {
    const encodedId = encodeURIComponent(String(currentId));
    state.createContactUrl = createContactUrlTpl.replace('__INV__', encodedId);
    state.assignContactUrl = assignContactUrlTpl.replace('__INV__', encodedId);
    saveFields._url = updateUrlTpl.replace('__INV__', encodedId);
    saveItemFields._tpl_current = itemUpdateTpl.replace('__INV__', encodedId);
    drawer.setAttribute('data-current-invoice-id', String(currentId));
    if (currentInv) {
      drawer.setAttribute('data-current-invoice', currentInv);
      if (metaEl) { metaEl.textContent = currentInv; }
    } else {
      drawer.removeAttribute('data-current-invoice');
      if (metaEl) { metaEl.textContent = ''; }
    }
  } else if (state.context === 'documents-new') {
    drawer.removeAttribute('data-current-invoice');
    drawer.removeAttribute('data-current-invoice-id');
    if (metaEl) { metaEl.textContent = ''; }
    state.createContactUrl = manualContactCreateUrl;
    state.assignContactUrl = manualAssignContactUrl;
    saveFields._url = null;
    saveItemFields._tpl_current = null;
  } else {
    state.createContactUrl = null;
    state.assignContactUrl = null;
    drawer.removeAttribute('data-current-invoice');
    drawer.removeAttribute('data-current-invoice-id');
    if (metaEl) { metaEl.textContent = ''; }
  }
  drawerBody.innerHTML = '';
  drawerFeedbackEl = document.createElement('div');
  drawerFeedbackEl.id = 'drawer-feedback';
  drawerFeedbackEl.className = 'drawer-feedback';
  drawerFeedbackEl.setAttribute('role', 'alert');
  drawerFeedbackEl.setAttribute('aria-live', 'polite');
  drawerBody.appendChild(drawerFeedbackEl);
  setDrawerFeedback('');
  const headerContent = buildHeader(state.invoice, state.prefs, state.validation, state.context);
  drawerBody.appendChild(headerContent);
  if (state.context === 'documents-new') {
    drawerBody.appendChild(buildManualPdfSection());
  }
  drawerBody.appendChild(buildItems(state.invoice, state.prefs, (state.validation && state.validation.items) || []));
  scheduleValidationRefresh();
  scheduleDuplicateCheckRefresh();
  configurePrimaryButton();
  configureSaveButton();
  drawerPerf.hydrated();
}

function applyValidationState(validation) {
  if (!drawerBody || !validation) return;
  drawerBody.querySelectorAll('.kv-row').forEach((row) => {
    const field = row.getAttribute('data-field');
    if (!field) {
      return;
    }
    row.classList.remove('ok', 'fail');
    const stateMap = validation.header || {};
    let status = stateMap[field];

    if (field === 'contact_full_address') {
      status = CONTACT_ADDRESS_FIELDS.every((k) => (validation.header || {})[k] === 'ok') ? 'ok' : null;
    } else if (field === 'processor_identity_id') {
      status = (state.invoice && state.invoice.processor_identity_id) ? 'ok' : 'fail';
    }
    if (status === 'ok') {
      row.classList.add('ok');
    } else if (status === 'fail') {
      row.classList.add('fail');
    }
  });
  const itemsSection = drawerBody.querySelector('.section.items-section');
  if (itemsSection) {
    itemsSection.replaceWith(buildItems(state.invoice, state.prefs, validation.items || []));
  }
}

function markValidationLoading(isLoading) {
  if (!drawerBody) return;
  drawerBody.querySelectorAll('[data-validation-state]').forEach((node) => {
    if (isLoading) {
      node.setAttribute('data-validation-state', 'loading');
    } else {
      node.removeAttribute('data-validation-state');
    }
  });
}

function scheduleValidationRefresh() {
  if (!state || !state.invoice || !state.invoice.id) {
    return;
  }
  if (state.context === 'documents-new') {
    markValidationLoading(false);
    return;
  }
  if (!validationRunner) {
    return;
  }
  const invoiceId = state.invoice.id;
  markValidationLoading(true);
  validationRunner.begin(invoiceId, (validation) => {
    if (!state.invoice || state.invoice.id !== invoiceId) {
      return;
    }
    markValidationLoading(false);
    if (!validation) {
      return;
    }
    state.validation = validation;
    applyValidationState(validation);
  }).catch(() => {
    markValidationLoading(false);
  });
}

function scheduleDuplicateCheckRefresh() {
  if (!state || !state.invoice || !state.invoice.id) {
    duplicateCheckResult = null;
    configurePrimaryButton();
    return;
  }
  if (state.context === 'documents-new') {
    duplicateCheckResult = null;
    configurePrimaryButton();
    return;
  }
  if (!duplicateCheckRunner) {
    duplicateCheckResult = null;
    configurePrimaryButton();
    return;
  }
  const invoiceId = state.invoice.id;
  const invoiceNumber = state.invoice.invoice_number;
  const contactId = state.invoice.contact_id;

  // If no invoice_number or contact_id, no duplicate possible
  if (!invoiceNumber || !contactId) {
    duplicateCheckResult = { is_duplicate: false, duplicates: [] };
    configurePrimaryButton();
    return;
  }

  duplicateCheckRunner.begin(invoiceId, (result) => {
    if (!state.invoice || state.invoice.id !== invoiceId) {
      return;
    }
    duplicateCheckResult = result || { is_duplicate: false, duplicates: [] };
    configurePrimaryButton();
    applyDuplicateCheckState(result);
  }).catch(() => {
    duplicateCheckResult = { is_duplicate: false, duplicates: [] };
    configurePrimaryButton();
  });
}

function applyDuplicateCheckState(result) {
  // Visual feedback for duplicates
  if (!drawerFeedbackEl || !result) return;

  if (result.is_duplicate && result.duplicates && result.duplicates.length > 0) {
    const duplicateInfo = result.duplicates[0];
    const docName = duplicateInfo.doc_name || 'documento existente';
    const issueDate = duplicateInfo.issue_date || '';
    const msg = IS_SPANISH
      ? `Factura duplicada. Ya existe una factura con este número para este contacto (${docName}${issueDate ? ', ' + issueDate : ''}).`
      : `Duplicate invoice. An invoice with this number already exists for this contact (${docName}${issueDate ? ', ' + issueDate : ''}).`;
    setDrawerFeedback(msg, 'warning');
  } else {
    // Clear duplicate warning if previously shown
    if (drawerFeedbackEl.textContent.includes('duplicada') || drawerFeedbackEl.textContent.includes('Duplicate')) {
      setDrawerFeedback('', '');
    }
  }
}

const detailUrlTpl = {{ url_for('mailbox.mailbox_document_detail_json', mailbox_id = mailbox_id, invoice_id = 0) | tojson }}.replace('/documentos/0/json', '/documentos/__INV__/json');
const formUrlTpl = {{ url_for('mailbox.mailbox_document_form_json', mailbox_id = mailbox_id, invoice_id = 0) | tojson }}.replace('/documentos/0/form.json', '/documentos/__INV__/form.json');
const updateUrlTpl = {{ url_for('mailbox.mailbox_document_update', mailbox_id = mailbox_id, invoice_id = 0) | tojson }}.replace('/documentos/0/actualizar', '/documentos/__INV__/actualizar');
const itemUpdateTpl = {{ url_for('mailbox.mailbox_document_item_update', mailbox_id = mailbox_id, invoice_id = 0, line_number = 0) | tojson }}.replace('/documentos/0/items/', '/documentos/__INV__/items/').replace('/items/0/actualizar', '/items/__LINE__/actualizar');
const createContactUrlTpl = {{ url_for('mailbox.mailbox_document_create_contact', mailbox_id = mailbox_id, invoice_id = 0) | tojson }}.replace('/documentos/0/contacto/crear', '/documentos/__INV__/contacto/crear');
const assignContactUrlTpl = {{ url_for('mailbox.mailbox_document_assign_contact', mailbox_id = mailbox_id, invoice_id = 0) | tojson }}.replace('/documentos/0/contacto/asignar', '/documentos/__INV__/contacto/asignar');
const validationStartUrlTpl = {{ url_for('mailbox.mailbox_document_validation_start', mailbox_id = mailbox_id, invoice_id = 0) | tojson }}.replace('/documentos/0/validation', '/documentos/__INV__/validation');
const validationStatusUrlTpl = {{ url_for('mailbox.mailbox_document_validation_job', mailbox_id = mailbox_id, invoice_id = 0, job_id = 'JOB') | tojson }}.replace('/documentos/0/validation/JOB.json', '/documentos/__INV__/validation/__JOB__.json');
const duplicateCheckStartUrlTpl = {{ url_for('mailbox.mailbox_document_duplicate_check_start', mailbox_id = mailbox_id, invoice_id = 0) | tojson }}.replace('/documentos/0/duplicate-check', '/documentos/__INV__/duplicate-check');
const duplicateCheckStatusUrlTpl = {{ url_for('mailbox.mailbox_document_duplicate_check_job', mailbox_id = mailbox_id, invoice_id = 0, job_id = 'JOB') | tojson }}.replace('/documentos/0/duplicate-check/JOB.json', '/documentos/__INV__/duplicate-check/__JOB__.json');
const manualInvoiceCreateUrl = {{ url_for('mailbox.mailbox_document_manual_create', mailbox_id = mailbox_id) | tojson }};
const manualContactCreateUrl = {{ url_for('mailbox.mailbox_contact_manual_create', mailbox_id = mailbox_id) | tojson }};
const manualAssignContactUrl = {{ url_for('mailbox.mailbox_document_manual_assign_contact', mailbox_id = mailbox_id) | tojson }};
const assignIdentityUrlTpl = {{ url_for('mailbox.mailbox_document_assign_identity', mailbox_id = mailbox_id, invoice_id = 0) | tojson }}.replace('/documentos/0/assign_identity', '/documentos/__INV__/assign_identity');

const contactDetailUrlTpl = `{{ url_for('mailbox.mailbox_contact_detail_json', mailbox_id=mailbox_id, contact_id='__CONTACT__') }}`;
const contactUpdateUrlTpl = `{{ url_for('mailbox.mailbox_contact_update', mailbox_id=mailbox_id, contact_id='__CONTACT__') }}`;

const drawerPrefetch = (() => {
  const JSON_TTL = 45 * 1000;
  const PDF_URL_TTL = 5 * 60 * 1000;
  const PDF_BLOB_TTL = 10 * 60 * 1000;
  const MAX_PDF_BLOBS = 8;
  const snapshotStore = new Map();
  const pdfUrlStore = new Map();
  const pdfBlobStore = new Map();
  const pdfBlobOrder = [];
  const detailInflight = new Map();
  const pdfInflight = new Map();
  const queue = [];
  let queueTimer = null;
  const io = (typeof window !== 'undefined' && 'IntersectionObserver' in window)
    ? new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (!entry || !entry.isIntersecting || !entry.target) {
          return;
        }
        io.unobserve(entry.target);
        const rowId = normalizeId(entry.target.getAttribute('data-invoice-id'));
        if (rowId) {
          ensurePdfPrefetch(rowId);
        }
      });
    }, { rootMargin: '200px 0px 0px 0px' })
    : null;

  function normalizeId(value) {
    if (value === null || value === undefined) {
      return null;
    }
    const txt = String(value).trim();
    return txt ? txt : null;
  }

  function buildDetailUrl(id) {
    const encoded = encodeURIComponent(id);
    return formUrlTpl.replace('__INV__', encoded);
  }

  function cloneSnapshot(entry) {
    if (!entry) {
      return null;
    }
    return {
      invoice: { ...(entry.invoice || {}) },
      items: Array.isArray(entry.items) ? entry.items.map((item) => ({ ...(item || {}) })) : [],
      validation: entry.validation ? JSON.parse(JSON.stringify(entry.validation)) : null,
      pdf_url: entry.pdf_url || null,
    };
  }

  function storeSnapshot(id, payload) {
    if (!id || !payload) {
      return;
    }
    const snapshot = {
      invoice: payload.invoice ? { ...payload.invoice } : {},
      items: Array.isArray(payload.items) ? payload.items.map((item) => ({ ...(item || {}) })) : [],
      validation: payload.validation ? JSON.parse(JSON.stringify(payload.validation)) : null,
      pdf_url: payload.pdf_url || null,
      fetchedAt: Date.now(),
    };
    snapshotStore.set(id, snapshot);
    if (snapshot.pdf_url) {
      pdfUrlStore.set(id, { url: snapshot.pdf_url, updatedAt: snapshot.fetchedAt });
    }
  }

  function enqueue(job) {
    queue.push(job);
    if (queueTimer) {
      return;
    }
    queueTimer = window.setTimeout(runQueue, 80);
  }

  function runQueue() {
    queueTimer = null;
    const batch = queue.splice(0, 3);
    batch.forEach((job) => {
      const pending = prefetchDetail(job.id);
      if (pending && typeof pending.then === 'function') {
        pending.catch(() => null);
      }
    });
    if (queue.length) {
      queueTimer = window.setTimeout(runQueue, 180);
    }
  }

  function prefetchDetail(id, force = false) {
    const key = normalizeId(id);
    if (!key) {
      return null;
    }
    const cached = snapshotStore.get(key);
    if (!force && cached && Date.now() - cached.fetchedAt < JSON_TTL) {
      return Promise.resolve(cloneSnapshot(cached));
    }
    const inflightKey = key + '|form';
    if (detailInflight.has(inflightKey)) {
      return detailInflight.get(inflightKey);
    }
    const url = buildDetailUrl(key);
    const promise = fetch(url, { cache: 'no-store' })
      .then((resp) => {
        if (!resp.ok) {
          throw new Error('detail_fetch_failed');
        }
        return resp.json();
      })
      .then((payload) => {
        if (payload && payload.invoice) {
          storeSnapshot(key, payload);
        }
        if (payload && payload.pdf_url) {
          pdfUrlStore.set(key, { url: payload.pdf_url, updatedAt: Date.now() });
        }
        return payload;
      })
      .finally(() => {
        detailInflight.delete(inflightKey);
      });
    detailInflight.set(inflightKey, promise);
    return promise;
  }

  function getSnapshot(id) {
    const key = normalizeId(id);
    if (!key) {
      return null;
    }
    const snapshot = snapshotStore.get(key);
    if (snapshot && Date.now() - snapshot.fetchedAt < JSON_TTL) {
      return cloneSnapshot(snapshot);
    }
    return null;
  }

  function storePdfBlob(id, remoteUrl, objectUrl) {
    if (!id || !objectUrl) {
      return;
    }
    const key = normalizeId(id);
    if (!key) {
      return;
    }
    const prev = pdfBlobStore.get(key);
    if (prev && prev.objectUrl && prev.objectUrl !== objectUrl) {
      try { URL.revokeObjectURL(prev.objectUrl); } catch (err) { /* ignore */ }
    }
    pdfBlobStore.set(key, { objectUrl, remoteUrl, fetchedAt: Date.now() });
    pdfBlobOrder.push(key);
    while (pdfBlobOrder.length > MAX_PDF_BLOBS) {
      const oldest = pdfBlobOrder.shift();
      if (!oldest) {
        break;
      }
      const entry = pdfBlobStore.get(oldest);
      if (entry && entry.objectUrl) {
        try { URL.revokeObjectURL(entry.objectUrl); } catch (err) { /* ignore */ }
      }
      pdfBlobStore.delete(oldest);
    }
  }

  function getStoredPdfUrl(id) {
    const key = normalizeId(id);
    if (!key) {
      return null;
    }
    const entry = pdfUrlStore.get(key);
    if (entry && Date.now() - entry.updatedAt < PDF_URL_TTL) {
      return entry.url;
    }
    return null;
  }

  function ensurePdfPrefetch(id) {
    const key = normalizeId(id);
    if (!key) {
      return;
    }
    const blobEntry = pdfBlobStore.get(key);
    if (blobEntry && Date.now() - blobEntry.fetchedAt < PDF_BLOB_TTL) {
      return;
    }
    if (pdfInflight.has(key)) {
      return;
    }
    const fetchBlob = (pdfUrl) => {
      if (!pdfUrl) {
        return;
      }
      const fetchPromise = fetch(pdfUrl)
        .then((resp) => {
          if (!resp.ok) {
            throw new Error('pdf_prefetch_failed');
          }
          return resp.blob();
        })
        .then((blob) => {
          const objectUrl = URL.createObjectURL(blob);
          storePdfBlob(key, pdfUrl, objectUrl);
          return objectUrl;
        })
        .catch(() => null)
        .finally(() => {
          pdfInflight.delete(key);
        });
      pdfInflight.set(key, fetchPromise);
      return fetchPromise;
    };
    const knownUrl = getStoredPdfUrl(key);
    if (knownUrl) {
      fetchBlob(knownUrl);
      return;
    }
    const detailPromise = prefetchDetail(key);
    if (detailPromise) {
      detailPromise.then((payload) => {
        const nextUrl = (payload && payload.pdf_url) || null;
        if (nextUrl) {
          pdfUrlStore.set(key, { url: nextUrl, updatedAt: Date.now() });
          fetchBlob(nextUrl);
        }
      }).catch(() => null);
    }
  }

  function getPdfSource(id, fallback) {
    const key = normalizeId(id);
    let candidate = null;
    if (key) {
      const blobEntry = pdfBlobStore.get(key);
      if (blobEntry && Date.now() - blobEntry.fetchedAt < PDF_BLOB_TTL && blobEntry.objectUrl) {
        candidate = blobEntry.objectUrl;
      } else {
        const storedUrl = getStoredPdfUrl(key);
        if (storedUrl) {
          candidate = storedUrl;
        }
      }
    }
    if (candidate) {
      return candidate;
    }
    if (fallback && key) {
      pdfUrlStore.set(key, { url: fallback, updatedAt: Date.now() });
    }
    return fallback || null;
  }

  function prefetchRows(rows) {
    if (!Array.isArray(rows)) {
      return;
    }
    rows.forEach((row) => {
      if (!row || typeof row !== 'object') {
        return;
      }
      const id = normalizeId(row.id ?? row.invoice_id ?? row.invoiceId);
      if (!id) {
        return;
      }
      enqueue({ id });
    });
  }

  function observeRow(row) {
    if (!row) {
      return;
    }
    if (io) {
      io.observe(row);
    } else {
      const key = normalizeId(row.getAttribute('data-invoice-id'));
      if (key) {
        ensurePdfPrefetch(key);
      }
    }
  }

  function primeFromTable(table) {
    if (!table) {
      return;
    }
    const collected = [];
    table.querySelectorAll('tr.doc-row').forEach((row) => {
      const idAttr = row.getAttribute('data-invoice-id');
      if (idAttr) {
        collected.push({ id: idAttr });
      }
      observeRow(row);
    });
    if (collected.length) {
      prefetchRows(collected);
    }
  }

  function invalidateInvoice(id) {
    const key = normalizeId(id);
    if (!key) {
      return;
    }
    const blobEntry = pdfBlobStore.get(key);
    if (blobEntry && blobEntry.objectUrl) {
      try { URL.revokeObjectURL(blobEntry.objectUrl); } catch (err) { /* ignore */ }
    }
    pdfBlobStore.delete(key);
    pdfUrlStore.delete(key);
    snapshotStore.delete(key);
  }

  return {
    prefetchRows,
    primeFromTable,
    observeRow,
    getSnapshot,
    fetchDetail(id, force = false) {
      return prefetchDetail(id, force);
    },
    getPdfSource,
    ensurePdfPrefetch,
    invalidateInvoice,
  };
})();

validationRunner = (() => {
  let active = null;
  let pollTimer = null;
  const POLL_INTERVAL = 900;

  function clearTimer() {
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function reset() {
    clearTimer();
    active = null;
  }

  async function ensureJob(invoiceId) {
    if (active && active.invoiceId === invoiceId) {
      return active.jobId;
    }
    if (active && active.invoiceId !== invoiceId) {
      reset();
    }
    const encoded = encodeURIComponent(String(invoiceId));
    const startUrl = validationStartUrlTpl.replace('__INV__', encoded);
    const resp = await csrfFetch(startUrl, { method: 'POST' });
    if (!resp.ok) {
      throw new Error('validation_start_failed');
    }
    const data = await resp.json().catch(() => ({}));
    const jobId = data && data.job_id;
    if (!jobId) {
      throw new Error('validation_job_missing');
    }
    active = { invoiceId, jobId };
    return jobId;
  }

  function poll(onComplete) {
    if (!active) {
      return;
    }
    const invoiceId = active.invoiceId;
    const statusUrl = validationStatusUrlTpl
      .replace('__INV__', encodeURIComponent(String(invoiceId)))
      .replace('__JOB__', encodeURIComponent(String(active.jobId)));
    fetch(statusUrl, { cache: 'no-store' })
      .then((resp) => {
        if (!resp.ok) {
          throw new Error('validation_status_failed');
        }
        return resp.json();
      })
      .then((data) => {
        if (!active || active.invoiceId !== invoiceId) {
          return;
        }
        if (data.status === 'ready' && data.validation) {
          onComplete(data.validation);
          reset();
          return;
        }
        if (data.status === 'error') {
          reset();
          return;
        }
        pollTimer = window.setTimeout(() => poll(onComplete), POLL_INTERVAL);
      })
      .catch(() => {
        reset();
      });
  }

  async function begin(invoiceId, onComplete) {
    try {
      await ensureJob(invoiceId);
      poll(onComplete);
    } catch (err) {
      reset();
      throw err;
    }
  }

  return { begin, reset };
})();

// Debounce utility
function debounce(func, wait) {
  let timeout;
  return function executedFunction(...args) {
    const later = () => {
      clearTimeout(timeout);
      func(...args);
    };
    clearTimeout(timeout);
    timeout = setTimeout(later, wait);
  };
}

// Duplicate Check Runner (similar to validationRunner)
duplicateCheckRunner = (() => {
  let active = null;
  let pollTimer = null;
  const POLL_INTERVAL = 900;

  function clearTimer() {
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function reset() {
    clearTimer();
    active = null;
  }

  async function ensureJob(invoiceId) {
    if (active && active.invoiceId === invoiceId) {
      return active.jobId;
    }
    if (active && active.invoiceId !== invoiceId) {
      reset();
    }
    const encoded = encodeURIComponent(String(invoiceId));
    const startUrl = duplicateCheckStartUrlTpl.replace('__INV__', encoded);
    const resp = await csrfFetch(startUrl, { method: 'POST' });
    if (!resp.ok) {
      throw new Error('duplicate_check_start_failed');
    }
    const data = await resp.json().catch(() => ({}));

    // Handle instant response (no job needed)
    if (data.status === 'ready' && !data.job_id) {
      return { instant: true, result: data.result };
    }

    const jobId = data && data.job_id;
    if (!jobId) {
      throw new Error('duplicate_check_job_missing');
    }
    active = { invoiceId, jobId };
    return jobId;
  }

  function poll(onComplete) {
    if (!active) {
      return;
    }
    const invoiceId = active.invoiceId;
    const statusUrl = duplicateCheckStatusUrlTpl
      .replace('__INV__', encodeURIComponent(String(invoiceId)))
      .replace('__JOB__', encodeURIComponent(String(active.jobId)));
    fetch(statusUrl, { cache: 'no-store' })
      .then((resp) => {
        if (!resp.ok) {
          throw new Error('duplicate_check_status_failed');
        }
        return resp.json();
      })
      .then((data) => {
        if (!active || active.invoiceId !== invoiceId) {
          return;
        }
        if (data.status === 'ready' && data.result) {
          onComplete(data.result);
          reset();
          return;
        }
        if (data.status === 'error') {
          onComplete({ is_duplicate: false, duplicates: [] });
          reset();
          return;
        }
        pollTimer = window.setTimeout(() => poll(onComplete), POLL_INTERVAL);
      })
      .catch(() => {
        onComplete({ is_duplicate: false, duplicates: [] });
        reset();
      });
  }

  async function begin(invoiceId, onComplete) {
    try {
      const jobResult = await ensureJob(invoiceId);

      // Handle instant result
      if (typeof jobResult === 'object' && jobResult.instant) {
        onComplete(jobResult.result || { is_duplicate: false, duplicates: [] });
        reset();
        return;
      }

      poll(onComplete);
    } catch (err) {
      onComplete({ is_duplicate: false, duplicates: [] });
      reset();
      throw err;
    }
  }

  return { begin, reset };
})();

function applyDrawerDetailPayload(detail, prefs, context, rowEl, meta = {}) {
  if (!detail) {
    return false;
  }
  const invoice = detail.invoice ? { ...detail.invoice } : {};
  const items = Array.isArray(detail.items) ? detail.items.map((item) => ({ ...(item || {}) })) : [];
  invoice._items = items;
  const validation = detail.validation || { header: {}, items: [] };
  // Store active custom/default fields for drawer rendering
  state.activeFields = Array.isArray(detail.active_fields) ? detail.active_fields : [];
  const resolvedId = invoice.id ?? invoice.invoice_id ?? meta.invoiceId ?? null;
  const invoiceNumber = invoice.invoice_number ?? meta.invoiceNumber ?? null;
  if (rowEl && resolvedId !== null && resolvedId !== undefined && resolvedId !== '') {
    rowEl.setAttribute('data-invoice-id', String(resolvedId));
  }
  if (rowEl && invoiceNumber) {
    rowEl.setAttribute('data-invoice-number', String(invoiceNumber));
  }
  if (resolvedId != null) {
    const encodedId = encodeURIComponent(String(resolvedId));
    state.createContactUrl = createContactUrlTpl.replace('__INV__', encodedId);
    state.assignContactUrl = assignContactUrlTpl.replace('__INV__', encodedId);
    saveFields._url = updateUrlTpl.replace('__INV__', encodedId);
    saveItemFields._tpl_current = itemUpdateTpl.replace('__INV__', encodedId);
    drawer.setAttribute('data-current-invoice-id', String(resolvedId));
  }
  if (invoiceNumber) {
    drawer.setAttribute('data-current-invoice', invoiceNumber);
    if (metaEl) { metaEl.textContent = invoiceNumber; }
  } else if (!meta.keepMeta) {
    drawer.removeAttribute('data-current-invoice');
    if (metaEl) { metaEl.textContent = ''; }
  }
  const pdfSource = drawerPrefetch.getPdfSource(resolvedId ?? meta.invoiceId ?? null, detail.pdf_url);
  if (pdfSource) {
    setPDF(pdfSource);
  } else if (Object.prototype.hasOwnProperty.call(detail, 'pdf_url')) {
    setPDF(null);
  }
  saveFields._updateRow = (invUp) => {
    const current = state.invoice || invoice;
    const merged = Object.assign({}, current, invUp || {});
    merged._items = current._items;
    state.invoice = merged;
    const mergedId = merged.id ?? merged.invoice_id ?? resolvedId ?? meta.invoiceId ?? null;
    if (mergedId != null) {
      const encodedMergedId = encodeURIComponent(String(mergedId));
      state.createContactUrl = createContactUrlTpl.replace('__INV__', encodedMergedId);
      state.assignContactUrl = assignContactUrlTpl.replace('__INV__', encodedMergedId);
      saveFields._url = updateUrlTpl.replace('__INV__', encodedMergedId);
      saveItemFields._tpl_current = itemUpdateTpl.replace('__INV__', encodedMergedId);
      drawer.setAttribute('data-current-invoice-id', String(mergedId));
    }
    if (merged.invoice_number) {
      drawer.setAttribute('data-current-invoice', merged.invoice_number);
      if (metaEl) { metaEl.textContent = merged.invoice_number; }
    }
    if (state.row && (state.context === 'documents' || state.context === 'importar' || state.context === 'documents-new')) {
      const attrValue = getInvoiceValue(merged, 'id_user');
      state.row.setAttribute('data-invoice-id-user', attrValue == null ? '' : String(attrValue));
      const firstCell = state.row.querySelector('td');
      if (firstCell) {
        const displayIdValue = (attrValue === null || attrValue === undefined || attrValue === '') ? merged.id : attrValue;
        firstCell.textContent = formatInvoiceIdValue(displayIdValue);
      }
    }
    drawerPrefetch.invalidateInvoice(mergedId || resolvedId || meta.invoiceId || null);
  };
  state.row = rowEl;
  renderInvoice(invoice, prefs, validation, context);
  return true;
}

async function showInvoice(rowEl, context) {
  const invoiceNumber = rowEl?.getAttribute('data-invoice-number');
  const invoiceId = rowEl?.getAttribute('data-invoice-id');
  if (!invoiceId || !drawerBody) return;
  panel?.classList.remove('contact-mode');
  openPanel();
  drawerPerf.opened({
    invoiceId: String(invoiceId),
    invoiceNumber: invoiceNumber || null,
    context: context || '',
  });
  if (invoiceNumber) {
    drawer.setAttribute('data-current-invoice', invoiceNumber);
    if (metaEl) { metaEl.textContent = invoiceNumber; }
  } else {
    drawer.removeAttribute('data-current-invoice');
    if (metaEl) { metaEl.textContent = ''; }
  }
  drawer.setAttribute('data-current-invoice-id', invoiceId);
  drawer.setAttribute('data-context', context || '');
  const cachedDetail = drawerPrefetch.getSnapshot(invoiceId);
  const cachedApplied = cachedDetail
    ? applyDrawerDetailPayload(cachedDetail, fieldPrefStore.getSnapshot(), context, rowEl, {
      invoiceId,
      invoiceNumber,
      keepMeta: true,
    })
    : false;
  if (!cachedApplied) {
    const loadingMessage = tCommon('loading', 'Loading...');
    drawerBody.innerHTML = `<div class="muted">${loadingMessage}</div>`;
  }
  const prefsPromise = fieldPrefStore.ensure().catch(() => fieldPrefStore.getSnapshot() || {});
  try {
    const detail = await drawerPrefetch.fetchDetail(invoiceId, true);
    const prefs = await prefsPromise;
    const applied = applyDrawerDetailPayload(detail, prefs, context, rowEl, {
      invoiceId,
      invoiceNumber,
    });
    if (!applied) {
      throw new Error('detail_unavailable');
    }
  } catch (e) {
    if (!cachedApplied) {
      drawerPerf.cancel();
      drawerBody.innerHTML = `<div class="alert error">${tDrawer('detail_load_error', 'We couldn\'t load the detail.')}</div>`;
      setPDF(null);
    }
  }
}

async function showContact(rowEl) {
  const contactId = rowEl?.getAttribute('data-contact-id');
  if (!contactId || !drawerBody) return;
  state.context = 'contactos';
  state.row = rowEl;
  state.invoice = null;
  state.createContactUrl = null;
  state.assignContactUrl = null;
  state.contactUpdateUrl = contactUpdateUrlTpl.replace('__CONTACT__', encodeURIComponent(contactId));
  drawer.removeAttribute('data-current-invoice');
  drawer.setAttribute('data-current-contact', contactId);
  drawer.setAttribute('data-context', 'contactos');
  if (titleMain) {
    titleMain.textContent = tDrawer('contact_detail_title', 'Contact detail');
  }
  const rowName = rowEl.getAttribute('data-contact-name') || '';
  const rowTax = rowEl.getAttribute('data-contact-tax') || '';
  metaEl.textContent = [rowName, rowTax].filter(Boolean).join(' · ');
  drawerBody.innerHTML = `<div class="muted">${tCommon('loading', 'Loading...')}</div>`;
  panel?.classList.add('contact-mode');
  setPDF(null);
  openPanel();
  const prefsPromise = fieldPrefStore.ensure().catch(() => fieldPrefStore.getSnapshot() || {});
  try {
    const detailUrl = contactDetailUrlTpl.replace('__CONTACT__', encodeURIComponent(contactId));
    const resp = await fetch(detailUrl, { cache: 'no-store' });
    if (!resp.ok) throw new Error('HTTP ' + resp.status);
    const data = await resp.json();
    const contact = data.contact || {};
    const prefs = await prefsPromise;
    state.prefs = prefs || fieldPrefStore.getSnapshot() || {};
    state.fieldPrefs = fieldPrefStore;
    state.contact = contact;
    resetDirty();
    drawerBody.innerHTML = '';
    drawerBody.appendChild(buildContactView(contact, state.prefs));
    const metaPieces = [];
    if (contact.name) { metaPieces.push(String(contact.name)); }
    if (contact.tax_id) { metaPieces.push(String(contact.tax_id)); }
    if (metaEl) {
      metaEl.textContent = metaPieces.join(' · ');
    }
  } catch (err) {
    await prefsPromise.catch(() => null);
    state.contact = null;
    state.contactUpdateUrl = null;
    resetDirty();
    drawerBody.innerHTML = `<div class="alert error">${tContacts('load_error', 'We couldn\'t load the contact.')}</div>`;
  } finally {
    configurePrimaryButton();
  }
}

function getContactArchiveUrl(contactId) {
  if (contactId === null || contactId === undefined || contactId === '') return null;
  return CONTACT_ARCHIVE_URL_TEMPLATE.replace('__CONTACT__', encodeURIComponent(contactId));
}

function getContactRestoreUrl(contactId) {
  if (contactId === null || contactId === undefined || contactId === '') return null;
  return CONTACT_UNARCHIVE_URL_TEMPLATE.replace('__CONTACT__', encodeURIComponent(contactId));
}

function isArchivedPanelVisible() {
  return Boolean(contactsArchivedPanel && !contactsArchivedPanel.hasAttribute('hidden'));
}

function reflectContactsEmpty() {
  if (!contactsTable) return;
  const tbody = contactsTable.querySelector('tbody');
  const hasRows = Boolean(tbody && tbody.querySelector('tr'));
  if (hasRows) {
    contactsTable.style.display = '';
    if (contactsEmptyMessage) {
      contactsEmptyMessage.style.display = 'none';
    }
  } else {
    contactsTable.style.display = 'none';
    if (contactsEmptyMessage) {
      contactsEmptyMessage.style.display = '';
    }
  }
}

async function handleContactArchive(contactId) {
  if (contactId === null || contactId === undefined || contactId === '') return;
  const url = getContactArchiveUrl(contactId);
  if (!url) return;
  try {
    const resp = await csrfFetch(url, { method: 'POST' });
    let data = null;
    try { data = await resp.json(); } catch (e) { data = null; }
    if (!resp.ok || !data || data.ok !== true) {
      const detail = data && (data.message || data.error || data.detail);
      const baseMessage = tContacts('archive_error', 'We couldn\'t archive the contact');
      window.alert(detail ? `${baseMessage}: ${detail}` : baseMessage);
      return;
    }
    let removedRow = null;
    if (contactsTable) {
      contactsTable.querySelectorAll('tr.contact-row').forEach((candidate) => {
        if (removedRow) return;
        if (String(candidate.getAttribute('data-contact-id')) === String(contactId)) {
          removedRow = candidate;
        }
      });
    }
    if (removedRow) {
      removedRow.remove();
    }
    if (state.row && String(state.row.getAttribute('data-contact-id')) === String(contactId)) {
      closePanel();
    }
    reflectContactsEmpty();
    await refreshContacts({ silent: true });
    await refreshArchivedContacts({ silent: true });
  } catch (err) {
    window.alert(tContacts('archive_unexpected_error', 'Unexpected error while archiving the contact.'));
  }
}

async function handleContactRestore(contactId) {
  if (contactId === null || contactId === undefined || contactId === '') return;
  const url = getContactRestoreUrl(contactId);
  if (!url) return;
  try {
    const resp = await csrfFetch(url, { method: 'POST' });
    let data = null;
    try { data = await resp.json(); } catch (e) { data = null; }
    if (!resp.ok || !data || data.ok !== true) {
      const detail = data && (data.message || data.error || data.detail);
      const baseRestoreMessage = tContacts('unarchive_error', 'We couldn\'t unarchive the contact');
      window.alert(detail ? `${baseRestoreMessage}: ${detail}` : baseRestoreMessage);
      return;
    }
    if (contactsArchivedTable) {
      const row = contactsArchivedTable.querySelector(`tr[data-contact-id="${String(contactId)}"]`);
      if (row) {
        row.remove();
      }
    }
    await refreshContacts({ silent: true, highlightId: contactId });
    await refreshArchivedContacts({ silent: true });
  } catch (err) {
    window.alert(tContacts('unarchive_unexpected_error', 'Unexpected error while unarchiving the contact.'));
  }
}

function wireContactEditButton(btn, row) {
  if (!btn || btn._wiredContactEdit) return;
  btn._wiredContactEdit = true;
  btn.addEventListener('click', (ev) => {
    ev.stopPropagation();
    const target = row || btn.closest('tr.contact-row');
    if (target) {
      showContact(target);
    }
  });
}

function wireContactArchiveButton(btn, row) {
  if (!btn || btn._wiredContactArchive) return;
  btn._wiredContactArchive = true;
  btn.addEventListener('click', (ev) => {
    ev.stopPropagation();
    const target = row || btn.closest('tr.contact-row');
    const contactId = btn.getAttribute('data-contact-id') || target?.getAttribute('data-contact-id');
    const contactName = btn.getAttribute('data-contact-name') || target?.getAttribute('data-contact-name') || '';
    const contactTax = btn.getAttribute('data-contact-tax') || target?.getAttribute('data-contact-tax') || '';
    handleContactArchive(contactId);
  });
}

function wireContactActionButtons(scope) {
  if (!scope) return;
  const buttons = scope instanceof HTMLElement && scope.matches('button.action-btn')
    ? [scope]
    : scope.querySelectorAll('button.action-btn');
  buttons.forEach((btn) => {
    const action = btn.getAttribute('data-action');
    const row = btn.closest('tr.contact-row');
    if (action === 'edit') {
      wireContactEditButton(btn, row);
    } else if (action === 'archive') {
      wireContactArchiveButton(btn, row);
    }
  });
}

function wireContactRow(row) {
  if (!row || row._wired) return;
  row._wired = true;
  wireContactActionButtons(row);
  row.addEventListener('click', () => {
    showContact(row);
  });
}

function buildContactRow(contact) {
  const tr = document.createElement('tr');
  tr.className = 'contact-row';
  tr.setAttribute('data-contact-id', contact?.id ?? '');
  tr.setAttribute('data-contact-name', contact?.name ?? '');
  tr.setAttribute('data-contact-tax', contact?.tax_id ?? '');

  const nameCell = document.createElement('td');
  nameCell.className = 'contact-name-cell';
  nameCell.textContent = contact?.name || '';
  tr.appendChild(nameCell);

  const taxCell = document.createElement('td');
  taxCell.textContent = contact?.tax_id || '';
  tr.appendChild(taxCell);

  const createdCell = document.createElement('td');
  if (contact?.created_at) {
    const createdStr = String(contact.created_at);
    createdCell.textContent = createdStr.slice(0, 10);
  } else {
    createdCell.textContent = '-';
  }
  tr.appendChild(createdCell);

  const actionsCell = document.createElement('td');
  actionsCell.className = 'actions-cell';
  const stack = document.createElement('div');
  stack.className = 'actions-stack';
  actionsCell.appendChild(stack);

  const editBtn = document.createElement('button');
  editBtn.type = 'button';
  editBtn.className = 'action-btn action-edit';
  editBtn.setAttribute('data-action', 'edit');
  editBtn.setAttribute('data-contact-id', contact?.id ?? '');
  editBtn.setAttribute('data-contact-name', contact?.name ?? '');
  editBtn.setAttribute('data-contact-tax', contact?.tax_id ?? '');
  const contactEditLabel = ACTION_LABELS.edit || 'Editar';
  editBtn.setAttribute('title', contactEditLabel);
  editBtn.setAttribute('aria-label', contactEditLabel);
  editBtn.innerHTML = ACTION_ICONS.edit;

  const archiveBtn = document.createElement('button');
  archiveBtn.type = 'button';
  archiveBtn.className = 'action-btn action-archive';
  archiveBtn.setAttribute('data-action', 'archive');
  archiveBtn.setAttribute('data-contact-id', contact?.id ?? '');
  archiveBtn.setAttribute('data-contact-name', contact?.name ?? '');
  archiveBtn.setAttribute('data-contact-tax', contact?.tax_id ?? '');
  const archiveLabel = ACTION_LABELS.archive || 'Archivar';
  archiveBtn.setAttribute('title', archiveLabel);
  archiveBtn.setAttribute('aria-label', archiveLabel);
  archiveBtn.innerHTML = ACTION_ICONS.archive;

  stack.appendChild(editBtn);
  stack.appendChild(archiveBtn);
  tr.appendChild(actionsCell);

  wireContactRow(tr);
  return tr;
}

function prependContactRow(contact) {
  if (!contactsTable) return;
  const tbody = contactsTable.querySelector('tbody');
  if (!tbody) return;
  const tr = buildContactRow(contact);
  tbody.insertBefore(tr, tbody.firstChild);
  if (contactsEmptyMessage) {
    contactsEmptyMessage.style.display = 'none';
    contactsEmptyMessage.setAttribute('hidden', '');
  }
  contactsTable.style.display = '';
  reflectContactsEmpty();
}

function renderContactsTable(rows, options = {}) {
  if (!contactsTable) return;
  const tbody = contactsTable.querySelector('tbody');
  if (!tbody) return;
  tbody.innerHTML = '';
  const collection = Array.isArray(rows) ? rows : [];
  if (!collection.length) {
    contactsTable.style.display = 'none';
    if (contactsEmptyMessage) {
      contactsEmptyMessage.style.display = '';
      contactsEmptyMessage.removeAttribute('hidden');
    }
    return;
  }
  contactsTable.style.display = '';
  if (contactsEmptyMessage) {
    contactsEmptyMessage.style.display = 'none';
    contactsEmptyMessage.setAttribute('hidden', '');
  }
  const highlightId = Object.prototype.hasOwnProperty.call(options, 'highlightId')
    ? String(options.highlightId ?? '')
    : null;
  collection.forEach((contact) => {
    const tr = buildContactRow(contact);
    if (highlightId && String(contact?.id ?? '') === highlightId) {
      tr.classList.add('row-recent');
      setTimeout(() => tr.classList.remove('row-recent'), 3500);
    }
    tbody.appendChild(tr);
  });
  reflectContactsEmpty();
}

function updateArchivedButtonIndicator(count) {
  if (!contactsArchivedToggleBtn) return;
  const numeric = Number(count);
  if (Number.isFinite(numeric) && numeric > 0) {
    contactsArchivedToggleBtn.textContent = `${contactsArchivedButtonLabel} (${numeric})`;
    contactsArchivedToggleBtn.setAttribute('data-count', String(numeric));
  } else {
    contactsArchivedToggleBtn.textContent = contactsArchivedButtonLabel;
    contactsArchivedToggleBtn.removeAttribute('data-count');
  }
}

function reflectArchivedListing(hasRows) {
  if (!contactsArchivedTable) return;
  if (hasRows) {
    contactsArchivedTable.removeAttribute('hidden');
    contactsArchivedTable.style.display = '';
    if (contactsArchivedEmpty) {
      contactsArchivedEmpty.style.display = 'none';
    }
  } else {
    contactsArchivedTable.setAttribute('hidden', '');
    contactsArchivedTable.style.display = 'none';
    if (contactsArchivedEmpty) {
      contactsArchivedEmpty.style.display = '';
    }
  }
}

function buildArchivedContactRow(contact) {
  const tr = document.createElement('tr');
  tr.className = 'archived-contact-row';
  tr.setAttribute('data-contact-id', contact?.id ?? '');

  const nameCell = document.createElement('td');
  nameCell.textContent = contact?.name || '';
  tr.appendChild(nameCell);

  const taxCell = document.createElement('td');
  taxCell.textContent = contact?.tax_id || '';
  tr.appendChild(taxCell);

  const archivedCell = document.createElement('td');
  const archivedAt = contact?.updated_at || contact?.created_at;
  archivedCell.textContent = archivedAt ? String(archivedAt).slice(0, 10) : '-';
  tr.appendChild(archivedCell);

  const actionsCell = document.createElement('td');
  actionsCell.className = 'actions-cell';
  const stack = document.createElement('div');
  stack.className = 'actions-stack';
  actionsCell.appendChild(stack);

  const restoreBtn = document.createElement('button');
  restoreBtn.type = 'button';
  restoreBtn.className = 'action-btn action-restore';
  restoreBtn.setAttribute('data-action', 'restore');
  restoreBtn.setAttribute('data-contact-id', contact?.id ?? '');
  const restoreLabel = ACTION_LABELS.restore || 'Desarchivar';
  restoreBtn.setAttribute('title', restoreLabel);
  restoreBtn.setAttribute('aria-label', restoreLabel);
  restoreBtn.innerHTML = ACTION_ICONS.restore;
  restoreBtn.addEventListener('click', (ev) => {
    ev.stopPropagation();
    const cid = restoreBtn.getAttribute('data-contact-id');
    handleContactRestore(cid);
  });

  stack.appendChild(restoreBtn);
  tr.appendChild(actionsCell);
  return tr;
}

function renderArchivedContacts(rows) {
  const collection = Array.isArray(rows) ? rows : [];
  updateArchivedButtonIndicator(collection.length);
  if (!contactsArchivedTable) {
    return;
  }
  const tbody = contactsArchivedTable.querySelector('tbody');
  if (!tbody) {
    return;
  }
  tbody.innerHTML = '';
  if (!collection.length) {
    reflectArchivedListing(false);
    return;
  }
  collection.forEach((contact) => {
    const tr = buildArchivedContactRow(contact);
    tbody.appendChild(tr);
  });
  reflectArchivedListing(true);
}

async function refreshContacts(options = {}) {
  if (!CONTACTS_API || !contactsTable) {
    return null;
  }
  if (contactsRefreshPromise) {
    return contactsRefreshPromise;
  }
  const silent = options && options.silent === true;
  const limit = options && typeof options.limit === 'number'
    ? Math.max(1, Math.min(1000, options.limit))
    : contactsPageLimit;
  const offset = options && typeof options.offset === 'number'
    ? Math.max(0, options.offset)
    : 0;
  const contactsRefreshError = tContacts('refresh_error', 'We couldn\'t refresh the contacts.');
  contactsRefreshPromise = (async () => {
    try {
      const url = new URL(CONTACTS_API, window.location.origin);
      url.searchParams.set('limit', String(limit));
      url.searchParams.set('offset', String(offset));
      const resp = await fetch(url.toString(), { cache: 'no-store' });
      if (!resp.ok) {
        if (!silent) {
          console.error(contactsRefreshError);
        }
        return null;
      }
      const data = await resp.json().catch(() => ({}));
      if (data && data.ok === false) {
        const message = data.error || data.message || contactsRefreshError;
        throw new Error(message);
      }
      const records = Array.isArray(data && data.records) ? data.records : [];
      renderContactsTable(records, options);
      return records;
    } catch (err) {
      if (!silent) {
        console.error(contactsRefreshError, err);
      }
      return null;
    } finally {
      contactsRefreshPromise = null;
    }
  })();
  return contactsRefreshPromise;
}

async function refreshArchivedContacts(options = {}) {
  if (!CONTACTS_ARCHIVED_API) {
    updateArchivedButtonIndicator(0);
    return null;
  }
  if (contactsArchivedRefreshPromise) {
    return contactsArchivedRefreshPromise;
  }
  const silent = options && options.silent === true;
  const limit = options && typeof options.limit === 'number'
    ? Math.max(1, Math.min(1000, options.limit))
    : contactsPageLimit;
  const offset = options && typeof options.offset === 'number'
    ? Math.max(0, options.offset)
    : 0;
  const archivedRefreshError = tContacts('refresh_archived_error', 'We couldn\'t refresh the archived contacts.');
  contactsArchivedRefreshPromise = (async () => {
    try {
      const url = new URL(CONTACTS_ARCHIVED_API, window.location.origin);
      url.searchParams.set('limit', String(limit));
      url.searchParams.set('offset', String(offset));
      const resp = await fetch(url.toString(), { cache: 'no-store' });
      if (!resp.ok) {
        if (!silent) {
          console.error(archivedRefreshError);
        }
        return null;
      }
      const data = await resp.json().catch(() => ({}));
      if (data && data.ok === false) {
        const message = data.error || data.message || archivedRefreshError;
        throw new Error(message);
      }
      const records = Array.isArray(data && data.records) ? data.records : [];
      renderArchivedContacts(records);
      return records;
    } catch (err) {
      if (!silent) {
        console.error(archivedRefreshError, err);
      }
      updateArchivedButtonIndicator(undefined);
      return null;
    } finally {
      contactsArchivedRefreshPromise = null;
    }
  })();
  return contactsArchivedRefreshPromise;
}

function configurePrimaryButton() {
  if (!primaryBtn) { return; }
  const createRecordLabel = tDrawer('create_record', 'Create record');
  const modifyRecordLabel = tDrawer('modify_record', 'Modify record');
  const createContactLabel = tDrawer('create_contact', 'Create contact');
  const recordCreatedLabel = tDrawer('record_created', 'Record created');
  const contactRequiredInvoice = tDrawer('contact_required_invoice', 'Select or create a verified contact before creating the invoice.');
  const contactRequiredRecord = tDrawer('contact_required_record', 'Create or validate the contact before creating the record.');
  const ctx = state.context;
  primaryBtn.classList.remove('warning');
  primaryBtn.removeAttribute('title');
  if (ctx === 'documents-new') {
    primaryBtn.textContent = createRecordLabel;
    primaryBtn.classList.add('btn-create');
    const contactReady = !!(state.manual && state.manual.contactId && asBoolFlag(state.manual.contact?.verified));
    const canCreate = contactReady && hasInvoiceDirty();
    primaryBtn.disabled = !canCreate;
    if (!contactReady) {
      primaryBtn.classList.add('warning');
      primaryBtn.setAttribute('title', contactRequiredInvoice);
    }
    configureSaveButton();
    return;
  }
  if (ctx === 'documents') {
    primaryBtn.textContent = modifyRecordLabel;
    primaryBtn.classList.remove('btn-create');
    primaryBtn.disabled = !hasInvoiceDirty();
    configureSaveButton();
    return;
  }
  if (ctx === 'contactos-new') {
    primaryBtn.textContent = createContactLabel;
    primaryBtn.classList.add('btn-create');
    primaryBtn.disabled = !hasContactDirty();
    configureSaveButton();
    return;
  }
  if (ctx === 'contactos') {
    primaryBtn.textContent = modifyRecordLabel;
    primaryBtn.classList.remove('btn-create');
    primaryBtn.disabled = !hasContactDirty();
    configureSaveButton();
    return;
  }
  primaryBtn.classList.add('btn-create');
  const invoice = state.invoice || {};
  const verified = asBoolFlag(invoice.verified);
  const requireContact = ctx === 'importar';
  const contactReady = requireContact ? isContactVerified(invoice) : true;

  // Check for duplicate invoices
  const isDuplicate = duplicateCheckResult && duplicateCheckResult.is_duplicate;
  const duplicateWarningLabel = tDrawer('duplicate_warning', 'This invoice is a duplicate. Modify the invoice number or contact to create the record.');

  primaryBtn.textContent = verified ? recordCreatedLabel : createRecordLabel;
  primaryBtn.disabled = verified || !contactReady || isDuplicate;

  if (verified) {
    primaryBtn.removeAttribute('title');
  } else if (isDuplicate) {
    primaryBtn.classList.add('warning');
    primaryBtn.setAttribute('title', duplicateWarningLabel);
  } else if (requireContact && !contactReady) {
    primaryBtn.classList.add('warning');
    primaryBtn.setAttribute('title', contactRequiredRecord);
  }
  configureSaveButton();
}

function configureSaveButton() {
  if (!saveBtn) { return; }
  const ctx = state.context;
  if (ctx !== 'importar') {
    saveBtn.style.display = 'none';
    saveBtn.disabled = true;
    saveBtn.classList.remove('loading');
    return;
  }
  saveBtn.style.display = '';
  saveBtn.disabled = !hasInvoiceDirty();
}

async function startManualInvoiceCreation() {
  resetManualState();
  state.context = 'documents-new';
  drawer.setAttribute('data-context', 'documents-new');
  state.row = null;
  state.invoice = { _items: [] };
  state.validation = { header: {}, items: [] };
  state.createContactUrl = manualContactCreateUrl;
  state.assignContactUrl = manualAssignContactUrl;
  state.contact = null;
  state.contactUpdateUrl = null;
  resetDirty();
  setPDF(null);
  panel?.classList.remove('contact-mode');
  setDrawerFeedback('');
  openPanel();
  const prefs = await fieldPrefStore.ensure().catch(() => fieldPrefStore.getSnapshot() || {});
  if (prefs) {
    state.prefs = prefs;
  } else if (!state.prefs) {
    state.prefs = fieldPrefStore.getSnapshot() || {};
  }
  renderInvoice(state.invoice, state.prefs, state.validation, 'documents-new');
  configurePrimaryButton();
}

async function submitManualInvoice() {
  const payload = collectManualInvoicePayload();
  const invoiceNumber = (payload.invoice_number || '').trim();
  if (!invoiceNumber) {
    setDrawerFeedback(tValidation('invoice_number_required', 'Enter the invoice number.'));
    return;
  }
  const contactReady = !!(state.manual && state.manual.contactId && asBoolFlag(state.manual.contact?.verified));
  if (!contactReady) {
    setDrawerFeedback(tDrawer('contact_required_invoice', 'Select or create a verified contact before creating the invoice.'));
    configurePrimaryButton();
    const card = drawerBody?.querySelector('.contact-card');
    if (card) {
      card.classList.add('attention');
      card.scrollIntoView({ behavior: 'smooth', block: 'center' });
      setTimeout(() => card.classList.remove('attention'), 800);
    }
    return;
  }
  payload.invoice_number = invoiceNumber;
  setDrawerFeedback('');
  if (primaryBtn) {
    primaryBtn.disabled = true;
    primaryBtn.classList.add('loading');
  }
  const body = {
    invoice: payload,
    items: [],
    contact_id: state.manual.contactId,
  };
  const formData = new FormData();
  formData.append('payload', JSON.stringify(body));
  if (state.manual.pdfFile) {
    formData.append('pdf', state.manual.pdfFile, state.manual.pdfName || state.manual.pdfFile.name || 'documento.pdf');
  }
  try {
    const resp = await fetch(manualInvoiceCreateUrl, {
      method: 'POST',
      body: formData,
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok || !data || data.ok === false) {
      let message = (data && (data.message || data.error));
      if (data && (data.error === 'invoice_exists' || data.error === 'duplicate_invoice_number')) {
        const duplicateMsg = IS_SPANISH
          ? 'Factura duplicada. Este número de factura ya está registrado para este contacto.'
          : 'Duplicated invoice. This invoice number is already registered for this contact.';
        message = tDocuments('duplicate_invoice_number', duplicateMsg);
      }
      message = message || tDocuments('manual_create_error', 'We couldn\'t create the manual invoice.');
      setDrawerFeedback(message, 'error');
      return;
    }
    const invoice = data.invoice || {};
    await refreshDocuments({
      highlightId: invoice && invoice.id != null ? String(invoice.id) : null,
      highlightNumber: invoice && invoice.invoice_number != null ? String(invoice.invoice_number) : null,
    });
    setDrawerFeedback('');
    resetManualState();
    closePanel();
  } catch (err) {
    setDrawerFeedback(err?.message || tDocuments('manual_create_error', 'We couldn\'t create the manual invoice.'), 'error');
  } finally {
    if (primaryBtn) {
      primaryBtn.disabled = false;
      primaryBtn.classList.remove('loading');
    }
  }
}

async function startManualContactCreation() {
  state.context = 'contactos-new';
  drawer.setAttribute('data-context', 'contactos-new');
  state.row = null;
  state.contact = {};
  state.contactUpdateUrl = null;
  state.invoice = null;
  resetDirty();
  setPDF(null);
  panel?.classList.add('contact-mode');
  openPanel();
  if (titleMain) {
    titleMain.textContent = tDrawer('new_contact', 'New contact');
  }
  if (metaEl) {
    metaEl.textContent = '';
  }
  const prefs = await fieldPrefStore.ensure().catch(() => fieldPrefStore.getSnapshot() || {});
  if (prefs) {
    state.prefs = prefs;
  } else if (!state.prefs) {
    state.prefs = fieldPrefStore.getSnapshot() || {};
  }
  drawerBody.innerHTML = '';
  drawerBody.appendChild(buildContactView({}, state.prefs));
  configurePrimaryButton();
}

async function submitManualContact() {
  const payload = collectContactFormValues();
  if (!payload.name) {
    window.alert(tContacts('name_required', 'Enter the contact name.'));
    return;
  }
  if (!payload.tax_id) {
    window.alert(tContacts('tax_id_required', 'Enter the contact tax ID.'));
    return;
  }
  if (primaryBtn) {
    primaryBtn.disabled = true;
    primaryBtn.classList.add('loading');
  }
  try {
    const resp = await fetch(manualContactCreateUrl, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok || !data || data.ok === false) {
      const message = (data && (data.error || data.message)) || tContacts('create_error', 'We couldn\'t create the contact.');
      throw new Error(message);
    }
    const contact = data.contact || {};
    await refreshContacts({
      highlightId: contact && contact.id != null ? String(contact.id) : null,
    });
    closePanel();
  } catch (err) {
    if (primaryBtn) {
      primaryBtn.disabled = false;
    }
    window.alert(err?.message || tContacts('create_error', 'We couldn\'t create the contact.'));
  } finally {
    primaryBtn?.classList.remove('loading');
  }
}

docsAddBtn?.addEventListener('click', () => {
  startManualInvoiceCreation();
});

contactsAddBtn?.addEventListener('click', () => {
  startManualContactCreation();
});

contactsArchivedToggleBtn?.addEventListener('click', async () => {
  if (!contactsArchivedPanel) return;
  contactsArchivedPanel.removeAttribute('hidden');
  contactsArchivedPanel.style.display = '';
  await refreshArchivedContacts({ silent: true });
});

contactsArchivedCloseBtn?.addEventListener('click', () => {
  if (!contactsArchivedPanel) return;
  contactsArchivedPanel.setAttribute('hidden', '');
  contactsArchivedPanel.style.display = 'none';
});

refreshArchivedContacts({ silent: true });

async function applyInvoiceChanges(triggerBtn, options = {}) {
  const btn = triggerBtn || primaryBtn;
  if (!btn) return;
  const headerPayload = Object.assign({}, (state.dirty && state.dirty.header) || {});
  const itemEntries = Object.entries((state.dirty && state.dirty.items) || {});
  if (Object.keys(headerPayload).length === 0 && itemEntries.length === 0) {
    configurePrimaryButton();
    configureSaveButton();
    return;
  }
  btn.disabled = true;
  btn.classList.add('loading');
  let success = false;
  try {
    if (Object.keys(headerPayload).length) {
      ['issue_date', 'due_date'].forEach((field) => {
        if (Object.prototype.hasOwnProperty.call(headerPayload, field)) {
          const candidate = normalizeDateString(headerPayload[field]);
          headerPayload[field] = candidate || null;
        }
      });
      const res = await saveFields(headerPayload);
      const invUp = (res && res.invoice) || {};
      if (typeof saveFields._updateRow === 'function') {
        saveFields._updateRow(invUp);
      }
      const merged = Object.assign({}, state.invoice || {}, invUp || {});
      merged._items = (state.invoice && state.invoice._items) || [];
      state.invoice = merged;
      Object.keys(headerPayload).forEach((key) => {
        const value = Object.prototype.hasOwnProperty.call(invUp, key) ? invUp[key] : headerPayload[key];
        const normalized = (value === null || value === undefined) ? '' : String(value);
        const input = drawerBody?.querySelector(`.kv-val input[name="${key}"]`);
        if (input) {
          input.value = normalized;
          input.dataset.original = normalized;
        }
        if (CONTACT_ADDRESS_FIELDS.includes(key)) {
          setInvoiceValue(state.invoice, key, normalized);
        }
      });
      if (CONTACT_ADDRESS_FIELDS.some((field) => Object.prototype.hasOwnProperty.call(headerPayload, field))) {
        const textarea = drawerBody?.querySelector('.kv-val textarea[name="contact_full_address"]');
        if (textarea) {
          const updatedParts = CONTACT_ADDRESS_FIELDS.map((field) => {
            const value = Object.prototype.hasOwnProperty.call(invUp, field) ? invUp[field] : headerPayload[field];
            return (value === null || value === undefined) ? '' : String(value);
          });
          textarea.value = formatFullAddress(updatedParts);
          textarea.dataset.original = JSON.stringify(updatedParts);
        }
      }
      if (res && res.validation) {
        state.validation = res.validation;
      }
    }
    if (itemEntries.length) {
      const itemsArray = Array.isArray((state.invoice && state.invoice._items)) ? state.invoice._items : [];
      for (const [lineKey, changes] of itemEntries) {
        const payload = Object.assign({}, changes || {});
        const res = await saveItemFields(lineKey, payload);
        const up = (res && res.item) || {};
        const lastValidation = res && res.validation;
        if (lastValidation) {
          state.validation = lastValidation;
        }
        const normalizedLine = String(lineKey);
        let targetItem = itemsArray.find((entry) => String(entry?.line_number ?? entry?.line ?? '') === normalizedLine);
        if (!targetItem) {
          const idx = Number(normalizedLine);
          if (Number.isInteger(idx) && itemsArray[idx]) {
            targetItem = itemsArray[idx];
          }
        }
        // Update item fields, handling both base fields and custom fields
        const BASE_ITEM_FIELDS = new Set(['description', 'quantity', 'net_price', 'discount_rate', 'net_total', 'vat_rate', 'gross_total', 'line_number']);
        Object.keys(payload).forEach((key) => {
          let value;
          // Check if value is in response directly or in custom_fields
          if (Object.prototype.hasOwnProperty.call(up, key)) {
            value = up[key];
          } else if (up.custom_fields && Object.prototype.hasOwnProperty.call(up.custom_fields, key)) {
            value = up.custom_fields[key];
          } else {
            value = payload[key];
          }
          if (targetItem) {
            if (BASE_ITEM_FIELDS.has(key)) {
              targetItem[key] = value;
            } else {
              // Custom field - store in custom_fields
              if (!targetItem.custom_fields) targetItem.custom_fields = {};
              targetItem.custom_fields[key] = value;
            }
          }
        });
      }
    }
    if (state.validation) {
      applyValidationState(state.validation);
    }
    resetDirty();
    success = true;
  } catch (err) {
    if (err.code === 'duplicate_invoice_number') {
      const duplicateMsg = IS_SPANISH
        ? 'Factura duplicada. Este número de factura ya está registrado para este contacto.'
        : 'Duplicated invoice. This invoice number is already registered for this contact.';
      setDrawerFeedback(tDocuments('duplicate_invoice_number', duplicateMsg), 'error');
    } else {
      window.alert(tError('database_error', 'There was an error while saving the data. Please try again.'));
    }
  } finally {
    btn.classList.remove('loading');
    if (!success) {
      btn.disabled = false;
    }
    configurePrimaryButton();
    configureSaveButton();
  }
  if (success) {
    const opts = options || {};
    const closeOnSuccess = Object.prototype.hasOwnProperty.call(opts, 'closeOnSuccess')
      ? !!opts.closeOnSuccess
      : (state.context === 'documents' && btn === primaryBtn);
    const refreshValidation = Object.prototype.hasOwnProperty.call(opts, 'refreshValidation')
      ? !!opts.refreshValidation
      : (state.context === 'importar');
    if (refreshValidation) {
      await refreshInvoiceAfterSave();
    }
    if (closeOnSuccess) {
      closePanel();
    }
    const invoiceSnapshot = state.invoice || {};
    const highlightId = invoiceSnapshot && invoiceSnapshot.id != null
      ? String(invoiceSnapshot.id)
      : (invoiceSnapshot && invoiceSnapshot.invoice_id != null ? String(invoiceSnapshot.invoice_id) : null);
    const highlightNumber = invoiceSnapshot && invoiceSnapshot.invoice_number != null
      ? String(invoiceSnapshot.invoice_number)
      : null;
    if (state.context === 'documents') {
      await refreshDocuments({
        highlightId,
        highlightNumber,
        silent: true,
      });
    } else if (state.context === 'importar') {
      await refreshPending();
      await refreshDocuments({
        highlightId,
        highlightNumber,
        silent: true,
      });
    }
  }
}

async function refreshInvoiceAfterSave() {
  if (state.context !== 'importar') { return; }
  const currentInvoice = state.invoice || {};
  const invoiceId = currentInvoice.id ?? currentInvoice.invoice_id;
  if (invoiceId === null || invoiceId === undefined || invoiceId === '' || !drawerBody) return;
  try {
    const resp = await fetch(detailUrlTpl.replace('__INV__', encodeURIComponent(String(invoiceId))));
    if (!resp.ok) return;
    const data = await resp.json();
    const invoice = Object.assign({}, currentInvoice, data.invoice || {});
    invoice._items = Array.isArray(data.items) ? data.items : [];
    state.invoice = invoice;
    state.validation = data.validation || { header: {}, items: [] };
    if (data.pdf_url) {
      setPDF(data.pdf_url);
    }
    const mergedId = state.invoice ? (state.invoice.id ?? state.invoice.invoice_id) : null;
    if (mergedId !== null && mergedId !== undefined && mergedId !== '') {
      const encodedId = encodeURIComponent(String(mergedId));
      saveFields._url = updateUrlTpl.replace('__INV__', encodedId);
      saveItemFields._tpl_current = itemUpdateTpl.replace('__INV__', encodedId);
    }
    renderInvoice(state.invoice, state.prefs, state.validation, state.context);
  } catch (err) {
    console.error(tDocuments('refresh_invoice_error', 'We couldn\'t refresh the invoice after saving.'), err);
  }
}

async function applyContactChanges() {
  if (!primaryBtn) return;
  const payload = Object.assign({}, (state.dirty && state.dirty.contact) || {});
  if (Object.keys(payload).length === 0) {
    configurePrimaryButton();
    return;
  }
  primaryBtn.disabled = true;
  primaryBtn.classList.add('loading');
  let success = false;
  try {
    const res = await saveContactFields(payload);
    const updated = (res && res.contact) || {};
    const merged = Object.assign({}, state.contact || {});
    Object.keys(payload).forEach((key) => {
      merged[key] = payload[key];
    });
    if (updated && typeof updated === 'object') {
      Object.keys(updated).forEach((key) => {
        merged[key] = updated[key];
      });
    }
    state.contact = merged;
    const updateKeys = new Set([
      ...Object.keys(payload),
      ...(updated && typeof updated === 'object' ? Object.keys(updated) : []),
    ]);
    updateKeys.forEach((key) => {
      const value = Object.prototype.hasOwnProperty.call(updated, key) ? updated[key] : merged[key];
      updateContactFieldValue(key, value);
    });
    if (state.row) {
      const contact = state.contact || {};
      const cells = state.row.querySelectorAll('td');
      if (cells && cells.length >= 3) {
        if (payload.name !== undefined || updated.name !== undefined) {
          cells[0].textContent = contact.name || '';
        }
        if (payload.tax_id !== undefined || updated.tax_id !== undefined) {
          cells[1].textContent = contact.tax_id || '';
        }
      }
      state.row.setAttribute('data-contact-name', contact.name || '');
      state.row.setAttribute('data-contact-tax', contact.tax_id || '');
      state.row.querySelectorAll('td.actions-cell button[data-action]').forEach((btn) => {
        btn.setAttribute('data-contact-name', contact.name || '');
        btn.setAttribute('data-contact-tax', contact.tax_id || '');
      });
    }
    if (titleMain) {
      titleMain.textContent = tDrawer('contact_detail_title', 'Contact detail');
    }
    if (metaEl) {
      const metaPieces = [];
      if ((state.contact && state.contact.name)) { metaPieces.push(String(state.contact.name)); }
      if ((state.contact && state.contact.tax_id)) { metaPieces.push(String(state.contact.tax_id)); }
      metaEl.textContent = metaPieces.join(' · ');
    }
    resetDirty();
    success = true;
  } catch (err) {
    window.alert(tError('database_error', 'There was an error while saving the data. Please try again.'));
  } finally {
    primaryBtn.classList.remove('loading');
    if (!success) {
      primaryBtn.disabled = false;
    }
    configurePrimaryButton();
    if (success) {
      const contactId = state.contact && state.contact.id != null
        ? String(state.contact.id)
        : (state.contact && state.contact.contact_id != null ? String(state.contact.contact_id) : null);
      await refreshContacts({
        highlightId: contactId,
        silent: true,
      });
      closePanel();
    }
  }
}

primaryBtn?.addEventListener('click', async () => {
  if (!primaryBtn) return;
  const ctx = state.context;
  if (ctx === 'documents-new') {
    await submitManualInvoice();
    return;
  }
  if (ctx === 'contactos-new') {
    await submitManualContact();
    return;
  }
  if (ctx === 'documents') {
    if (!hasInvoiceDirty()) return;
    await applyInvoiceChanges(primaryBtn, { closeOnSuccess: true, refreshValidation: false });
    return;
  }
  if (ctx === 'contactos') {
    if (!hasContactDirty()) return;
    await applyContactChanges();
    return;
  }
  const invoice = state.invoice;
  if (!invoice) return;
  if (asBoolFlag(invoice.verified)) {
    closePanel();
    return;
  }
  if (ctx === 'importar' && !isContactVerified(invoice)) {
    configurePrimaryButton();
    const card = drawerBody?.querySelector('.contact-card.pending');
    if (card) {
      card.classList.add('attention');
      card.scrollIntoView({ behavior: 'smooth', block: 'center' });
      setTimeout(() => card.classList.remove('attention'), 700);
      try { card.focus({ preventScroll: true }); } catch (e) { /* ignore */ }
      card.dispatchEvent(new Event('click', { bubbles: true }));
    }
    return;
  }
  try {
    primaryBtn.disabled = true;
    primaryBtn.classList.add('loading');

    // Auto-save logic: capture dirty fields
    const headerPayload = Object.assign({}, (state.dirty && state.dirty.header) || {});
    headerPayload.verified = true;
    headerPayload.id = invoice.id;

    // Save dirty items if any
    const itemEntries = Object.entries((state.dirty && state.dirty.items) || {});
    if (itemEntries.length) {
      for (const [lineKey, changes] of itemEntries) {
        try {
          await saveItemFields(lineKey, changes);
        } catch (err) {
          console.error('Failed to auto-save item line ' + lineKey, err);
        }
      }
    }

    const res = await saveFields(headerPayload);
    const invUp = (res && res.invoice) || {};
    invoice.verified = asBoolFlag(invUp.verified);
    configurePrimaryButton();
    if (typeof saveFields._updateRow === 'function') {
      saveFields._updateRow(invUp);
    }
    // Clear dirty state since we just saved everything
    resetDirty();

    const highlightId = (invUp && invUp.id != null)
      ? String(invUp.id)
      : (invoice.id != null ? String(invoice.id) : (invoice.invoice_id != null ? String(invoice.invoice_id) : null));
    const highlightNumber = (invUp && invUp.invoice_number != null)
      ? String(invUp.invoice_number)
      : (invoice.invoice_number != null ? String(invoice.invoice_number) : null);
    if (state.context === 'importar') {
      await refreshPending();
    }
    await refreshDocuments({
      highlightId,
      highlightNumber,
      silent: true,
    });
    await refreshTracker({ silent: true });
    closePanel();
  } catch (e) {
    primaryBtn.disabled = false;
    if (e.code === 'duplicate_invoice_number') {
      const duplicateMsg = IS_SPANISH
        ? 'Factura duplicada. Este número de factura ya está registrado para este contacto.'
        : 'Duplicated invoice. This invoice number is already registered for this contact.';
      setDrawerFeedback(tDocuments('duplicate_invoice_number', duplicateMsg), 'error');
    } else {
      window.alert(tError('save_error', 'Error while saving/verifying the record.'));
    }
  } finally {
    primaryBtn.classList.remove('loading');
  }
});

saveBtn?.addEventListener('click', async () => {
  if (!saveBtn || saveBtn.disabled) return;
  if (state.context !== 'importar') return;
  if (!hasInvoiceDirty()) return;
  await applyInvoiceChanges(saveBtn, { closeOnSuccess: false, refreshValidation: true });
});

const ACTION_ICONS = Object.freeze({
  edit: '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M4 20h4.25L20.37 7.88a2.4 2.4 0 0 0-3.39-3.39L4.86 16.61z"/><path d="m14.83 5.17 4 4"/><path d="M4 20v-4.25"/></svg>',
  reprocess: '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M21 6.5A9 9 0 0 0 6.3 4.3L4 6.5"/><path d="M3 3v5h5"/><path d="M3 17.5A9 9 0 0 0 17.7 19.7L20 17.5"/><path d="M21 21v-5h-5"/></svg>',
  delete: '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M6 7h12"/><path d="M10 7V5h4v2"/><rect x="7.5" y="7" width="9" height="12" rx="1" ry="1"/><path d="M10 11v6"/><path d="M14 11v6"/></svg>',
  archive: '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7h16v3H4z"/><path d="M6 10v8a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2v-8"/><polyline points="10 14 12 16 14 14"/><line x1="12" y1="16" x2="12" y2="12"/><path d="M9 4h6l2 3H7z"/></svg>',
  restore: '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 7 12 4 15 7"/><line x1="12" y1="4" x2="12" y2="16"/><rect x="5" y="16" width="14" height="4" rx="1" ry="1"/></svg>',
});

const DIGEST_API = `{{ url_for('mailbox.mailbox_import_digest_json', mailbox_id=mailbox_id) }}`;
const DELETE_URL_TEMPLATE = {{ url_for('mailbox.mailbox_document_delete', mailbox_id = mailbox_id, invoice_id = 0) | tojson }}.replace('/documentos/0', '/documentos/__INVOICE_ID__');
const REPROCESS_URL_TEMPLATE = {{ url_for('mailbox.mailbox_document_reprocess', mailbox_id = mailbox_id, invoice_id = 0) | tojson }}.replace('/documentos/0/reprocesar', '/documentos/__INVOICE_ID__/reprocesar');
const ERROR_ACK_URL = `{{ url_for('mailbox.mailbox_acknowledge_error', mailbox_id=mailbox_id) }}`;
const importarRoot = document.getElementById('importar-root');
const pendingTable = document.getElementById('unreviewed-table');
const pendingEmpty = document.getElementById('pending-empty');
const statPending = document.getElementById('stat-pending');
const statErrors = document.getElementById('stat-errors');
const statProcessing = document.getElementById('stat-processing');
const feedbackEl = document.getElementById('import-feedback');
const statusErrorsItem = importarRoot ? importarRoot.querySelector('.status-item[data-kind="errors"]') : null;
const statusProcessingItem = importarRoot ? importarRoot.querySelector('.status-item[data-kind="processing"]') : null;
const trackerDataAttr = importarRoot ? importarRoot.getAttribute('data-tracker') : null;
let initialTracker = {};
if (trackerDataAttr) {
  try { initialTracker = JSON.parse(trackerDataAttr) || {}; } catch (e) { initialTracker = {}; }
}
let stateIntervalId = null;
const errorDetails = [];
let latestProcessingList = [];
let latestProcessingCount = 0;
const MAX_ERROR_RECORDS = 100;
let statusPopover = null;
let processingPollId = null;
let digestRefreshPromise = null;
let docsRefreshPromise = null;

function updateErrorBadge(count) {
  const total = Number.isFinite(count) ? Number(count) : errorDetails.length;
  const display = formatCount(total);
  if (statErrors) {
    statErrors.textContent = display;
  }
  if (statusErrorsItem) {
    statusErrorsItem.setAttribute('data-error-count', display);
  }
}

const PROCESSING_POLL_INTERVAL = 60 * 1000;

function ensureProcessingPoll() {
  if (latestProcessingCount > 0) {
    if (!processingPollId) {
      processingPollId = window.setInterval(() => {
        refreshImportDigest({ silent: true });
      }, PROCESSING_POLL_INTERVAL);
    }
  } else if (processingPollId) {
    window.clearInterval(processingPollId);
    processingPollId = null;
  }
}

async function refreshTracker(options = {}) {
  return await refreshImportDigest(options);
}

function applyTrackerSnapshot(snapshot) {
  if (!snapshot || typeof snapshot !== 'object') {
    return;
  }

  const processingRaw = Array.isArray(snapshot.processing) ? snapshot.processing : [];
  const processing = processingRaw
    .map((name) => (typeof name === 'string' ? name.trim() : ''))
    .filter((name) => name)
    .slice(0, 60);
  latestProcessingList = processing.slice(0);

  const processingCount = Number(snapshot.processing_count);
  const processingTotal = Number.isFinite(processingCount) ? processingCount : latestProcessingList.length;
  latestProcessingCount = processingTotal;
  if (statProcessing) {
    statProcessing.textContent = formatCount(processingTotal);
  }
  statusPopover?.refreshProcessing(latestProcessingList);

  errorDetails.length = 0;
  const errors = Array.isArray(snapshot.errors) ? snapshot.errors : [];
  errors.slice(0, MAX_ERROR_RECORDS).forEach((entry) => {
    if (!entry || typeof entry !== 'object') {
      return;
    }
    const name = sanitizeName(entry.name);
    const codeRaw = typeof entry.code === 'string' ? entry.code.trim() : '';
    const type = codeRaw || 'unknown';
    const labelRaw = typeof entry.label === 'string' ? entry.label.trim() : '';
    const displayLabel = labelRaw || type;
    const detail = sanitizeDetail(entry.detail);
    const token = (typeof entry.token === 'string' && entry.token.trim()) ? entry.token.trim() : '';
    const rowId = (typeof entry.id === 'string' && entry.id.trim()) ? entry.id.trim() : '';
    const key = token || rowId || `${name.toLowerCase()}||${type.toLowerCase()}`;
    errorDetails.push({
      key,
      name,
      type: displayLabel,
      code: type,
      detail,
      token: token || null,
      rowId: rowId || null,
    });
  });

  const errorCount = Number(snapshot.error_count);
  updateErrorBadge(Number.isFinite(errorCount) ? errorCount : undefined);
  statusPopover?.refreshErrors(errorDetails);
  ensureProcessingPoll();
}

function loadStoredErrors() {
  if (initialTracker && Object.keys(initialTracker).length) {
    applyTrackerSnapshot(initialTracker);
    initialTracker = {};
    return;
  }
  updateErrorBadge();
  statusPopover?.refreshErrors(errorDetails);
}

async function acknowledgeErrorByKey(key) {
  if (!key) return;
  const idx = errorDetails.findIndex((entry) => entry.key === key);
  if (idx < 0) return;
  const entry = errorDetails[idx];
  const payload = {};
  if (entry && entry.token) {
    payload.token = entry.token;
  }
  if (entry && entry.name) {
    payload.file_name = entry.name;
  }
  try {
    const resp = await fetch(ERROR_ACK_URL, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Requested-With': 'XMLHttpRequest',
        'X-CSRF-Token': CSRF_TOKEN,
      },
      body: JSON.stringify(payload),
    });
    if (!resp.ok) {
      throw new Error(tImport('error_acknowledge', 'We couldn\'t acknowledge the error.'));
    }
    const data = await resp.json();
    if (!data || data.ok !== true) {
      throw new Error((data && data.error) || tImport('error_acknowledge', 'We couldn\'t acknowledge the error.'));
    }
    if (data.tracker) {
      applyTrackerSnapshot(data.tracker);
    } else {
      errorDetails.splice(idx, 1);
      updateErrorBadge();
      statusPopover?.refreshErrors(errorDetails);
    }
  } catch (err) {
    const message = (err && err.message) ? err.message : tImport('error_acknowledge', 'We couldn\'t acknowledge the error.');
    if (feedbackEl) {
      feedbackEl.style.color = 'var(--error)';
      feedbackEl.textContent = message;
      setTimeout(() => {
        if (feedbackEl.textContent === message) {
          feedbackEl.textContent = '';
        }
      }, 4000);
    } else {
      window.alert(message);
    }
  }
}

function sanitizeName(name) {
  if (typeof name === 'string' && name.trim()) {
    return name.trim();
  }
  return tDocuments('untitled_document', 'Untitled document');
}

function sanitizeDetail(detail) {
  if (typeof detail === 'string' && detail.trim()) {
    return detail.trim();
  }
  return '';
}

function createStatusPopover() {
  const container = document.createElement('div');
  container.id = 'status-popover';
  container.className = 'status-popover';
  container.setAttribute('hidden', '');
  const header = document.createElement('div');
  header.className = 'status-popover-header';
  const titleEl = document.createElement('div');
  titleEl.className = 'status-popover-title';
  const closeBtn = document.createElement('button');
  closeBtn.type = 'button';
  closeBtn.className = 'status-popover-close';
  closeBtn.setAttribute('aria-label', tCommon('close', 'Close'));
  closeBtn.innerHTML = '&times;';
  header.appendChild(titleEl);
  header.appendChild(closeBtn);
  const body = document.createElement('div');
  body.className = 'status-popover-body';
  container.appendChild(header);
  container.appendChild(body);
  document.body.appendChild(container);

  let currentKind = null;
  let currentAnchor = null;

  function render(kind, items) {
    body.innerHTML = '';
    if (kind === 'errors') {
      titleEl.textContent = formatText(tImport('errors_popover_title', 'Errors ({count})'), { count: items.length });
      if (!items.length) {
        const empty = document.createElement('div');
        empty.className = 'status-popover-empty';
        empty.textContent = tImport('no_recent_errors', 'No recent errors.');
        body.appendChild(empty);
        return;
      }
      items.slice(0, 40).forEach((entry) => {
        const item = document.createElement('div');
        item.className = 'status-popover-item';
        item.setAttribute('data-key', entry.key || '');
        const copyWrap = document.createElement('div');
        copyWrap.className = 'item-copy';
        const nameEl = document.createElement('div');
        nameEl.className = 'item-name';
        nameEl.textContent = entry.name;
        copyWrap.appendChild(nameEl);
        const metaEl = document.createElement('div');
        metaEl.className = 'item-meta';
        const typeEl = document.createElement('span');
        typeEl.className = 'item-type';
        typeEl.textContent = entry.type || 'error';
        metaEl.appendChild(typeEl);
        copyWrap.appendChild(metaEl);
        if (entry.detail) {
          const detailEl = document.createElement('div');
          detailEl.className = 'item-detail';
          detailEl.textContent = entry.detail;
          copyWrap.appendChild(detailEl);
        }
        const ackBtn = document.createElement('button');
        ackBtn.type = 'button';
        ackBtn.className = 'item-action';
        ackBtn.textContent = tCommon('ok', 'OK');
        ackBtn.setAttribute('aria-label', tImport('acknowledge_error_confirm', 'Mark error as resolved'));
        ackBtn.addEventListener('click', (ev) => {
          ev.stopPropagation();
          acknowledgeErrorByKey(entry.key);
        });
        item.appendChild(copyWrap);
        item.appendChild(ackBtn);
        body.appendChild(item);
      });
      return;
    }
    const names = Array.isArray(items) ? items : [];
    titleEl.textContent = formatText(tImport('processing_popover_title', 'Processing ({count})'), { count: latestProcessingCount });
    if (!names.length) {
      const empty = document.createElement('div');
      empty.className = 'status-popover-empty';
      empty.textContent = tImport('no_processing_files', 'No files currently processing.');
      body.appendChild(empty);
      return;
    }
    names.slice(0, 60).forEach((name) => {
      const item = document.createElement('div');
      item.className = 'status-popover-item';
      const nameEl = document.createElement('div');
      nameEl.className = 'item-name';
      nameEl.textContent = name;
      item.appendChild(nameEl);
      body.appendChild(item);
    });
  }

  function position(anchor) {
    if (!anchor) return;
    const rect = anchor.getBoundingClientRect();
    const anchorWidth = Math.max(rect.width, 160);
    container.style.width = `${Math.round(anchorWidth)}px`;
    container.style.minWidth = `${Math.round(anchorWidth)}px`;
    container.style.maxWidth = `${Math.round(anchorWidth)}px`;
    const viewportWidth = window.innerWidth || document.documentElement.clientWidth || 0;
    const viewportHeight = window.innerHeight || document.documentElement.clientHeight || 0;
    const boxWidth = container.offsetWidth;
    const boxHeight = container.offsetHeight;
    let top = rect.bottom + 8;
    if (top + boxHeight > viewportHeight - 12) {
      top = rect.top - boxHeight - 8;
    }
    if (top < 12) { top = 12; }
    let left = rect.left;
    if (left + boxWidth > viewportWidth - 12) {
      left = viewportWidth - boxWidth - 12;
    }
    if (left < 12) { left = 12; }
    container.style.top = `${Math.round(top)}px`;
    container.style.left = `${Math.round(left)}px`;
  }

  function hide() {
    if (currentAnchor) {
      currentAnchor.setAttribute('aria-expanded', 'false');
    }
    currentKind = null;
    currentAnchor = null;
    container.classList.remove('show');
    container.setAttribute('hidden', '');
    container.style.visibility = '';
    document.removeEventListener('mousedown', handleOutside, true);
    document.removeEventListener('keydown', handleKeydown, true);
    window.removeEventListener('resize', hide);
  }

  function show(kind, anchor, items) {
    if (!anchor) return;
    if (currentKind === kind && currentAnchor === anchor && container.classList.contains('show')) {
      hide();
      return;
    }
    currentKind = kind;
    currentAnchor = anchor;
    anchor.setAttribute('aria-expanded', 'true');
    render(kind, items);
    container.style.visibility = 'hidden';
    container.classList.add('show');
    container.removeAttribute('hidden');
    position(anchor);
    container.style.visibility = 'visible';
    document.addEventListener('mousedown', handleOutside, true);
    document.addEventListener('keydown', handleKeydown, true);
    window.addEventListener('resize', hide);
  }

  function refresh(kind, items) {
    if (!container.classList.contains('show') || kind !== currentKind) {
      return;
    }
    render(kind, items);
    position(currentAnchor);
  }

  function handleOutside(ev) {
    if (container.contains(ev.target)) return;
    if (currentAnchor && currentAnchor.contains(ev.target)) return;
    hide();
  }

  function handleKeydown(ev) {
    if (ev.key === 'Escape') { hide(); }
  }

  closeBtn.addEventListener('click', hide);

  return {
    showErrors(anchor, items) { show('errors', anchor, Array.isArray(items) ? items : []); },
    showProcessing(anchor, items) { show('processing', anchor, Array.isArray(items) ? items : []); },
    refreshErrors(items) { refresh('errors', Array.isArray(items) ? items : []); },
    refreshProcessing(items) { refresh('processing', Array.isArray(items) ? items : []); },
    hide,
  };
}

statusPopover = createStatusPopover();
statusErrorsItem?.setAttribute('aria-expanded', 'false');
statusProcessingItem?.setAttribute('aria-expanded', 'false');
if (importarRoot) {
  loadStoredErrors();
  statusPopover?.refreshErrors(errorDetails);
} else {
  updateErrorBadge();
}

const activateErrors = () => {
  statusPopover?.showErrors(statusErrorsItem, errorDetails);
};
const activateProcessing = () => {
  statusPopover?.showProcessing(statusProcessingItem, latestProcessingList);
};

statusErrorsItem?.addEventListener('click', (ev) => {
  ev.preventDefault();
  activateErrors();
});
statusErrorsItem?.addEventListener('keydown', (ev) => {
  if (ev.key === 'Enter' || ev.key === ' ') {
    ev.preventDefault();
    activateErrors();
  }
});
statusProcessingItem?.addEventListener('click', (ev) => {
  ev.preventDefault();
  activateProcessing();
});
statusProcessingItem?.addEventListener('keydown', (ev) => {
  if (ev.key === 'Enter' || ev.key === ' ') {
    ev.preventDefault();
    activateProcessing();
  }
});

function formatCount(val) {
  const num = Number(val);
  return Number.isFinite(num) ? String(num) : '0';
}
function formatProcessingValue(val) {
  const num = Number(val);
  return Number.isFinite(num) && num >= 0 ? Math.round(num) : 0;
}
function formatProcessedDate(display, raw) {
  if (typeof display === 'string' && display.trim()) {
    return display.trim();
  }
  if (!raw) return '-';
  try {
    const dt = new Date(raw);
    if (Number.isNaN(dt.getTime())) return '-';
    const day = String(dt.getDate()).padStart(2, '0');
    const month = String(dt.getMonth() + 1).padStart(2, '0');
    const year = dt.getFullYear();
    return `${day}/${month}/${year}`;
  } catch (e) {
    return '-';
  }
}
function handleTimedOut(entries) {
  // Timeout conditions are already surfaced through the tracker/error counter.
  // We no longer show inline feedback for timed out batches.
  if (!Array.isArray(entries) || !entries.length) return;
}
function applyStats(next) {
  if (!next || typeof next !== 'object') return;
  if (statPending && Object.prototype.hasOwnProperty.call(next, 'pending')) {
    statPending.textContent = formatCount(next.pending);
  }
  if (Object.prototype.hasOwnProperty.call(next, 'errors')) {
    const serverErrors = formatProcessingValue(next.errors);
    updateErrorBadge(serverErrors);
  } else {
    updateErrorBadge();
  }
  if (statProcessing && Object.prototype.hasOwnProperty.call(next, 'processing')) {
    const serverProcessing = formatProcessingValue(next.processing);
    latestProcessingCount = serverProcessing;
    statProcessing.textContent = formatCount(serverProcessing);
  }
}

const highlightSet = new Set();

function getDeleteUrl(invoiceId) {
  if (invoiceId === null || invoiceId === undefined || invoiceId === '') return null;
  return DELETE_URL_TEMPLATE.replace('__INVOICE_ID__', encodeURIComponent(String(invoiceId)));
}

function getReprocessUrl(invoiceId) {
  if (invoiceId === null || invoiceId === undefined || invoiceId === '') return null;
  return REPROCESS_URL_TEMPLATE.replace('__INVOICE_ID__', encodeURIComponent(String(invoiceId)));
}

async function handleDelete(invoiceId, invoiceNumber, docName) {
  if (invoiceId === null || invoiceId === undefined || invoiceId === '') return;
  const url = getDeleteUrl(invoiceId);
  if (!url) return;
  try {
    const resp = await csrfFetch(url, { method: 'DELETE' });
    if (!resp.ok) {
      let detail = '';
      try {
        const data = await resp.json();
        detail = data && data.error ? `: ${data.error}` : '';
      } catch (e) {/* ignore */ }
      const deleteMessage = tDocuments('delete_error', 'We couldn\'t delete the invoice');
      window.alert(detail ? `${deleteMessage}${detail}` : deleteMessage);
      return;
    }
    const currentId = drawer?.getAttribute('data-current-invoice-id');
    if (currentId && currentId === String(invoiceId)) {
      closePanel();
    }
    await refreshPending();
    await refreshDocuments({ silent: true });
    await refreshTracker({ silent: true });
  } catch (e) {
    window.alert(tDocuments('delete_unexpected_error', 'Unexpected error while deleting the invoice.'));
  }
}

// Track which invoices are being reprocessed
const reprocessingInvoices = new Set();

async function handleReprocess(invoiceId, invoiceNumber, docName, row) {
  if (invoiceId === null || invoiceId === undefined || invoiceId === '') return;
  const url = getReprocessUrl(invoiceId);
  if (!url) return;

  // Check if already being reprocessed
  if (reprocessingInvoices.has(String(invoiceId))) {
    return;
  }

  let rowEl = row || null;
  if (!rowEl && pendingTable) {
    pendingTable.querySelectorAll('tbody tr.doc-row').forEach((candidate) => {
      if (rowEl) return;
      if (!candidate) return;
      const idAttr = candidate.getAttribute('data-invoice-id');
      if (idAttr && idAttr === String(invoiceId)) {
        rowEl = candidate;
      }
    });
  }

  // Mark as reprocessing and disable buttons
  reprocessingInvoices.add(String(invoiceId));
  if (rowEl) {
    rowEl.classList.add('reprocessing');
    // Disable all action buttons in this row
    rowEl.querySelectorAll('button.action-btn').forEach(btn => {
      btn.disabled = true;
      btn.style.opacity = '0.5';
      btn.style.cursor = 'not-allowed';
    });
  }

  const currentId = drawer?.getAttribute('data-current-invoice-id');
  const currentNumber = drawer?.getAttribute('data-current-invoice');
  if ((currentId && currentId === String(invoiceId)) || (!currentId && currentNumber && currentNumber === String(invoiceNumber))) {
    closePanel();
  }
  latestProcessingCount = Math.max(0, latestProcessingCount) + 1;
  updateProcessing();
  ensureProcessingPoll();
  try {
    const reprocessRequest = csrfFetch(url, { method: 'POST' });
    window.setTimeout(() => {
      try {
        refreshTracker({ silent: true });
      } catch (ignore) { /* ignore */ }
      ensureProcessingPoll();
    }, 150);
    const resp = await reprocessRequest;
    let data = null;
    try { data = await resp.json(); } catch (e) { data = null; }
    const ok = resp.ok && data && data.ok !== false;
    if (!ok) {
      // Re-enable buttons on failure
      reprocessingInvoices.delete(String(invoiceId));
      if (rowEl) {
        rowEl.classList.remove('reprocessing');
        rowEl.querySelectorAll('button.action-btn').forEach(btn => {
          btn.disabled = false;
          btn.style.opacity = '';
          btn.style.cursor = '';
        });
      }
      const detail = data && (data.detalle || data.error || data.detail);
      const reprocessMessage = tDocuments('reprocess_error', 'We couldn\'t reprocess the invoice');
      window.alert(detail ? `${reprocessMessage}: ${detail}` : reprocessMessage);
      await refreshPending();
      return;
    }
    // Success - remove from reprocessing set
    reprocessingInvoices.delete(String(invoiceId));
    if (data && data.tracker) {
      applyTrackerSnapshot(data.tracker);
    }
    if (data && data.resultado && data.resultado.archivo) {
      highlightSet.add(data.resultado.archivo);
    }
    await refreshPending();
    const refreshedInvoice = data && data.invoice;
    if (refreshedInvoice) {
      const highlightId = refreshedInvoice.id ?? refreshedInvoice.invoice_id;
      const highlightNumber = refreshedInvoice.invoice_number;
      await refreshDocuments({
        highlightId: highlightId != null ? String(highlightId) : null,
        highlightNumber: highlightNumber != null ? String(highlightNumber) : null,
        silent: true,
      });
    } else {
      await refreshDocuments({ silent: true });
    }
    await refreshTracker({ silent: true });
  } catch (e) {
    // Re-enable buttons on exception
    reprocessingInvoices.delete(String(invoiceId));
    if (rowEl) {
      rowEl.classList.remove('reprocessing');
      rowEl.querySelectorAll('button.action-btn').forEach(btn => {
        btn.disabled = false;
        btn.style.opacity = '';
        btn.style.cursor = '';
      });
    }
    const rawMessage = (e && typeof e.message === 'string') ? e.message.toLowerCase() : '';
    const isAbort = e && (e.name === 'AbortError' || rawMessage.includes('aborted') || (typeof DOMException !== 'undefined' && e instanceof DOMException && e.code === DOMException.ABORT_ERR));
    const isTransient = isAbort || rawMessage.includes('failed to fetch') || rawMessage.includes('networkerror') || rawMessage.includes('load failed');
    if (!isTransient) {
      window.alert(tDocuments('reprocess_unexpected_error', 'Unexpected error while reprocessing the invoice.'));
    }
    await refreshPending();
    await refreshDocuments({ silent: true });
    await refreshTracker({ silent: true });
  }
}

function wireDeleteButton(btn, invoiceId, invoiceNumber, docName) {
  if (!btn || btn._wiredDelete) return;
  btn._wiredDelete = true;
  btn.addEventListener('click', (ev) => {
    ev.stopPropagation();
    const id = invoiceId || btn.getAttribute('data-invoice-id');
    const number = invoiceNumber || btn.getAttribute('data-invoice-number');
    handleDelete(id, number, docName || btn.getAttribute('data-doc-name'));
  });
}

function wireReprocessButton(btn, invoiceId, invoiceNumber, docName, row) {
  if (!btn || btn._wiredReprocess) return;
  btn._wiredReprocess = true;
  btn.addEventListener('click', (ev) => {
    ev.stopPropagation();
    const tr = row || btn.closest('tr.doc-row');
    handleReprocess(
      invoiceId || btn.getAttribute('data-invoice-id'),
      invoiceNumber || btn.getAttribute('data-invoice-number'),
      docName || btn.getAttribute('data-doc-name'),
      tr
    );
  });
}

function wireEditButton(btn, row, context) {
  if (!btn || btn._wiredEdit) return;
  btn._wiredEdit = true;
  btn.addEventListener('click', (ev) => {
    ev.stopPropagation();
    const target = row || btn.closest('tr.doc-row');
    if (target) {
      showInvoice(target, context || 'importar');
    }
  });
}

function wirePendingActionButtons(scope, context) {
  if (!scope) return;
  scope.querySelectorAll('button.action-btn').forEach((btn) => {
    const tr = btn.closest('tr.doc-row');
    const inv = tr ? tr.getAttribute('data-invoice-number') : btn.getAttribute('data-invoice-number');
    const invId = tr ? tr.getAttribute('data-invoice-id') : btn.getAttribute('data-invoice-id');
    const doc = tr ? tr.getAttribute('data-doc-name') : btn.getAttribute('data-doc-name');
    const action = btn.getAttribute('data-action');
    if (action === 'delete') {
      wireDeleteButton(btn, invId, inv, doc);
    } else if (action === 'reprocess') {
      wireReprocessButton(btn, invId, inv, doc, tr);
    } else if (action === 'edit') {
      wireEditButton(btn, tr, context);
    }
  });
}

function renderPendingRows(rows) {
  if (!pendingTable) return;
  const tbody = pendingTable.querySelector('tbody');
  if (!tbody) return;
  tbody.innerHTML = '';
  let count = 0;
  (rows || []).forEach((row) => {
    if (!row || typeof row !== 'object') return;
    const tr = document.createElement('tr');
    tr.className = 'doc-row pending-row';
    tr.setAttribute('data-invoice-number', row.invoice_number || '');
    tr.setAttribute('data-doc-name', row.doc_name || '');
    tr.setAttribute('data-invoice-id', (row.id == null ? '' : row.id));
    const idUserVal = (row.id_user === null || row.id_user === undefined) ? '' : row.id_user;
    tr.setAttribute('data-invoice-id-user', idUserVal === '' ? '' : String(idUserVal));
    tr.setAttribute('data-created-at', row.created_at || '');
    tr.style.cursor = 'pointer';
    const idCell = document.createElement('td');
    idCell.className = 'col-id';
    const displayId = (row.id_user === null || row.id_user === undefined) ? row.id : row.id_user;
    idCell.textContent = formatInvoiceIdValue(displayId);
    const docCell = document.createElement('td');
    const docLabel = document.createElement('span');
    docLabel.className = 'doc-label';
    docLabel.textContent = row.doc_name || '-';
    docCell.appendChild(docLabel);
    const isNew = highlightSet.has(row.doc_name) || row._is_new;
    if (isNew) {
      const badge = document.createElement('span');
      badge.className = 'badge-new';
      badge.textContent = tTable('new_badge', 'New');
      docCell.appendChild(badge);
    }
    const createdCell = document.createElement('td');
    createdCell.textContent = formatProcessedDate(row.created_at_display, row.created_at);
    const contactCell = document.createElement('td');
    const contactName = (row.contact && row.contact.name) || row.contact_name || '-';
    const contactDiv = document.createElement('div');
    contactDiv.textContent = contactName || '-';
    contactCell.appendChild(contactDiv);
    const contactTax = (row.contact && row.contact.tax_id) || row.contact_tax_id;
    if (contactTax) {
      const meta = document.createElement('div');
      meta.className = 'contact-meta';
      meta.textContent = contactTax;
      contactCell.appendChild(meta);
    }
    const grossCell = document.createElement('td');
    grossCell.textContent = formatTwoDecimals(row.gross_worth);
    const actionsCell = document.createElement('td');
    actionsCell.className = 'actions-cell';
    const stack = document.createElement('div');
    stack.className = 'actions-stack';
    actionsCell.appendChild(stack);
    const baseAttrs = {
      invoice: row.invoice_number || '',
      invoiceId: (row.id == null ? '' : row.id),
      doc: row.doc_name || '',
    };
    const editBtn = document.createElement('button');
    editBtn.type = 'button';
    editBtn.className = 'action-btn action-edit';
    editBtn.setAttribute('data-action', 'edit');
    editBtn.setAttribute('data-invoice-number', baseAttrs.invoice);
    editBtn.setAttribute('data-invoice-id', baseAttrs.invoiceId);
    editBtn.setAttribute('data-doc-name', baseAttrs.doc);
    const editLabel = ACTION_LABELS.edit || 'Editar';
    editBtn.setAttribute('title', editLabel);
    editBtn.setAttribute('aria-label', editLabel);
    editBtn.innerHTML = ACTION_ICONS.edit;
    stack.appendChild(editBtn);
    const reBtn = document.createElement('button');
    reBtn.type = 'button';
    reBtn.className = 'action-btn action-reprocess';
    reBtn.setAttribute('data-action', 'reprocess');
    reBtn.setAttribute('data-invoice-number', baseAttrs.invoice);
    reBtn.setAttribute('data-invoice-id', baseAttrs.invoiceId);
    reBtn.setAttribute('data-doc-name', baseAttrs.doc);
    const reLabel = ACTION_LABELS.reprocess || 'Reprocesar';
    reBtn.setAttribute('title', reLabel);
    reBtn.setAttribute('aria-label', reLabel);
    reBtn.innerHTML = ACTION_ICONS.reprocess;
    stack.appendChild(reBtn);
    const delBtn = document.createElement('button');
    delBtn.type = 'button';
    delBtn.className = 'action-btn action-delete';
    delBtn.setAttribute('data-action', 'delete');
    delBtn.setAttribute('data-invoice-number', baseAttrs.invoice);
    delBtn.setAttribute('data-invoice-id', baseAttrs.invoiceId);
    delBtn.setAttribute('data-doc-name', baseAttrs.doc);
    const delLabel = ACTION_LABELS.delete || 'Eliminar';
    delBtn.setAttribute('title', delLabel);
    delBtn.setAttribute('aria-label', delLabel);
    delBtn.innerHTML = ACTION_ICONS.delete;
    stack.appendChild(delBtn);

    // Check if this invoice is being reprocessed
    const invoiceId = String(row.id || '');
    if (invoiceId && reprocessingInvoices.has(invoiceId)) {
      tr.classList.add('reprocessing');
      [editBtn, reBtn, delBtn].forEach(btn => {
        btn.disabled = true;
        btn.style.opacity = '0.5';
        btn.style.cursor = 'not-allowed';
      });
    }

    tr.appendChild(idCell);
    tr.appendChild(docCell);
    tr.appendChild(createdCell);
    tr.appendChild(contactCell);
    tr.appendChild(grossCell);
    tr.appendChild(actionsCell);
    tbody.appendChild(tr);
    wireRow(tr, 'importar');
    wireEditButton(editBtn, tr, 'importar');
    wireReprocessButton(reBtn, baseAttrs.invoiceId, baseAttrs.invoice, baseAttrs.doc, tr);
    wireDeleteButton(delBtn, baseAttrs.invoiceId, baseAttrs.invoice, baseAttrs.doc);
    count += 1;
  });
  if (count > 0) {
    pendingTable.style.display = '';
    pendingEmpty && (pendingEmpty.style.display = 'none');
  } else {
    pendingTable.style.display = 'none';
    pendingEmpty && (pendingEmpty.style.display = '');
  }
  reconcileWithPending(rows);
  drawerPrefetch.prefetchRows(rows);
  highlightSet.clear();
  wirePendingActionButtons(pendingTable, 'importar');
}

async function refreshImportDigest(options = {}) {
  if (!DIGEST_API) {
    return null;
  }
  if (digestRefreshPromise) {
    return digestRefreshPromise;
  }
  const silent = options && options.silent === true;
  const limit = options && typeof options.limit === 'number'
    ? Math.max(1, Math.min(500, options.limit))
    : null;
  const digestRefreshError = tImport('refresh_queue_error', 'Could not refresh the import queue.');
  digestRefreshPromise = (async () => {
    try {
      const url = new URL(DIGEST_API, window.location.origin);
      if (limit !== null) {
        url.searchParams.set('limit', String(limit));
      }
      const resp = await fetch(url.toString(), { cache: 'no-store' });
      if (!resp.ok) {
        if (!silent) {
          console.error(digestRefreshError);
        }
        return null;
      }
      const data = await resp.json().catch(() => ({}));
      if (Array.isArray(data.pending)) {
        renderPendingRows(data.pending);
      }
      if (data.stats) {
        applyStats(data.stats);
      }
      if (data.tracker) {
        applyTrackerSnapshot(data.tracker);
      }
      return data;
    } catch (err) {
      if (!silent) {
        console.error(digestRefreshError, err);
      }
      return null;
    } finally {
      digestRefreshPromise = null;
    }
  })();
  return digestRefreshPromise;
}

async function refreshPending(options = {}) {
  return await refreshImportDigest(options);
}

async function refreshDocuments(options = {}) {
  if (!docsWrapper || !docsTable) {
    return null;
  }
  const fetchUrl = docsWrapper.getAttribute('data-fetch-url');
  if (!fetchUrl) {
    return null;
  }
  if (docsRefreshPromise) {
    return docsRefreshPromise;
  }
  const silent = options && options.silent === true;
  const docsRefreshError = tDocuments('refresh_error', 'We couldn\'t refresh the documents.');
  docsRefreshPromise = (async () => {
    try {
      const pageSize = Number(docsWrapper.getAttribute('data-page-size') || '50');
      const url = new URL(fetchUrl, window.location.origin);
      url.searchParams.set('offset', '0');
      url.searchParams.set('limit', String(pageSize));
      const resp = await fetch(url.toString(), { cache: 'no-store' });
      if (!resp.ok) {
        if (!silent) {
          console.error(docsRefreshError);
        }
        return null;
      }
      const data = await resp.json().catch(() => ({}));
      const records = Array.isArray(data.records) ? data.records : [];
      renderDocumentTable(records, options);
      applyReprocessingState();
      const nextOffset = records.length;
      docsWrapper.setAttribute('data-offset', String(nextOffset));
      const total = (data && typeof data.total === 'number') ? data.total : nextOffset;
      docsWrapper.setAttribute('data-total', String(total));
      const hasMore = !!(data && data.has_more);
      docsWrapper.setAttribute('data-has-more', hasMore ? '1' : '0');
      if (loadMoreBox) {
        if (hasMore) {
          loadMoreBox.style.display = 'flex';
          loadMoreBtn.disabled = false;
          loadMoreBtn.textContent = defaultLoadLabel;
        } else {
          loadMoreBox.style.display = 'none';
        }
      }
      return records;
    } catch (err) {
      if (!silent) {
        console.error(docsRefreshError, err);
      }
      return null;
    } finally {
      docsRefreshPromise = null;
    }
  })();
  return docsRefreshPromise;
}

if (importarRoot) {
  const mailboxId = importarRoot.getAttribute('data-mailbox') || '';
  const dropzone = document.getElementById('dropzone');
  const fileInput = document.getElementById('file-input');
  const btnElegir = document.getElementById('btn-elegir');
  const btnProcesar = document.getElementById('btn-procesar');
  const selectedList = document.getElementById('selected-preview');
  const LS_KEY = 'impState:' + mailboxId;
  const PROCESSING_TIMEOUT_MS = 10 * 60 * 1000;
  const BATCH_TTL = PROCESSING_TIMEOUT_MS;
  let buffer = [];

  function persistState(next) {
    try { window.localStorage.setItem(LS_KEY, JSON.stringify(next)); } catch (e) { }
  }
  function normalizeName(name) {
    if (typeof name !== 'string') return '';
    return name.trim().toLowerCase();
  }
  function computeInflightFromBatches(batches) {
    return (batches || []).reduce((sum, batch) => {
      const uploading = Math.max(0, Number(batch.uploading) || 0);
      const waiting = Array.isArray(batch.waitingFor) ? batch.waitingFor.length : 0;
      return sum + uploading + waiting;
    }, 0);
  }
  function readState() {
    try {
      const raw = window.localStorage.getItem(LS_KEY);
      if (!raw) return { batches: [] };
      const parsed = JSON.parse(raw);
      return (parsed && typeof parsed === 'object') ? parsed : { batches: [] };
    } catch (e) {
      return { batches: [] };
    }
  }
  function cleanState(state) {
    const now = Date.now();
    const batches = Array.isArray(state && state.batches) ? state.batches : [];
    const cleaned = [];
    const timedOut = [];
    batches.forEach((entry, idx) => {
      if (!entry || typeof entry !== 'object') return;
      let id = typeof entry.id === 'string' && entry.id ? entry.id : null;
      const startedAtRaw = Number(entry.startedAt);
      const startedAt = Number.isFinite(startedAtRaw) ? startedAtRaw : now;
      const expiresAtRaw = Number(entry.expiresAt);
      let expiresAt = Number.isFinite(expiresAtRaw) ? expiresAtRaw : startedAt + BATCH_TTL;
      if (!id) { id = 'legacy-' + idx + '-' + String(startedAt); }
      let uploading;
      if (Object.prototype.hasOwnProperty.call(entry, 'uploading')) {
        uploading = formatProcessingValue(entry.uploading);
      } else if (Object.prototype.hasOwnProperty.call(entry, 'files')) {
        uploading = formatProcessingValue(entry.files);
      } else {
        uploading = 0;
      }
      const docNames = Array.isArray(entry.docNames) ? entry.docNames.map(n => (typeof n === 'string' ? n : '')).filter(Boolean) : [];
      const waitingFor = Array.isArray(entry.waitingFor) ? entry.waitingFor.map(n => (typeof n === 'string' ? n : '')).filter(Boolean) : [];
      const age = now - startedAt;
      const isTimedOut = age >= PROCESSING_TIMEOUT_MS && (uploading > 0 || waitingFor.length > 0);
      if (isTimedOut) {
        timedOut.push({ id, docNames, startedAt });
        return;
      }
      if (expiresAt <= now && uploading === 0 && waitingFor.length === 0) {
        return;
      }
      if (waitingFor.length) {
        expiresAt = Math.max(expiresAt, now + 60 * 1000);
      }
      cleaned.push({ id, startedAt, expiresAt, uploading, waitingFor, docNames });
    });
    const inflightTotal = computeInflightFromBatches(cleaned);
    return { batches: cleaned, inflight: inflightTotal, timedOut };
  }
  function snapshotState() {
    const current = cleanState(readState());
    if (current.timedOut && current.timedOut.length) {
      handleTimedOut(current.timedOut);
    }
    return current;
  }
  function saveState(state) {
    persistState({ inflight: state.inflight, batches: state.batches });
  }
  function updateProcessing() {
    if (statProcessing) {
      statProcessing.textContent = formatCount(latestProcessingCount);
    }
    statusPopover?.refreshProcessing(latestProcessingList);
  }
  function readPendingRows() {
    if (!pendingTable) return [];
    const rows = [];
    pendingTable.querySelectorAll('tbody tr').forEach((tr) => {
      const name = (tr && tr.getAttribute('data-doc-name')) || '';
      rows.push({ doc_name: name });
    });
    return rows;
  }
  function loadState() {
    const current = snapshotState();
    saveState(current);
    reflectButtons();
    renderSelected();
    reconcileWithPending(readPendingRows());
  }
  function addBatch(fileList) {
    const current = snapshotState();
    const now = Date.now();
    const filesArr = Array.from(fileList || []);
    const names = filesArr.map((f) => (f && typeof f.name === 'string') ? f.name : '').filter(Boolean);
    const uploadingCount = names.length || filesArr.length || 1;
    const batch = {
      id: 'batch-' + now.toString(36) + '-' + Math.random().toString(36).slice(2, 8),
      startedAt: now,
      expiresAt: now + BATCH_TTL,
      uploading: uploadingCount,
      waitingFor: [],
      docNames: names,
    };
    current.batches.push(batch);
    current.inflight = computeInflightFromBatches(current.batches);
    saveState(current);
    reflectButtons();
    return batch.id;
  }
  function finishBatch(batchId, payload) {
    const current = snapshotState();
    let idx = (typeof batchId === 'string') ? current.batches.findIndex(b => b.id === batchId) : -1;
    const now = Date.now();
    let batch = idx >= 0 ? current.batches[idx] : null;
    const hasError = payload && payload.error;
    if (idx < 0 && hasError) {
      const fallbackNames = Array.isArray(payload && payload.names) ? payload.names : [];
      if (fallbackNames.length) {
        batch = {
          id: batchId || ('fallback-' + now.toString(36)),
          startedAt: now,
          expiresAt: now + BATCH_TTL,
          uploading: 0,
          waitingFor: fallbackNames.filter(name => typeof name === 'string' && name.trim()).map(name => name.trim()),
          docNames: fallbackNames,
        };
        current.batches.push(batch);
        idx = current.batches.length - 1;
      }
    }
    if (!batch) {
      saveState(current);
      reflectButtons();
      return;
    }
    if (hasError) {
      const waiting = Array.isArray(batch.waitingFor) ? batch.waitingFor.filter(Boolean) : [];
      const fallback = Array.isArray(payload && payload.names) ? payload.names : [];
      const docNames = Array.isArray(batch.docNames) ? batch.docNames : [];
      const pool = fallback.length ? fallback : docNames;
      if (pool.length) {
        const seen = new Set(waiting.map(n => normalizeName(n)));
        pool.forEach((name) => {
          if (typeof name !== 'string') return;
          const trimmed = name.trim();
          if (!trimmed) return;
          const norm = normalizeName(trimmed);
          if (norm && !seen.has(norm)) {
            waiting.push(trimmed);
            seen.add(norm);
          }
        });
      }
      batch.uploading = 0;
      batch.waitingFor = waiting;
      batch.expiresAt = now + BATCH_TTL;
      if (batch.waitingFor.length === 0) {
        current.batches.splice(idx, 1);
      } else {
        current.batches[idx] = batch;
      }
    } else {
      const results = Array.isArray(payload && payload.results) ? payload.results : [];
      const waiting = Array.isArray(batch.waitingFor) ? batch.waitingFor.slice() : [];
      const docNames = Array.isArray(batch.docNames) ? batch.docNames.slice() : [];
      const completedNorms = new Set();
      const registerCompleted = (value) => {
        if (typeof value !== 'string') return;
        const base = normalizeName(value);
        if (!base) return;
        completedNorms.add(base);
        const dot = base.lastIndexOf('.');
        if (dot > 0) {
          const withoutExt = base.slice(0, dot);
          if (withoutExt) { completedNorms.add(withoutExt); }
        }
      };
      const matchesCompleted = (value) => {
        if (typeof value !== 'string') return false;
        const norm = normalizeName(value);
        if (!norm) return false;
        if (completedNorms.has(norm)) return true;
        const dot = norm.lastIndexOf('.');
        if (dot > 0) {
          const withoutExt = norm.slice(0, dot);
          if (withoutExt && completedNorms.has(withoutExt)) {
            return true;
          }
        }
        return false;
      };
      results.forEach((res, position) => {
        const estado = String((res && res.estado) || '').toLowerCase();
        if (estado === 'ok' || estado === 'success') {
          let candidate = '';
          if (res && typeof res.archivo === 'string' && res.archivo.trim()) {
            candidate = res.archivo.trim();
          } else if (res && typeof res.doc_name === 'string' && res.doc_name.trim()) {
            candidate = res.doc_name.trim();
          } else if (res && typeof res.nombre === 'string' && res.nombre.trim()) {
            candidate = res.nombre.trim();
          } else if (docNames[position]) {
            candidate = docNames[position];
          } else if (docNames.length) {
            candidate = docNames[position % docNames.length];
          }
          if (candidate) {
            registerCompleted(candidate);
          }
        }
      });
      const processed = results.length;
      const remainingUploading = Math.max(0, Math.max(0, Number(batch.uploading) || 0) - processed);
      batch.uploading = remainingUploading;
      if (completedNorms.size > 0) {
        const filteredWaiting = waiting.filter((name) => !matchesCompleted(name));
        batch.waitingFor = filteredWaiting;
        const filteredDocNames = docNames.filter((name) => !matchesCompleted(name));
        batch.docNames = filteredDocNames;
      } else {
        batch.waitingFor = waiting;
        batch.docNames = docNames;
      }
      batch.expiresAt = now + BATCH_TTL;
      if (batch.uploading <= 0 && batch.waitingFor.length === 0) {
        current.batches.splice(idx, 1);
      } else {
        current.batches[idx] = batch;
      }
    }
    current.inflight = computeInflightFromBatches(current.batches);
    const shouldExitQueue = current.batches.length === 0 && buffer.length === 0;
    saveState(current);
    reflectButtons();
  }
  function reconcileWithPending(rows) {
    const list = Array.isArray(rows) ? rows : [];
    if (!list.length) {
      const currentState = snapshotState();
      saveState(currentState);
      reflectButtons();
      return;
    }
    const nameCounts = new Map();
    list.forEach((row) => {
      if (row && typeof row === 'object') {
        const val = row.doc_name || row.archivo || row.nombre;
        const norm = normalizeName(val);
        if (norm) {
          const prev = nameCounts.get(norm) || 0;
          nameCounts.set(norm, prev + 1);
        }
      }
    });
    const current = snapshotState();
    let changed = false;
    current.batches = current.batches.map((batch) => {
      const waiting = Array.isArray(batch.waitingFor) ? batch.waitingFor.filter(Boolean) : [];
      if (!waiting.length) return batch;
      const remaining = [];
      waiting.forEach((name) => {
        const norm = normalizeName(name);
        const available = norm ? (nameCounts.get(norm) || 0) : 0;
        if (norm && available > 0) {
          nameCounts.set(norm, available - 1);
          changed = true;
        } else if (norm) {
          remaining.push(name);
        }
      });
      if (remaining.length !== waiting.length) {
        batch.waitingFor = remaining;
      }
      return batch;
    }).filter((batch) => {
      const uploadingCount = Math.max(0, Number(batch.uploading) || 0);
      const waitingCount = Array.isArray(batch.waitingFor) ? batch.waitingFor.length : 0;
      if (uploadingCount === 0 && waitingCount === 0) {
        changed = true;
        return false;
      }
      return true;
    });
    current.inflight = computeInflightFromBatches(current.batches);
    saveState(current);
    reflectButtons();
  }
  function reflectButtons() {
    if (btnProcesar) {
      const count = buffer.length;
      btnProcesar.textContent = formatProcessLabel(count);
      btnProcesar.disabled = false;
    }
    if (btnElegir) {
      btnElegir.disabled = false;
    }
    updateProcessing();
  }
  function removeFromBuffer(index) {
    if (typeof index !== 'number') return;
    if (index < 0 || index >= buffer.length) return;
    buffer.splice(index, 1);
    renderSelected();
    reflectButtons();
  }
  function renderSelected() {
    if (!selectedList) return;
    selectedList.innerHTML = '';
    if (!buffer.length) {
      selectedList.classList.remove('has-files');
      if (dropzone) { dropzone.classList.remove('has-files'); }
      return;
    }
    selectedList.classList.add('has-files');
    if (dropzone) { dropzone.classList.add('has-files'); }
    buffer.forEach((file, index) => {
      const li = document.createElement('li');
      const info = document.createElement('div');
      info.className = 'dz-file-info';
      const displayName = file && file.name
        ? file.name
        : formatText(tImport('file_placeholder', 'File {number}'), { number: index + 1 });
      const title = document.createElement('div');
      title.className = 'dz-file-title';
      title.textContent = displayName;
      info.appendChild(title);
      const metaParts = [];
      if (file && Number.isFinite(file.size)) {
        metaParts.push(formatSize(file.size));
      }
      if (file && file.type) {
        metaParts.push(file.type);
      }
      if (metaParts.length) {
        const meta = document.createElement('span');
        meta.className = 'dz-meta';
        meta.textContent = metaParts.join(' · ');
        info.appendChild(meta);
      }
      li.appendChild(info);
      const removeBtn = document.createElement('button');
      removeBtn.type = 'button';
      removeBtn.className = 'dz-remove';
      removeBtn.textContent = tCommon('remove', 'Remove');
      removeBtn.setAttribute('aria-label', formatText(tImport('remove_file_aria', 'Remove {name}'), { name: displayName }));
      removeBtn.addEventListener('click', (event) => {
        event.preventDefault();
        event.stopPropagation();
        removeFromBuffer(index);
      });
      li.appendChild(removeBtn);
      selectedList.appendChild(li);
    });
  }
  function formatSize(bytes) {
    const num = Number(bytes);
    if (!Number.isFinite(num) || num < 0) {
      return '';
    }
    const units = ['B', 'KB', 'MB', 'GB'];
    let size = num;
    let idx = 0;
    while (size >= 1024 && idx < units.length - 1) {
      size /= 1024;
      idx += 1;
    }
    const precision = idx === 0 ? 0 : (size >= 10 ? 0 : 1);
    return `${size.toFixed(precision)} ${units[idx]}`;
  }
  function acceptFiles(files) {
    const arr = Array.from(files || []);
    if (!arr.length) {
      return;
    }
    buffer = buffer.concat(arr);
    renderSelected();
    reflectButtons();
  }
  function resetBuffer(options = {}) {
    buffer = [];
    renderSelected();
    if (!options.skipReflect) {
      reflectButtons();
    }
  }
  async function dispatchBuffer() {
    if (!buffer.length) return false;
    const files = buffer.slice();
    resetBuffer({ skipReflect: true });
    reflectButtons();
    await uploadBatch(files);
    return true;
  }
  function dzOn(e) { e.preventDefault(); e.stopPropagation(); dropzone.classList.add('drag'); }
  function dzOff(e) { e.preventDefault(); e.stopPropagation(); dropzone.classList.remove('drag'); }
  if (dropzone) {
    ['dragenter', 'dragover'].forEach(ev => dropzone.addEventListener(ev, dzOn));
    ['dragleave', 'dragend', 'drop'].forEach(ev => dropzone.addEventListener(ev, dzOff));
    dropzone.addEventListener('drop', (e) => { if (e.dataTransfer && e.dataTransfer.files) { acceptFiles(e.dataTransfer.files); } });
  }
  btnElegir?.addEventListener('click', () => fileInput?.click());
  fileInput?.addEventListener('change', (e) => { acceptFiles(e.target.files); e.target.value = ''; });

  async function uploadBatch(files) {
    if (!files || !files.length) return;
    const fileArray = Array.from(files || []);
    const fallbackNames = fileArray.map(f => (f && typeof f.name === 'string') ? f.name : '').filter(Boolean);
    const form = new FormData();
    fileArray.forEach(f => form.append('files', f));
    const batchId = addBatch(fileArray);
    let summary = null;
    let hadError = false;
    let errorDetail = '';
    try {
      latestProcessingCount = Math.max(0, latestProcessingCount) + fileArray.length;
      updateProcessing();
      ensureProcessingPoll();
      const uploadRequest = csrfFetch(window.location.pathname, { method: 'POST', body: form, headers: { 'Accept': 'application/json' } });
      window.setTimeout(() => {
        try {
          refreshTracker({ silent: true });
        } catch (ignore) { /* ignore */ }
        ensureProcessingPoll();
      }, 5000);
      const resp = await uploadRequest;
      const rawBody = await resp.text();
      let data = null;
      if (rawBody && rawBody.trim()) {
        try {
          data = JSON.parse(rawBody);
        } catch (parseErr) {
          if (!resp.ok) {
            throw new Error(rawBody.trim() || 'upload_failed');
          }
          console.warn(tImport('non_json_batch_response', 'Non-JSON response after processing batch.'), parseErr);
        }
      }
      if (!resp.ok) {
        const errMsg = (data && (data.error || data.message)) || (rawBody && rawBody.trim()) || 'upload_failed';
        throw new Error(errMsg);
      }
      if (data) {
        const combinedResults = Array.isArray(data.resultados) ? data.resultados.slice() : [];
        if (Array.isArray(data.rechazados)) {
          data.rechazados.forEach((rej) => {
            let archivo = '';
            if (rej && typeof rej.archivo === 'string' && rej.archivo.trim()) {
              archivo = rej.archivo.trim();
            } else if (rej && typeof rej.nombre === 'string' && rej.nombre.trim()) {
              archivo = rej.nombre.trim();
            }
            const detalle = (rej && (rej.motivo || rej.detalle)) || tImport('document_not_processed', 'Document not processed');
            combinedResults.push({ archivo, estado: 'error', detalle });
          });
        }
        summary = combinedResults;
        const anyError = combinedResults.some(r => (String((r && r.estado) || '')).toLowerCase() !== 'ok');
        if (feedbackEl) {
          if (anyError) {
            const failedNames = combinedResults
              .filter(r => (String((r && r.estado) || '')).toLowerCase() !== 'ok')
              .map(r => (r && typeof r.archivo === 'string') ? r.archivo.trim() : '')
              .filter(Boolean);
            if (failedNames.length) {
              const template = tImport('process_issue', 'Problem processing: {files}');
              feedbackEl.textContent = formatText(template, { files: failedNames.join(', ') });
            } else {
              feedbackEl.textContent = tImport('process_partial_error', 'Some files could not be processed correctly.');
            }
          } else {
            feedbackEl.textContent = '';
          }
        }
        combinedResults.forEach(r => {
          if ((String((r && r.estado) || '')).toLowerCase() === 'ok' && r && typeof r.archivo === 'string') {
            highlightSet.add(r.archivo);
          }
        });
      }
      if (data && data.tracker) {
        applyTrackerSnapshot(data.tracker);
      }
      if (data && data.stats) {
        applyStats(data.stats);
      }
      if (data && Array.isArray(data.pending)) {
        renderPendingRows(data.pending);
      } else {
        refreshPending();
      }
    } catch (err) {
      hadError = true;
      errorDetail = err && err.message ? String(err.message) : '';
      if (feedbackEl) {
        const baseBatchError = tImport('batch_process_error', 'We couldn\'t process the batch.');
        const msg = errorDetail && errorDetail !== 'upload_failed'
          ? `${baseBatchError}: ${errorDetail}`
          : baseBatchError;
        feedbackEl.textContent = msg;
      }
    } finally {
      if (hadError) {
        finishBatch(batchId, { error: true, names: fallbackNames });
      } else {
        finishBatch(batchId, { results: Array.isArray(summary) ? summary : [] });
      }
    }
  }

  btnProcesar?.addEventListener('click', async () => {
    if (buffer.length) {
      await dispatchBuffer();
      return;
    }
    fileInput?.click();
  });

  loadState();
  stateIntervalId = setInterval(loadState, 60 * 1000);
  setTimeout(loadState, 10000);
  wireRows(pendingTable, 'importar');
  drawerPrefetch.primeFromTable(pendingTable);
  wirePendingActionButtons(pendingTable, 'importar');
  window.addEventListener('beforeunload', () => {
    if (stateIntervalId) {
      clearInterval(stateIntervalId);
      stateIntervalId = null;
    }
    if (processingPollId) {
      clearInterval(processingPollId);
      processingPollId = null;
    }
  });
  window.resetProcessingCounter = () => {
    try { window.localStorage.removeItem(LS_KEY); } catch (e) { }
    if (stateIntervalId) {
      clearInterval(stateIntervalId);
      stateIntervalId = null;
    }
    if (processingPollId) {
      clearInterval(processingPollId);
      processingPollId = null;
    }
    buffer = [];
    const cleared = { batches: [], inflight: 0, timedOut: [] };
    saveState(cleared);
    renderSelected();
    reflectButtons();
    if (feedbackEl) {
      feedbackEl.textContent = tImport('processing_counter_reset', 'Processing counter reset manually.');
    }
  };
}


// ============================================================================
// EXPORT TAB - FILTER PANEL
// Handles filter type selection and form submission
// ============================================================================
(function initExportFilterPanel() {
  const exportPanel = document.getElementById('export-panel');
  if (!exportPanel) return;

  const filterTabs = exportPanel.querySelectorAll('.export-filter-tab');
  const filterOptions = exportPanel.querySelectorAll('.export-filter-option');
  const filterTypeInput = document.getElementById('export-filter-type');
  const exportForm = document.getElementById('export-form');

  // Number input increment/decrement buttons
  const numberInput = document.getElementById('export-limit');
  const decrementBtn = exportPanel.querySelector('[data-action="decrement"]');
  const incrementBtn = exportPanel.querySelector('[data-action="increment"]');

  if (decrementBtn && incrementBtn && numberInput) {
    decrementBtn.addEventListener('click', () => {
      const current = parseInt(numberInput.value, 10) || 50;
      const min = parseInt(numberInput.min, 10) || 1;
      numberInput.value = Math.max(min, current - 10);
    });

    incrementBtn.addEventListener('click', () => {
      const current = parseInt(numberInput.value, 10) || 50;
      const max = parseInt(numberInput.max, 10) || 1000;
      numberInput.value = Math.min(max, current + 10);
    });
  }

  // Filter tab switching
  filterTabs.forEach(tab => {
    tab.addEventListener('click', () => {
      const filterType = tab.getAttribute('data-filter');

      // Update tab states
      filterTabs.forEach(t => {
        t.classList.remove('active');
        t.setAttribute('aria-selected', 'false');
      });
      tab.classList.add('active');
      tab.setAttribute('aria-selected', 'true');

      // Update visible filter option
      filterOptions.forEach(opt => {
        opt.classList.remove('active');
        if (opt.getAttribute('data-filter') === filterType) {
          opt.classList.add('active');
        }
      });

      // Update hidden input
      if (filterTypeInput) {
        filterTypeInput.value = filterType;
      }
    });
  });

  // Form validation before submit
  if (exportForm) {
    exportForm.addEventListener('submit', (e) => {
      const filterType = filterTypeInput ? filterTypeInput.value : 'limit';

      if (filterType === 'created') {
        const fromDate = document.getElementById('export-created-from');
        const toDate = document.getElementById('export-created-to');
        if (!fromDate.value && !toDate.value) {
          e.preventDefault();
          alert(typeof tExport === 'function'
            ? tExport('date_required', 'Please select at least one date.')
            : 'Please select at least one date.');
          fromDate.focus();
          return false;
        }
      } else if (filterType === 'issue') {
        const fromDate = document.getElementById('export-issue-from');
        const toDate = document.getElementById('export-issue-to');
        if (!fromDate.value && !toDate.value) {
          e.preventDefault();
          alert(typeof tExport === 'function'
            ? tExport('date_required', 'Please select at least one date.')
            : 'Please select at least one date.');
          fromDate.focus();
          return false;
        }
      }
    });
  }
})();

// ============================================================================
// EXPORT TAB - LAZY LOADED
// The export customization module is loaded on-demand to reduce initial parse time
// ============================================================================
(function () {
  const exportCustomizeButton = document.getElementById('btn-export-customize');
  if (!exportCustomizeButton) return;

  let loading = false;
  let loaded = false;

  function loadExportModule() {
    if (loaded || loading) return Promise.resolve();
    loading = true;

    return new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = '{{ url_for("static", filename="js/mailbox/export-tab.js") }}';
      script.async = true;
      script.onload = () => {
        loading = false;
        loaded = true;
        if (typeof window.initExportTab === 'function') {
          const context = {
            MAILBOX_ID: MAILBOX_ID,
            EXPORT_PREFS_URL: EXPORT_PREFS_URL,
            EXPORT_PREVIEW_URL: EXPORT_PREVIEW_URL,
            REQUIRED_FIELDS: typeof REQUIRED_FIELDS !== 'undefined' ? REQUIRED_FIELDS : {},
            FIELD_LABELS: typeof FIELD_LABELS !== 'undefined' ? FIELD_LABELS : {},
            tExport: typeof tExport !== 'undefined' ? tExport : (k, f) => f,
            tCommon: typeof tCommon !== 'undefined' ? tCommon : (k, f) => f,
            tTable: typeof tTable !== 'undefined' ? tTable : (k, f) => f,
            boolLabel: typeof boolLabel !== 'undefined' ? boolLabel : (v) => v ? 'Yes' : 'No'
          };
          window.initExportTab(context);
        }
        resolve();
      };
      script.onerror = () => {
        loading = false;
        reject(new Error('Failed to load export module'));
      };
      document.head.appendChild(script);
    });
  }

  exportCustomizeButton.addEventListener('click', function handleClick(e) {
    if (!loaded) {
      e.preventDefault();
      e.stopImmediatePropagation();
      loadExportModule().then(() => {
        exportCustomizeButton.removeEventListener('click', handleClick);
        exportCustomizeButton.click();
      }).catch((err) => {
        console.error('[Export Loader]', err);
        alert('Failed to load export module. Please refresh and try again.');
      });
    }
  }, true);
})();

if (contactsTable) {
  contactsTable.querySelectorAll('tr.contact-row').forEach((row) => wireContactRow(row));
  reflectContactsEmpty();
} else if (contactsEmptyMessage) {
  contactsEmptyMessage.style.display = '';
}

const docsTable = document.getElementById('docs-table');
/* DocumentsManager handles events now */
const docsManager = new DocumentsManager(MAILBOX_ID, '#docs-table', '#docs-empty', {
  onShowInvoice: (row) => showInvoice(row, 'documents'),
  labels: (typeof ACTION_LABELS !== 'undefined') ? ACTION_LABELS : {}
});
if (docsTable && typeof drawerPrefetch !== 'undefined' && drawerPrefetch.primeFromTable) {
  drawerPrefetch.primeFromTable(docsTable);
}

/* Legacy functions removed (moved to mailbox.js/ReportsManager) */

const docsWrapper = document.getElementById('docs-table-wrapper');
const docsScroll = docsWrapper ? docsWrapper.querySelector('.docs-table-scroll') : null;
const loadMoreBtn = document.getElementById('docs-load-more');
const loadMoreBox = docsWrapper ? docsWrapper.querySelector('.docs-load-more') : null;
const defaultLoadLabel = loadMoreBtn ? (loadMoreBtn.textContent.trim() || tDocuments('load_more', 'Load more')) : tDocuments('load_more', 'Load more');
const loadMoreErrorLabel = tDocuments('load_more_error', 'We couldn\'t load more invoices');
if (docsWrapper && docsTable && loadMoreBtn) {
  let isLoadingMore = false;
  const fetchUrl = docsWrapper.getAttribute('data-fetch-url');
  const pageSize = Number(docsWrapper.getAttribute('data-page-size') || '50');
  let offset = Number(docsWrapper.getAttribute('data-offset') || docsTable.querySelectorAll('tbody tr').length || 0);
  let total = Number(docsWrapper.getAttribute('data-total') || 0);

  const shouldShow = Number(docsWrapper.getAttribute('data-has-more') || '0') === 1;
  if (!shouldShow && loadMoreBox) { loadMoreBox.style.display = 'none'; }

  async function handleLoadMore() {
    if (isLoadingMore) return;
    if (!fetchUrl) return;
    isLoadingMore = true;
    loadMoreBtn.disabled = true;
    loadMoreBtn.textContent = tCommon('loading', 'Loading...');
    try {
      const url = new URL(fetchUrl, window.location.origin);
      url.searchParams.set('offset', String(offset));
      url.searchParams.set('limit', String(pageSize));
      const resp = await fetch(url.toString(), { cache: 'no-store' });
      if (!resp.ok) {
        throw new Error(loadMoreErrorLabel);
      }
      const data = await resp.json();
      if (data && data.ok === false) {
        throw new Error(data.error || loadMoreErrorLabel);
      }
      const rows = (data && data.records) || [];
      // appendDocumentRows(rows);
      docsManager.appendRows(rows);
      offset = (data && typeof data.next_offset === 'number') ? data.next_offset : (offset + rows.length);
      docsWrapper.setAttribute('data-offset', String(offset));
      if (data && typeof data.total === 'number') {
        total = data.total;
        docsWrapper.setAttribute('data-total', String(total));
      }
      const hasMore = data && data.has_more;
      if (loadMoreBox) {
        if (hasMore) {
          loadMoreBox.style.display = 'flex';
          loadMoreBtn.disabled = false;
          loadMoreBtn.textContent = defaultLoadLabel;
        } else {
          loadMoreBox.style.display = 'none';
        }
      }
      docsWrapper.setAttribute('data-has-more', hasMore ? '1' : '0');
    } catch (err) {
      console.error(loadMoreErrorLabel, err);
      alert(err && err.message ? err.message : loadMoreErrorLabel);
      loadMoreBtn.disabled = false;
      loadMoreBtn.textContent = tExport('retry', 'Retry');
    } finally {
      isLoadingMore = false;
    }
  }

  loadMoreBtn.addEventListener('click', handleLoadMore);
}

function wireRow(row, context) {
  if (!row || row._wired) return;
  row._wired = true;
  drawerPrefetch.observeRow(row);
  row.addEventListener('click', () => {
    showInvoice(row, context);
  });
}

function applyReprocessingState() {
  // Apply reprocessing state to all existing rows
  document.querySelectorAll('tr.doc-row').forEach((row) => {
    const invoiceId = row.getAttribute('data-invoice-id');
    if (invoiceId && reprocessingInvoices.has(String(invoiceId))) {
      row.classList.add('reprocessing');
      row.querySelectorAll('button.action-btn').forEach(btn => {
        btn.disabled = true;
        btn.style.opacity = '0.5';
        btn.style.cursor = 'not-allowed';
      });
    }
  });
}

function wireRows(table, context) {
  if (!table) return;
  table.querySelectorAll('tr.doc-row').forEach((row) => {
    wireRow(row, context);
  });
  applyReprocessingState();
}

const verifiedUrl = `{{ url_for('mailbox.mailbox_documents_verified', mailbox_id=mailbox_id) }}`;
if (docsTable) {
  const applyVerified = (rows) => {
    (rows || []).forEach((row) => {
      const invNo = row && row.invoice_number;
      const verified = asBoolFlag(row && row.verified);
      if (!invNo) return;
      const tr = document.querySelector('.doc-row[data-invoice-number="' + String(invNo) + '"]');
      if (tr) {
        const tds = tr.querySelectorAll('td');
        if (tds && tds.length > 9) {
          const next = boolLabel(verified);
          if (tds[9].textContent !== next) { tds[9].textContent = next; }
        }
      }
      const currentInv = drawer.getAttribute('data-current-invoice');
      if (currentInv && currentInv === String(invNo)) {
        drawerBody?.querySelectorAll('.kv-row').forEach((r) => {
          const k = r.querySelector('.kv-key');
          if (k && (k.textContent || '').trim() === 'verified') {
            const vEl = r.querySelector('.kv-val');
            if (vEl) { vEl.textContent = boolLabel(verified); }
          }
        });
        if (primaryBtn) {
          if (state.context !== 'documents' && verified) {
            primaryBtn.textContent = tDrawer('record_created', 'Record created');
            primaryBtn.disabled = true;
          } else if (state.context === 'documents') {
            configurePrimaryButton();
          }
        }
      }
    });
  };
  // Realtime subscription to replace polling
  if (docsTable && window.supabase) {
    const channel = window.supabase.channel('public:invoices:' + MAILBOX_ID)
      .on(
        'postgres_changes',
        {
          event: 'UPDATE',
          schema: 'public',
          table: 'invoices',
          filter: 'mailbox_id=eq.' + MAILBOX_ID
        },
        (payload) => {
          if (payload.new) {
            const newRecord = payload.new;
            // Map payload to match the structure expected by applyVerified (camelCase vs snake_case if needed)
            // applyVerified expects: { invoice_number, verified }
            // payload.new usually has raw DB columns.
            // We'll pass an array with one object.
            applyVerified([newRecord]);

            // Also trigger a refresh if the row is somehow not in the table or needs full update?
            // For now, just updating 'verified' status as per original polling behavior.
          }
        }
      )
      .subscribe();

    // Clean up subscription on unload
    window.addEventListener('beforeunload', () => {
      if (channel) window.supabase.removeChannel(channel);
    });
  } else if (docsTable) {
    console.warn('Supabase client not found, Realtime updates disabled.');
  }

  // Realtime subscription for contacts
  if (contactsTable && window.supabase && typeof refreshContacts === 'function') {
    const contactsChannel = window.supabase.channel('public:contacts:' + MAILBOX_ID)
      .on(
        'postgres_changes',
        {
          event: '*',
          schema: 'public',
          table: 'contacts',
          filter: 'mailbox_id=eq.' + MAILBOX_ID
        },
        (payload) => {
          refreshContacts({ silent: true });
        }
      )
      .subscribe();

    window.addEventListener('beforeunload', () => {
      if (contactsChannel) window.supabase.removeChannel(contactsChannel);
    });
  }

  // Apply reprocessing state on initial page load
  applyReprocessingState();
}
    }) ();

