// SPA navigation, page lifecycle and contextual guides.
(function (root) {
  "use strict";

  function create({ state, saveState, renderers, clearPageClock, allPapersForExam,
                    leaveVocab, leaveWorkbench, applyZen }) {
    function navigate(page) {
      if (state.page === "vocab" && page !== "vocab") leaveVocab();
      if (state.page === "workbench" && page !== "workbench") leaveWorkbench();
      state.page = page;
      saveState();
      document.querySelectorAll(".nav-item").forEach((btn) => {
        btn.classList.toggle("active", btn.dataset.page === page);
      });
      setSidebar(false);
      renderPage();
    }

    function setExam(exam) {
      state.exam = exam;
      const examSelect = document.getElementById("exam-select");
      if (examSelect && examSelect.value !== exam) examSelect.value = exam;
      const candidate = allPapersForExam()[0];
      if (candidate) state.activePaperKey = candidate.paper_key;
      saveState();
      renderPage();
    }

    function guideContext() {
      return {
        getExam: () => state.exam,
        setExam,
        navigate,
        markSeen: () => {
          if (window.VerbaGuide) {
            state.onboardingVersion = window.VerbaGuide.GUIDE_VERSION;
            saveState();
          }
        },
      };
    }

    function openWelcomeGuide() {
      if (window.VerbaGuide) window.VerbaGuide.openWelcomeGuide(guideContext());
    }

    function openSyncHelp(topic = "overview") {
      if (window.VerbaGuide) window.VerbaGuide.openSyncHelp(guideContext(), topic);
    }

    function renderPage() {
      window.Writing?.stop();
      clearPageClock();
      const root = document.getElementById("page-root");
      root.onpointerup = root.ondblclick = root.onkeydown = root.scanSelection = null;
      (renderers[state.page] || renderers.today)(root);
      applyZen();
    }

    function setSidebar(open) {
      const sidebar = document.getElementById("sidebar");
      const toggle = document.getElementById("menu-toggle");
      const focusedInSidebar = sidebar.contains(document.activeElement);
      sidebar.classList.toggle("open", open);
      toggle.setAttribute("aria-expanded", String(open));
      if (open) sidebar.querySelector(".nav-item.active, .nav-item[aria-current='page']")?.focus();
      else if (focusedInSidebar && toggle.getClientRects().length) toggle.focus({ preventScroll: true });
    }

    function requestedRoute(location) {
      const requested = new URLSearchParams(location.search).get("page") || location.hash.replace(/^#/, "");
      if (Object.hasOwn(renderers, requested)) state.page = requested;
      return requested;
    }

    return { navigate, setExam, renderPage, openWelcomeGuide, openSyncHelp, setSidebar, requestedRoute };
  }

  root.VerbaAppRouter = { create };
})(window);
