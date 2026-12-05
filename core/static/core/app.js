// TAWAZON progressive enhancements. Every page works without this file.
(function () {
  "use strict";
  document.documentElement.classList.add("js");

  // Segmented control: show one scenario form at a time.
  document.querySelectorAll("[data-segmented]").forEach(function (control) {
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
    // Respond on press, not on release.
    buttons.forEach(function (button, index) {
      button.addEventListener("pointerdown", function (event) {
        if (event.button === 0) select(button, false);
      });
      button.addEventListener("click", function () { select(button, false); });
      button.addEventListener("keydown", function (event) {
        var step = { ArrowLeft: 1, ArrowRight: -1, ArrowDown: 1, ArrowUp: -1 }[event.key]; // RTL order
        if (!step) return;
        event.preventDefault();
        select(buttons[(index + step + buttons.length) % buttons.length], true);
      });
    });
    var initial = buttons.filter(function (b) { return b.dataset.initial === "true"; })[0] || buttons[0];
    if (initial) select(initial, false);
  });

  // Pending state: solving can take seconds, so say so and block double submits.
  document.querySelectorAll("form[data-pending]").forEach(function (form) {
    form.addEventListener("submit", function () {
      var button = form.querySelector("button[type='submit']");
      if (!button) return;
      button.setAttribute("aria-busy", "true");
      button.dataset.label = button.textContent;
      button.textContent = form.dataset.pending;
    });
  });
  window.addEventListener("pageshow", function () {
    document.querySelectorAll("button[aria-busy='true']").forEach(function (button) {
      button.removeAttribute("aria-busy");
      if (button.dataset.label) button.textContent = button.dataset.label;
    });
  });

  // Instant filter for long tables.
  document.querySelectorAll("input[data-filter]").forEach(function (input) {
    var table = document.getElementById(input.dataset.filter);
    if (!table) return;
    var rows = Array.prototype.slice.call(table.tBodies[0].rows);
    input.addEventListener("input", function () {
      var query = input.value.trim().toLowerCase();
      rows.forEach(function (row) {
        row.hidden = query !== "" && row.textContent.toLowerCase().indexOf(query) === -1;
      });
    });
  });
})();
