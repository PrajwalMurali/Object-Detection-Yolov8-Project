document.addEventListener("DOMContentLoaded", () => {
    // 1. Mobile navigation toggle
    const navToggle = document.querySelector(".nav-toggle");
    const navList = document.getElementById("primary-nav");
    if (navToggle && navList) {
        navToggle.addEventListener("click", () => {
            const expanded = navToggle.getAttribute("aria-expanded") === "true";
            navToggle.setAttribute("aria-expanded", String(!expanded));
            navList.classList.toggle("open");
        });
    }

    // 2. Dismissible flash messages
    document.querySelectorAll(".flash-close").forEach((btn) => {
        btn.addEventListener("click", () => btn.closest(".flash")?.remove());
    });

    // 3. CSRF helper for Fetch API POST requests
    const getCookie = (name) => {
        const match = document.cookie.match(new RegExp("(^| )" + name + "=([^;]+)"));
        return match ? decodeURIComponent(match[2]) : "";
    };

    // 4. AJAX: "Me too" support toggle on complaint detail
    const supportBtn = document.getElementById("support-btn");
    if (supportBtn) {
        supportBtn.addEventListener("click", async () => {
            const url = supportBtn.dataset.url;
            supportBtn.disabled = true;
            try {
                const res = await fetch(url, {
                    method: "POST",
                    headers: {
                        "X-CSRFToken": getCookie("csrftoken"),
                        "Accept": "application/json",
                    },
                });
                const data = await res.json();
                if (!res.ok) {
                    alert(data.error || "Could not update support.");
                    return;
                }
                const countEl = document.getElementById("support-count");
                const labelEl = document.getElementById("support-label");
                if (countEl) countEl.textContent = data.count;
                if (labelEl) labelEl.textContent = data.supported ? "Supported (undo)" : "Me too! Support";
                supportBtn.classList.toggle("supported", data.supported);
            } catch (err) {
                console.error(err);
            } finally {
                supportBtn.disabled = false;
            }
        });
    }

    // 5. AJAX: Live authority suggestion on complaint create/edit form
    const categorySelect = document.getElementById("id_category");
    const roadTypeSelect = document.getElementById("id_road_type");
    const suggestionBox = document.getElementById("authority-suggestion");
    const severitySelect = document.getElementById("id_severity");

    const updateSuggestion = async () => {
        if (!categorySelect || !roadTypeSelect || !suggestionBox) return;
        const categoryId = categorySelect.value;
        const roadType = roadTypeSelect.value;
        if (!categoryId || !roadType) {
            suggestionBox.innerHTML = "Select a damage category and road type to see the suggested authority.";
            return;
        }
        try {
            const params = new URLSearchParams({ category: categoryId, road_type: roadType });
            const res = await fetch(`/api/suggest-authority/?${params.toString()}`);
            const data = await res.json();
            if (data.found) {
                suggestionBox.innerHTML =
                    `Suggested Authority: <strong>${data.code}</strong> (${data.name})` +
                    (data.helpline ? ` · Helpline: ${data.helpline}` : "");
                if (severitySelect && !severitySelect.dataset.userTouched && data.default_severity) {
                    severitySelect.value = data.default_severity;
                }
            } else {
                suggestionBox.textContent = "Super Administrator will route this complaint manually.";
            }
        } catch (err) {
            console.error(err);
        }
    };

    if (severitySelect) {
        severitySelect.addEventListener("change", () => {
            severitySelect.dataset.userTouched = "1";
        });
    }
    if (categorySelect && roadTypeSelect) {
        categorySelect.addEventListener("change", updateSuggestion);
        roadTypeSelect.addEventListener("change", updateSuggestion);
        updateSuggestion();
    }

    // 6. Clear dropdown when user types a custom category or custom ward
    const customCat = document.getElementById("id_custom_category");
    const customWard = document.getElementById("id_custom_ward");
    const wardSelect = document.getElementById("id_ward");
    if (customCat && categorySelect) {
        customCat.addEventListener("input", () => {
            if (customCat.value.trim()) {
                categorySelect.value = "";
                updateSuggestion();
            }
        });
        categorySelect.addEventListener("change", () => {
            if (categorySelect.value) customCat.value = "";
        });
    }
    if (customWard && wardSelect) {
        customWard.addEventListener("input", () => {
            if (customWard.value.trim()) wardSelect.value = "";
        });
        wardSelect.addEventListener("change", () => {
            if (wardSelect.value) customWard.value = "";
        });
    }

    // 7. Global Top-Right User Profile Modal
    const navModal = document.getElementById("nav-profile-modal");
    if (navModal) {
        const openTriggers = [
            document.getElementById("open-nav-profile-modal"),
            document.getElementById("open-profile-modal"),
        ].filter(Boolean);
        const laterBtn = document.getElementById("nav-profile-later-btn");
        const closeX = document.getElementById("nav-profile-close-x");
        const photoInput = document.getElementById("id_nav_profile_photo");
        const previewImg = document.getElementById("nav-profile-preview-img");
        const fallback = document.getElementById("nav-profile-preview-fallback");

        const openModal = () => { navModal.style.display = "flex"; };
        const closeModal = () => {
            navModal.style.display = "none";
            sessionStorage.setItem("profilePromptDismissed", "1");
        };

        openTriggers.forEach((btn) => btn.addEventListener("click", openModal));
        if (laterBtn) laterBtn.addEventListener("click", closeModal);
        if (closeX) closeX.addEventListener("click", closeModal);
        navModal.addEventListener("click", (e) => { if (e.target === navModal) closeModal(); });

        if (photoInput) {
            photoInput.addEventListener("change", () => {
                const file = photoInput.files && photoInput.files[0];
                if (!file) return;
                const reader = new FileReader();
                reader.onload = (ev) => {
                    previewImg.src = ev.target.result;
                    previewImg.style.display = "block";
                    if (fallback) fallback.style.display = "none";
                };
                reader.readAsDataURL(file);
            });
        }
    }

    // 8. Role-Based Login Alert Popup
    const loginPopup = document.getElementById("login-alert-popup");
    if (loginPopup) {
        const closeLoginPopup = () => { loginPopup.style.display = "none"; };
        document.getElementById("login-popup-close-x")?.addEventListener("click", closeLoginPopup);
        document.getElementById("login-popup-later")?.addEventListener("click", closeLoginPopup);
        loginPopup.addEventListener("click", (e) => { if (e.target === loginPopup) closeLoginPopup(); });
    }
});

