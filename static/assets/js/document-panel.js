/* The ✏️ rows (left) and printout (right) of a document: templates/partials/document_panel.html.
 * Used by the preview popup of Create Document and by the detail pages, so a document is edited
 * the same way everywhere.  The rows come from apps/documents/panel.py.
 *
 *   const panel = new DocumentPanel(element, { commit: (key, value) => Promise<{ ok, error }> });
 *   panel.setRows(rows);
 *   panel.setPrint({ html }) or panel.setPrint({ url }) or panel.setPrint({ error });
 *   panel.reloadPrint();
 *   DocumentPanel.toast('Saved');
 *
 * A ✏️ opens an editor for its row.  ✓ (or Enter) asks the row's confirmation if it has one,
 * then calls commit(key, value); an error stays under the row, and on success the caller
 * usually gives new rows.  An unchanged value just closes the editor.  One row at a time.
 * All text is set as text, never as HTML.
 */
(function () {
    const SAVE_LABEL = '<i class="fa-solid fa-check me-1"></i>Save';
    const SAVING_LABEL = '<span class="spinner-border spinner-border-sm me-1"></span>Saving…';
    const TOAST_KEY = 'documentPanelToast';

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined && text !== null) node.textContent = text;
        return node;
    }

    function iconButton(className, icon, title) {
        const button = el('button', className);
        button.type = 'button';
        button.title = title;
        button.setAttribute('aria-label', title);
        button.innerHTML = `<i class="fa-solid ${icon}"></i>`;
        return button;
    }

    function textInput(value, options = {}) {
        const input = el(options.multiline ? 'textarea' : 'input', 'form-control form-control-sm');
        if (options.multiline) input.rows = 4;
        else input.type = options.type || 'text';
        if (options.maxlength) input.maxLength = options.maxlength;
        if (options.min !== undefined) input.min = options.min;
        if (options.placeholder) input.placeholder = options.placeholder;
        input.value = value === null || value === undefined ? '' : String(value);
        return input;
    }

    // ---------- one editor per kind of row ----------
    function buildField(spec) {
        if (spec.type === 'select') {
            const select = el('select', 'form-select form-select-sm');
            (spec.options || []).forEach(option => {
                const node = el('option', '', option.label);
                node.value = String(option.value);
                select.append(node);
            });
            select.value = String(spec.value ?? '');
            if (spec.search) select.dataset.searchSelect = '';
            return { node: select, read: () => select.value, focus: () => select.focus() };
        }
        if (spec.type === 'items') return buildItems(spec.value || []);
        if (spec.type === 'tasks') return buildTasks(spec.value || []);
        const input = textInput(spec.value, {
            multiline: spec.type === 'textarea',
            type: spec.type === 'number' ? 'number' : 'text',
            maxlength: spec.maxlength,
            min: spec.min,
        });
        return { node: input, read: () => input.value.trim(), focus: () => input.focus() };
    }

    function buildList(values, makeRow, addLabel) {
        const box = el('div', 'doc-panel-list');
        const rows = el('div');
        const add = el('button', 'btn btn-sm btn-mac-secondary btn-apple-pill mt-1');
        add.type = 'button';
        add.innerHTML = `<i class="fa-solid fa-plus me-1"></i>${addLabel}`;
        const append = value => {
            const row = makeRow(value);
            const remove = iconButton('btn btn-sm btn-link text-danger p-0 px-1', 'fa-xmark', 'Delete row');
            remove.addEventListener('click', () => row.remove());
            row.append(remove);
            rows.append(row);
            return row;
        };
        (values.length ? values : [null]).forEach(append);
        add.addEventListener('click', () => {
            const row = append(null);
            const first = row.querySelector('input');
            if (first) first.focus();
        });
        box.append(rows, add);
        return { box, rows };
    }

    function toNumber(text) {
        return /^\d+$/.test(text) ? Number(text) : text;
    }

    function buildItems(items) {
        const { box, rows } = buildList(items, item => {
            const row = el('div', 'doc-panel-list-row');
            const description = textInput(item ? item.description : '', { placeholder: 'Work description' });
            const qty = textInput(item ? item.qty : 1, { type: 'number', min: 1 });
            const uom = textInput(item ? item.uom : 'Unit', { placeholder: 'Unit' });
            description.dataset.part = 'description';
            qty.dataset.part = 'qty';
            qty.classList.add('doc-panel-qty');
            uom.dataset.part = 'uom';
            uom.classList.add('doc-panel-uom');
            row.append(description, qty, uom);
            return row;
        }, 'Add Row');
        return {
            node: box,
            read: () => Array.from(rows.children).map(row => ({
                description: row.querySelector('[data-part="description"]').value.trim(),
                qty: toNumber(row.querySelector('[data-part="qty"]').value.trim()),
                uom: row.querySelector('[data-part="uom"]').value.trim(),
            })).filter(item => item.description),
            focus: () => { const first = box.querySelector('input'); if (first) first.focus(); },
        };
    }

    function buildTasks(tasks) {
        const { box, rows } = buildList(tasks, task => {
            const row = el('div', 'doc-panel-list-row');
            row.append(textInput(task || '', { placeholder: 'Technician task' }));
            return row;
        }, 'Add Row');
        return {
            node: box,
            read: () => Array.from(rows.querySelectorAll('input')).map(input => input.value.trim()).filter(Boolean),
            focus: () => { const first = box.querySelector('input'); if (first) first.focus(); },
        };
    }

    function sameValue(a, b) {
        return JSON.stringify(a ?? '') === JSON.stringify(b ?? '')
            || (!Array.isArray(a) && String(a ?? '') === String(b ?? ''));
    }

    // The confirmation for a change: the chosen option's own, else the row's.
    function confirmationFor(spec, value) {
        if (spec.type === 'select') {
            const option = (spec.options || []).find(item => String(item.value) === String(value));
            if (option && option.confirm) return option.confirm;
        }
        return spec.confirm || null;
    }

    class DocumentPanel {
        constructor(root, options = {}) {
            this.root = root;
            this.commit = options.commit;
            this.rowsBox = root.querySelector('[data-panel-rows]');
            this.frame = root.querySelector('[data-panel-frame]');
            this.printError = root.querySelector('[data-panel-print-error]');
            this.editing = false;
            this.frame.addEventListener('load', () => this.onFrameLoad());
            window.addEventListener('resize', () => this.fit());
        }

        setRows(rows) {
            this.editing = false;
            this.root.classList.remove('is-editing');
            this.rowsBox.replaceChildren(...rows.map(row => this.renderRow(row)));
        }

        renderRow(row) {
            const wrap = el('div', 'doc-panel-row');
            wrap.dataset.key = row.key;
            const head = el('div', 'doc-panel-row-head');
            head.append(el('div', 'doc-panel-label', row.label));
            if (row.edit) {
                const pencil = iconButton('doc-panel-pencil', 'fa-pencil', `Edit ${row.label}`);
                pencil.addEventListener('click', () => this.openEditor(row, wrap));
                head.append(pencil);
            }
            const value = el('div', 'doc-panel-value');
            if (Array.isArray(row.value)) {
                const list = el('ol');
                row.value.forEach(text => list.append(el('li', '', text)));
                value.append(list);
            } else {
                value.textContent = row.value;
            }
            wrap.append(head, value);
            return wrap;
        }

        openEditor(row, wrap) {
            if (this.editing) return;
            this.editing = true;
            this.root.classList.add('is-editing');
            wrap.classList.add('is-editing');
            const valueBox = wrap.querySelector('.doc-panel-value');
            valueBox.hidden = true;

            const spec = row.edit;
            const field = buildField(spec);
            const editor = el('div', 'doc-panel-editor');
            const error = el('div', 'doc-panel-error');
            error.hidden = true;
            const actions = el('div', 'doc-panel-actions');
            const cancel = el('button', 'btn btn-sm btn-mac-secondary btn-apple-pill', 'Cancel');
            cancel.type = 'button';
            const save = el('button', 'btn btn-sm btn-mac-primary btn-apple-pill fw-bold');
            save.type = 'button';
            save.innerHTML = SAVE_LABEL;
            actions.append(cancel, save);
            editor.append(field.node, error, actions);
            wrap.append(editor);
            if (window.enhanceSearchSelects) window.enhanceSearchSelects(editor);
            // A searchable list is typed into its own box (which opens the choices).
            const searchBox = editor.querySelector('.search-select input');
            if (searchBox) searchBox.focus();
            else field.focus();

            const close = () => {
                editor.remove();
                valueBox.hidden = false;
                wrap.classList.remove('is-editing');
                this.root.classList.remove('is-editing');
                this.editing = false;
            };
            const showError = message => {
                error.textContent = message;
                error.hidden = false;
            };
            const submit = async () => {
                const value = field.read();
                if (sameValue(value, spec.value)) {
                    close();
                    return;
                }
                if (spec.required && !Array.isArray(value) && !String(value).trim()) {
                    showError(`${row.label} is required.`);
                    return;
                }
                const confirmation = confirmationFor(spec, value);
                if (confirmation && window.confirmDialog) {
                    const yes = await window.confirmDialog({ ...confirmation, returnToPrevious: true });
                    if (!yes) return;
                }
                save.disabled = cancel.disabled = true;
                save.innerHTML = SAVING_LABEL;
                let result;
                try {
                    result = await this.commit(row.key, value);
                } catch (err) {
                    result = { ok: false, error: 'The change could not be saved. Reload the page and try again.' };
                }
                if (!result || !result.ok) {
                    showError((result && result.error) || 'The change could not be saved.');
                    save.disabled = cancel.disabled = false;
                    save.innerHTML = SAVE_LABEL;
                    return;
                }
                if (wrap.isConnected) close();
            };
            cancel.addEventListener('click', close);
            save.addEventListener('click', submit);
            editor.addEventListener('keydown', event => {
                const inSearch = event.target.closest && event.target.closest('.search-select');
                if (event.key === 'Escape') {
                    event.stopPropagation();  // never closes the popup around the panel
                    if (!inSearch) {
                        event.preventDefault();
                        close();
                    }
                } else if (event.key === 'Enter' && !inSearch && event.target.tagName !== 'BUTTON'
                           && (event.target.tagName !== 'TEXTAREA' || event.ctrlKey)) {
                    event.preventDefault();
                    submit();
                }
            });
        }

        // ---------- printout ----------
        setPrint({ html = null, url = null, error = '' } = {}) {
            this.printError.textContent = error || '';
            this.printError.classList.toggle('d-none', !error);
            this.frame.classList.toggle('d-none', !!error);
            if (error) return;
            if (url) {
                this.frame.removeAttribute('srcdoc');
                this.frame.src = url;
            } else {
                this.frame.srcdoc = html || '';
            }
        }

        reloadPrint() {
            const current = this.frame.getAttribute('src');
            if (!current) return;
            const url = new URL(current, window.location.href);
            url.searchParams.set('_', Date.now());
            this.frame.src = url.toString();
        }

        onFrameLoad() {
            const doc = this.frame.contentDocument;
            if (doc && doc.head) {
                // The printout's own Print / Close bar has no use inside the panel.
                const style = doc.createElement('style');
                style.textContent = '.no-print-toolbar { display: none !important; }';
                doc.head.appendChild(style);
            }
            this.fit();
        }

        // The printout is wider than the panel on most screens: shrink it to fit instead of scrolling sideways.
        fit() {
            const page = this.frame.contentDocument && this.frame.contentDocument.documentElement;
            if (!page) return;
            page.style.zoom = '';
            const room = page.clientWidth;
            const width = page.scrollWidth;
            if (room && width > room) page.style.zoom = String(room / width);
        }

        // A saved document's panel (the detail pages): each ✓ is saved at once, for this
        // document only, through saveUrl ({key, value} -> {ok, error, rows, reload}).
        static forSavedDocument(root, { rows, printUrl, saveUrl }) {
            const panel = new DocumentPanel(root, {
                commit: async (key, value) => {
                    const response = await fetch(saveUrl, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ key, value }),
                    });
                    const data = await response.json();
                    if (!data.ok) return data;
                    if (data.reload) {
                        // The change shows elsewhere on the page too (status popup, schedule).
                        try { sessionStorage.setItem(TOAST_KEY, 'Saved'); } catch (err) { /* no storage */ }
                        window.location.reload();
                        return data;
                    }
                    panel.setRows(data.rows);
                    panel.reloadPrint();
                    DocumentPanel.toast('Saved');
                    return data;
                },
            });
            panel.setRows(rows);
            panel.setPrint({ url: printUrl });
            let remembered = null;
            try {
                remembered = sessionStorage.getItem(TOAST_KEY);
                sessionStorage.removeItem(TOAST_KEY);
            } catch (err) { /* no storage */ }
            if (remembered) DocumentPanel.toast(remembered);
            return panel;
        }

        static toast(message) {
            const toast = el('div', 'doc-panel-toast', message);
            document.body.append(toast);
            requestAnimationFrame(() => toast.classList.add('show'));
            setTimeout(() => {
                toast.classList.remove('show');
                setTimeout(() => toast.remove(), 300);
            }, 1800);
        }
    }

    window.DocumentPanel = DocumentPanel;
})();
