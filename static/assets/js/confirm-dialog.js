/* The app's confirmation popup, in the style of the status popup, instead of the browser's
 * confirm() and alert().
 *
 *   confirmDialog({ title, message, itemsTitle, items, note, confirmText, danger, alertOnly, returnToPrevious })
 *       .then(confirmed => { ... });
 *   alertDialog(message, title)        a notice with one Close button
 *   <form data-confirm="Delete this photo?" data-confirm-title="..." data-confirm-text="..." data-confirm-danger>
 *                                      asks before the form is sent
 *
 * Opened from inside another popup, it takes that popup's place and gives it back when
 * cancelled, or always with returnToPrevious (the popup goes on after the answer).
 * All text is set as text, never as HTML.
 */
(function () {
    let modal;

    function build() {
        modal = document.createElement('div');
        modal.className = 'modal fade';
        modal.id = 'confirmDialogModal';
        modal.tabIndex = -1;
        modal.innerHTML = `
            <div class="modal-dialog modal-dialog-centered">
                <div class="modal-content border-0 shadow-lg" style="border-radius: 16px;">
                    <div class="modal-header border-0 pb-0">
                        <h5 class="modal-title fw-bold" data-title></h5>
                        <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>
                    </div>
                    <div class="modal-body py-3">
                        <p class="mb-3 text-dark" data-message></p>
                        <div class="p-3 mb-3 rounded-3" data-items style="background: #f8fafc; border: 1px solid #e2e8f0;">
                            <div class="fw-bold text-dark mb-1" style="font-size: 13.5px;" data-items-title></div>
                            <ul class="small text-secondary mb-0 ps-3"></ul>
                        </div>
                        <div class="small fw-semibold" style="color: #475569;" data-note></div>
                    </div>
                    <div class="modal-footer border-0 pt-0">
                        <button type="button" class="btn btn-sm btn-mac-secondary btn-apple-pill" data-bs-dismiss="modal" data-cancel></button>
                        <button type="button" class="btn btn-sm btn-apple-pill fw-bold" data-confirm></button>
                    </div>
                </div>
            </div>`;
        document.body.appendChild(modal);
    }

    window.confirmDialog = function (options) {
        if (!modal) build();
        const {
            title = 'Confirm', message = '', itemsTitle = '', items = [], note = '',
            confirmText = 'Yes, Continue', danger = false, alertOnly = false, returnToPrevious = false,
        } = options;

        modal.querySelector('[data-title]').textContent = title;
        modal.querySelector('[data-message]').textContent = message;
        const itemsBox = modal.querySelector('[data-items]');
        itemsBox.hidden = !items.length;
        itemsBox.querySelector('[data-items-title]').textContent = itemsTitle;
        itemsBox.querySelector('[data-items-title]').hidden = !itemsTitle;
        itemsBox.querySelector('ul').replaceChildren(...items.map(text => {
            const li = document.createElement('li');
            li.textContent = text;
            return li;
        }));
        const noteBox = modal.querySelector('[data-note]');
        noteBox.textContent = note;
        noteBox.hidden = !note;
        modal.querySelector('[data-cancel]').textContent = alertOnly ? 'Close' : 'Cancel';
        const confirmButton = modal.querySelector('[data-confirm]');
        confirmButton.hidden = alertOnly;
        confirmButton.textContent = confirmText;
        confirmButton.className = `btn btn-sm btn-apple-pill fw-bold ${danger ? 'btn-danger' : 'btn-mac-primary'}`;

        const previous = document.querySelector('.modal.show:not(#confirmDialogModal)');
        return new Promise(resolve => {
            let confirmed = false;
            confirmButton.onclick = () => {
                confirmed = true;
                bootstrap.Modal.getInstance(modal).hide();
            };
            modal.addEventListener('hidden.bs.modal', () => {
                if ((!confirmed || returnToPrevious) && previous) bootstrap.Modal.getOrCreateInstance(previous).show();
                resolve(confirmed);
            }, { once: true });
            const show = () => bootstrap.Modal.getOrCreateInstance(modal).show();
            if (previous) {
                previous.addEventListener('hidden.bs.modal', show, { once: true });
                bootstrap.Modal.getOrCreateInstance(previous).hide();
            } else {
                show();
            }
        });
    };

    window.alertDialog = function (message, title = 'Attention') {
        return window.confirmDialog({ title, message, alertOnly: true });
    };

    // <form data-confirm="..."> asks first; once confirmed it is sent without asking again.
    document.addEventListener('submit', event => {
        const form = event.target;
        if (!form.dataset || form.dataset.confirm === undefined || form.dataset.confirmed) return;
        // Caught on the way down, so the form's own submit handlers wait for the answer too.
        event.preventDefault();
        event.stopPropagation();
        window.confirmDialog({
            title: form.dataset.confirmTitle || 'Confirm',
            message: form.dataset.confirm,
            confirmText: form.dataset.confirmText || 'Yes, Continue',
            danger: form.dataset.confirmDanger !== undefined,
        }).then(confirmed => {
            if (!confirmed) return;
            form.dataset.confirmed = '1';
            form.requestSubmit();
        });
    }, true);
})();
