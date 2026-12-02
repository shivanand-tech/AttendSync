// AttendSync Frontend Interactions
document.addEventListener('DOMContentLoaded', function () {
  // Toggle password visibility
  const togglePassBtn = document.getElementById('togglePassword');
  const passwordInput = document.getElementById('id_password');
  if (togglePassBtn && passwordInput) {
    togglePassBtn.addEventListener('click', function () {
      const type = passwordInput.getAttribute('type') === 'password' ? 'text' : 'password';
      passwordInput.setAttribute('type', type);
      const icon = togglePassBtn.querySelector('i');
      if (icon) {
        icon.classList.toggle('bi-eye');
        icon.classList.toggle('bi-eye-slash');
      }
    });
  }

  // Auto-dismiss alerts after 6 seconds
  const autoAlerts = document.querySelectorAll('.alert-dismissible');
  autoAlerts.forEach(function (alertEl) {
    setTimeout(function () {
      try {
        const bsAlert = bootstrap.Alert.getOrCreateInstance(alertEl);
        if (bsAlert) {
          bsAlert.close();
        }
      } catch (e) {
        // Fallback dismiss
        alertEl.style.display = 'none';
      }
    }, 6000);
  });

  // Login form submit loading state
  const loginForm = document.getElementById('loginForm');
  const loginBtn = document.getElementById('loginSubmitBtn');
  if (loginForm && loginBtn) {
    loginForm.addEventListener('submit', function () {
      loginBtn.disabled = true;
      loginBtn.innerHTML = '<span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span> Authenticating...';
    });
  }
});

