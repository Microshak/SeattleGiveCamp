/* The console's only JavaScript. Two progressive enhancements, one module:
   - save one roster or audience cell without a page reload (PRD 42);
   - add or remove campaign-audience rows and refresh the panel (PRD 44).
   Without this file every form still POSTs and redirects. */
(function () {
  "use strict";

  var SAVED_FOR_MS = 2000;

  function mark(td, ok) {
    var tick = document.createElement("span");
    tick.className = ok ? "cell-tick" : "cell-tick bad";
    tick.textContent = ok ? "✓ saved" : "not saved";
    td.appendChild(tick);
    window.setTimeout(function () { tick.remove(); }, SAVED_FOR_MS);
  }

  function save(td, form) {
    if (form.dataset.saving === "1") return;
    form.dataset.saving = "1";
    fetch(form.action, {
      method: (form.getAttribute("method") || "post").toUpperCase(),
      body: new FormData(form),
      headers: { "X-Roster-Cell": "1" },
      credentials: "same-origin"
    })
      .then(function (response) {
        return response.text().then(function (html) {
          var fresh = new DOMParser()
            .parseFromString("<table><tbody>" + html + "</tbody></table>", "text/html")
            .querySelector("td[data-cell]");
          if (fresh) {
            td.replaceWith(fresh);
            bindCell(fresh);
          }
          mark(fresh || td, response.ok);
        });
      })
      .catch(function () { mark(td, false); })
      .finally(function () { form.dataset.saving = "0"; });
  }

  function bindCell(td) {
    var form = td.querySelector("form.cellform");
    var input = form && form.querySelector(".cell");
    if (!form || !input) return;
    input.addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        event.preventDefault();
        input.blur();
      }
    });
    input.addEventListener("blur", function () {
      if (input.value === input.defaultValue) return;
      save(td, form);
    });
  }

  function bindCells(root) {
    root.querySelectorAll("td[data-cell]").forEach(bindCell);
  }

  function replaceAudience(panel, html) {
    panel.innerHTML = html;
    bindCells(panel);
    bindAudience(panel);
  }

  function bindAudience(root) {
    root.querySelectorAll("form.audience-action").forEach(function (form) {
      if (form.dataset.bound === "1") return;
      form.dataset.bound = "1";
      form.addEventListener("submit", function (event) {
        event.preventDefault();
        fetch(form.action, {
          method: "POST",
          body: new FormData(form),
          headers: { "X-Audience": "1" },
          credentials: "same-origin"
        })
          .then(function (response) {
            // A refusal is a styled full page; let the browser show it.
            if (!response.ok) { form.submit(); return; }
            response.text().then(function (html) {
              var panel = document.getElementById("audience-panel");
              if (panel) replaceAudience(panel, html);
            });
          })
          .catch(function () { form.submit(); });
      });
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    bindCells(document);
    bindAudience(document);
  });
})();
