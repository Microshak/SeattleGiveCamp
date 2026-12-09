/* The console's only JavaScript. Three progressive enhancements, one module:
   - save one roster or audience cell without a page reload (PRD 42);
   - add or remove campaign-audience rows and refresh the panel (PRD 44);
   - redraw the campaign template preview 250ms after typing stops (PRD 45).
   Without this file every form still POSTs and redirects. */
(function () {
  "use strict";

  var SAVED_FOR_MS = 2000;
  /* PRD 45 gives the preview 400ms from "stopped typing" to "updated". The
     timer is where the debounce ends, not where the fetch finishes, so 400
     spends the whole budget waiting: measured end-to-end at 418ms. 250ms
     leaves ~150ms for the POST and the iframe swap and measures inside 400. */
  var PREVIEW_MS = 250;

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

  function bindPreview(root) {
    var form = root.querySelector("form[data-preview]");
    var frame = form && document.getElementById(form.getAttribute("data-preview"));
    var editor = form && form.querySelector("textarea[name=html]");
    if (!form || !frame || !editor) return;
    var url = form.getAttribute("data-preview-url") || form.action;
    var timer = null;
    var seq = 0;
    function update() {
      var mine = ++seq;
      fetch(url, {
        method: "POST",
        body: new FormData(form),
        credentials: "same-origin"
      })
        .then(function (response) { return response.text(); })
        .then(function (html) { if (mine === seq) frame.srcdoc = html; })
        .catch(function () {});
    }
    editor.addEventListener("input", function () {
      window.clearTimeout(timer);
      timer = window.setTimeout(update, PREVIEW_MS);
    });
  }

  /* PRD 46: while a Delivery pace field is edited, ask the same page for the
     recalculation and swap only its estimate block. Nothing is saved until
     the person presses Save pace; a failed recalc leaves the last figures. */
  function bindEstimate(root) {
    var form = root.querySelector("form[data-live-estimate]");
    if (!form) return;
    var url = form.getAttribute("data-live-estimate");
    var timer = null;
    function refresh() {
      var data = new FormData(form);
      data.set("tab", "3");
      var query = new URLSearchParams(data).toString();
      fetch(url + "?" + query, { credentials: "same-origin" })
        .then(function (response) { return response.ok ? response.text() : null; })
        .then(function (html) {
          if (!html) return;
          var freshDoc = new DOMParser().parseFromString(html, "text/html");
          var fresh = freshDoc.querySelector(".js-calc");
          var current = document.querySelector(".js-calc");
          if (fresh && current) current.replaceWith(document.importNode(fresh, true));
        })
        .catch(function () {});
    }
    form.querySelectorAll("[data-live-estimate-field]").forEach(function (field) {
      field.addEventListener("input", function () {
        window.clearTimeout(timer);
        timer = window.setTimeout(refresh, 250);
      });
      field.addEventListener("change", function () {
        window.clearTimeout(timer);
        timer = window.setTimeout(refresh, 250);
      });
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    bindCells(document);
    bindAudience(document);
    bindPreview(document);
    bindEstimate(document);
  });
})();
