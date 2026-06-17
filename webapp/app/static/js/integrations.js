document.addEventListener('DOMContentLoaded', () => {
    // Copy to clipboard
    const copyBtn = document.getElementById('btn-copy-email');
    if (copyBtn) {
        copyBtn.addEventListener('click', () => {
            const input = document.getElementById('email-address');
            if (input) {
                input.select();
                input.setSelectionRange(0, 99999); // Mobile
                navigator.clipboard.writeText(input.value).then(() => {
                    const originalText = copyBtn.querySelector('.btn-text').textContent;
                    copyBtn.querySelector('.btn-text').textContent = "Copied!";
                    setTimeout(() => {
                        copyBtn.querySelector('.btn-text').textContent = originalText;
                    }, 2000);
                });
            }
        });
    }

    // Toggle Enable/Disable
    const toggle = document.getElementById('email-toggle');
    if (toggle) {
        toggle.addEventListener('change', async (e) => {
            const enabled = e.target.checked;
            const url = e.target.getAttribute('data-url');

            try {
                toggle.disabled = true; // prevent double click
                const response = await fetch(url, {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                        'X-CSRF-Token': document.querySelector('meta[name="csrf-token"]').getAttribute('content')
                    },
                    body: JSON.stringify({ enabled: enabled })
                });

                if (!response.ok) {
                    throw new Error("Failed to update");
                }

                // Update badge


            } catch (err) {
                console.error(err);
                e.target.checked = !enabled; // Revert
                alert("Error updating configuration");
            } finally {
                toggle.disabled = false;
            }
        });
    }

    // --- Custom Email Alias Logic ---
    const editBtn = document.getElementById('btn-edit-email');
    const editForm = document.getElementById('email-edit-form');
    const cancelBtn = document.getElementById('btn-cancel-edit');
    const saveBtn = document.getElementById('btn-save-email');

    if (editBtn && editForm) {
        editBtn.addEventListener('click', () => {
            const currentEmail = document.getElementById('email-address').value;
            const prefix = currentEmail.split('@')[0];
            document.getElementById('email-prefix-input').value = prefix;

            editForm.style.display = 'block';
            editBtn.style.display = 'none';
            document.getElementById('email-address').style.display = 'none';
            document.getElementById('btn-copy-email').style.display = 'none';
            document.getElementById('edit-error').style.display = 'none';
        });

        cancelBtn.addEventListener('click', () => {
            editForm.style.display = 'none';
            editBtn.style.display = 'inline-flex';
            document.getElementById('email-address').style.display = 'inline-block';
            document.getElementById('btn-copy-email').style.display = 'inline-flex';
        });

        saveBtn.addEventListener('click', async () => {
            const prefix = document.getElementById('email-prefix-input').value.trim();
            const url = editForm.getAttribute('data-update-url');
            const errorEl = document.getElementById('edit-error');

            errorEl.style.display = 'none';

            if (!prefix || prefix.length < 3) {
                errorEl.textContent = "Prefix too short (min 3 chars).";
                errorEl.style.display = 'block';
                return;
            }

            saveBtn.disabled = true;

            try {
                const resp = await fetch(url, {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                        'X-CSRF-Token': document.querySelector('meta[name="csrf-token"]').getAttribute('content')
                    },
                    body: JSON.stringify({ local_part: prefix })
                });

                const data = await resp.json();

                if (!resp.ok) {
                    throw new Error(data.error || "Update failed");
                }

                // Success
                window.location.reload();

            } catch (err) {
                errorEl.textContent = err.message;
                errorEl.style.display = 'block';
                saveBtn.disabled = false;
            }
        });
    }
});
