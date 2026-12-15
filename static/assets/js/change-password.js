/* Change-password popups (Edit Account in Access Management, and the technician Settings page).
 *
 * Any <form data-change-password> is sent in the background. A refusal from the server
 * (wrong old password, mismatch, ...) is shown inside the popup, so the typed values stay;
 * on success the page reloads and shows the green confirmation message.
 */
document.addEventListener('submit', async function (event) {
    var form = event.target;
    if (!form.matches || !form.matches('form[data-change-password]')) return;
    event.preventDefault();

    var error = form.querySelector('[data-error]');
    var button = form.querySelector('[type="submit"]');
    error.hidden = true;
    button.disabled = true;

    var message = 'The password could not be saved. Check the connection and try again.';
    try {
        var response = await fetch(form.action, {
            method: 'POST',
            body: new FormData(form),
            headers: { 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json' },
        });
        var data = await response.json();
        if (data.status === 'success') {
            window.location.reload();
            return;
        }
        message = data.message || message;
    } catch (e) {
        // No JSON answer (e.g. the session expired and the login page came back): keep the default message.
    }
    error.textContent = message;
    error.hidden = false;
    button.disabled = false;
});
