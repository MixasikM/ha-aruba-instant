(function () {
  var root = document.documentElement;
  var saved = null;
  try { saved = localStorage.getItem("aruba_docs_theme"); } catch (e) {}
  var prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  var initial = saved || (prefersDark ? "dark" : "light");

  function applyTheme(theme, syncPreview) {
    root.setAttribute("data-theme", theme);
    var toggle = document.getElementById("theme-toggle");
    if (toggle) {
      toggle.textContent = theme === "dark" ? toggle.dataset.lightLabel : toggle.dataset.darkLabel;
    }
    if (syncPreview) {
      setPreview(theme);
    }
  }

  function setPreview(mode) {
    var img = document.getElementById("dashboard-preview-img");
    if (!img) return;
    img.src = mode === "dark" ? img.dataset.darkSrc : img.dataset.lightSrc;
    var lightBtn = document.getElementById("preview-light-btn");
    var darkBtn = document.getElementById("preview-dark-btn");
    if (lightBtn && darkBtn) {
      lightBtn.classList.toggle("active", mode === "light");
      darkBtn.classList.toggle("active", mode === "dark");
    }
  }

  applyTheme(initial, true);

  document.addEventListener("DOMContentLoaded", function () {
    applyTheme(root.getAttribute("data-theme") || initial, true);
    var toggle = document.getElementById("theme-toggle");
    if (toggle) {
      toggle.addEventListener("click", function () {
        var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
        try { localStorage.setItem("aruba_docs_theme", next); } catch (e) {}
        applyTheme(next, true);
      });
    }
    var lightBtn = document.getElementById("preview-light-btn");
    var darkBtn = document.getElementById("preview-dark-btn");
    if (lightBtn) lightBtn.addEventListener("click", function () { setPreview("light"); });
    if (darkBtn) darkBtn.addEventListener("click", function () { setPreview("dark"); });
    var menuToggle = document.getElementById("menu-toggle");
    var siteHeader = document.getElementById("site-header");
    if (menuToggle && siteHeader) {
      menuToggle.addEventListener("click", function () {
        var open = siteHeader.classList.toggle("menu-open");
        menuToggle.setAttribute("aria-expanded", open ? "true" : "false");
        menuToggle.textContent = open ? "✕" : "☰";
      });
    }
  });
})();
