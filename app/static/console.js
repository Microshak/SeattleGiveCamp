/* The console's only JavaScript: save one roster cell without a page reload.
   Without this file every cell is still a normal form that POSTs and redirects. */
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
      method: "PATCH",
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
            bind(fresh);
          }
          mark(fresh || td, response.ok);
        });
      })
      .catch(function () { mark(td, false); })
      .finally(function () { form.dataset.saving = "0"; });
  }

  function bind(td) {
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

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("td[data-cell]").forEach(bind);
  });
})();
