// Tawazon progressive enhancements. Every page works without this file.
(function () {
  "use strict";
  document.documentElement.classList.add("js");

  function each(selector, fn) {
    Array.prototype.forEach.call(document.querySelectorAll(selector), fn);
  }

  // Segmented control: show one scenario form at a time.
  each("[data-segmented]", function (control) {
    var buttons = Array.prototype.slice.call(control.querySelectorAll("[role='tab']"));
    function select(button, focus) {
      buttons.forEach(function (item) {
        var active = item === button;
        item.setAttribute("aria-selected", active ? "true" : "false");
        item.tabIndex = active ? 0 : -1;
        var panel = document.getElementById(item.getAttribute("aria-controls"));
        if (panel) panel.hidden = !active;
      });
      if (focus) button.focus();
    }
    buttons.forEach(function (button, index) {
      // Respond on press, not on release.
      button.addEventListener("pointerdown", function (event) {
        if (event.button === 0) select(button, false);
      });
      button.addEventListener("click", function () { select(button, false); });
      button.addEventListener("keydown", function (event) {
        var step = { ArrowLeft: 1, ArrowRight: -1, ArrowDown: 1, ArrowUp: -1 }[event.key]; // RTL order
        var target = event.key === "Home" ? buttons[0] : event.key === "End" ? buttons[buttons.length - 1] : null;
        if (!step && !target) return;
        event.preventDefault();
        select(target || buttons[(index + step + buttons.length) % buttons.length], true);
      });
    });
    var initial = buttons.filter(function (b) { return b.dataset.initial === "true"; })[0] || buttons[0];
    if (initial) select(initial, false);
  });

  // Forms that change real data ask once before submitting.
  each("form[data-confirm]", function (form) {
    form.addEventListener("submit", function (event) {
      if (!window.confirm(form.dataset.confirm)) event.preventDefault();
    });
  });

  // Pending state: solving can take seconds, so say so and block double submits.
  each("form[data-pending]", function (form) {
    form.addEventListener("submit", function (event) {
      if (event.defaultPrevented) return;
      var button = form.querySelector("button[type='submit']");
      if (!button) return;
      if (button.getAttribute("aria-busy") === "true") { event.preventDefault(); return; }
      button.setAttribute("aria-busy", "true");
      button.dataset.label = button.textContent;
      button.textContent = form.dataset.pending;
    });
  });
  window.addEventListener("pageshow", function () {
    each("button[aria-busy='true']", function (button) {
      button.removeAttribute("aria-busy");
      if (button.dataset.label) button.textContent = button.dataset.label;
    });
  });

  // Term switcher submits on change; its button is only needed without JS.
  each("form[data-autosubmit]", function (form) {
    form.querySelectorAll("[data-hide-with-js]").forEach(function (el) { el.hidden = true; });
    form.addEventListener("change", function () { form.submit(); });
  });

  // Print button on reports.
  each("[data-print]", function (button) {
    button.hidden = false;
    button.addEventListener("click", function () { window.print(); });
  });

  // Instant filter for long tables, with a visible "no match" row.
  each("input[data-filter]", function (input) {
    var table = document.getElementById(input.dataset.filter);
    if (!table || !table.tBodies[0]) return;
    var body = table.tBodies[0];
    var rows = Array.prototype.slice.call(body.rows);
    var columns = table.tHead ? table.tHead.rows[0].cells.length : 1;
    var none = document.createElement("tr");
    var cell = document.createElement("td");
    cell.colSpan = columns;
    cell.className = "empty-cell";
    cell.textContent = "لا نتائج مطابقة.";
    none.appendChild(cell);
    none.hidden = true;
    body.appendChild(none);
    input.addEventListener("input", function () {
      var query = input.value.trim().toLowerCase();
      var shown = 0;
      rows.forEach(function (row) {
        var match = query === "" || row.textContent.toLowerCase().indexOf(query) !== -1;
        row.hidden = !match;
        if (match) shown += 1;
      });
      none.hidden = shown !== 0;
    });
  });
})();
