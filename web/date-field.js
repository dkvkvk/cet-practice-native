(function (root) {
  "use strict";

  function dateLabel(value) {
    const fields = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
    return fields ? `${fields[1]} 年 ${Number(fields[2])} 月 ${Number(fields[3])} 日` : "选择年 / 月 / 日";
  }

  function markup(id, value, escapeHtml) {
    return `<span class="date-field input-control">
      <span data-date-label aria-hidden="true">${dateLabel(value)}</span>
      <input id="${id}" type="date" min="0001-01-01" max="9999-12-31" value="${escapeHtml(value)}">
      <svg aria-hidden="true" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.7">
        <rect x="4" y="6" width="16" height="14" rx="2"/><path d="M8 4v4m8-4v4M4 11h16"/>
      </svg>
    </span>`;
  }

  function bind(input, onChange) {
    const label = input.parentElement.querySelector("[data-date-label]");
    input.addEventListener("input", () => { label.textContent = dateLabel(input.value); });
    input.addEventListener("change", () => {
      if (!input.validity.valid) return;
      label.textContent = dateLabel(input.value);
      onChange(input.value);
    });
    const open = () => {
      try { input.showPicker?.(); } catch { /* The native indicator remains available. */ }
    };
    input.addEventListener("click", open);
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        open();
      } else if (event.key === "Delete" || event.key === "Backspace") {
        event.preventDefault();
        input.value = "";
        input.dispatchEvent(new Event("change"));
      }
    });
  }

  root.VerbaDateField = { dateLabel, markup, bind };
})(typeof window === "undefined" ? globalThis : window);
