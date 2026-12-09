/* The console's only JavaScript. Five progressive enhancements, one module:
   - save one roster or audience cell without a page reload (PRD 42);
   - add or remove campaign-audience rows and refresh the panel (PRD 44);
   - redraw the campaign template preview 250ms after typing stops (PRD 45);
   - start a listing or grant run and stream its steps every 1.5s (PRD 47/50);
   - copy a community's draft to the clipboard (PRD 48).
   Without this file every form still POSTs and redirects; the copy button
   falls back to selecting the text so a person can copy it by hand. */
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

  /* PRD 48: copy a community draft. The button names its source with a
     data-copy selector so the same handler serves the grid card and the room. */
  var COPIED_FOR_MS = 1600;

  function copyFallback(target) {
    var text = target.value !== undefined ? target.value : target.textContent;
    var area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.left = "-9999px";
    document.body.appendChild(area);
    area.select();
    var ok = false;
    try { ok = document.execCommand("copy"); } catch (error) { ok = false; }
    area.remove();
    return ok;
  }

  function markCopied(button, ok) {
    if (button.dataset.label === undefined) button.dataset.label = button.textContent;
    button.textContent = ok ? "Copied ✓" : "Select the text and copy";
    window.setTimeout(function () {
      button.textContent = button.dataset.label;
    }, COPIED_FOR_MS);
  }

  function bindCopy(root) {
    root.querySelectorAll("[data-copy]").forEach(function (button) {
      if (button.dataset.bound === "1") return;
      button.dataset.bound = "1";
      button.addEventListener("click", function () {
        var target = document.querySelector(button.getAttribute("data-copy"));
        if (!target) return;
        var text = target.value !== undefined ? target.value : target.textContent;
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(function () {
            markCopied(button, true);
          }).catch(function () {
            markCopied(button, copyFallback(target));
          });
        } else {
          markCopied(button, copyFallback(target));
        }
      });
    });
  }

  /* PRD 47: start a listing run and stream its steps. The tile's form POSTs;
     with this file the request is a fetch, the tile turns "running" at once,
     and GET /channels/{id}/run/{run_id} is read every 1.5 s until it stops. */
  var RUN_POLL_MS = 1500;

  function runNode(action) {
    var node;
    if (action.kind === "run" || action.kind === "mark" || action.kind === "post") {
      node = document.createElement("form");
      node.method = "post";
      node.action = action.href;
      if (action.kind === "run") node.setAttribute("data-run-form", "");
      var button = document.createElement("button");
      button.type = "submit";
      button.className = "btn " + (action.style || "") + " sm";
      button.textContent = action.label;
      node.appendChild(button);
    } else if (action.kind === "link") {
      node = document.createElement("a");
      node.className = "btn " + (action.style || "") + " sm";
      node.href = action.href;
      node.target = "_blank";
      node.rel = "noopener";
      node.textContent = action.label;
    } else {
      node = document.createElement("button");
      node.type = "button";
      node.disabled = true;
      node.className = "btn " + (action.style || "") + " sm";
      node.textContent = action.label;
      if (action.title) node.title = action.title;
    }
    return node;
  }

  function paintTile(tile, t) {
    tile.className = "ltile " + t.css;
    if (t.run_id) tile.dataset.runId = t.run_id;
    var icon = tile.querySelector(".lh .ico");
    if (icon) {
      icon.setAttribute("style", t.icon_style);
      icon.textContent = t.icon;
    }
    var chip = tile.querySelector(".lh .chip");
    if (chip) {
      chip.className = "chip st-" + t.tone;
      chip.replaceChildren();
      var dot = document.createElement("span");
      dot.className = "d";
      chip.appendChild(dot);
      chip.appendChild(document.createTextNode(t.label));
    }
    var desc = tile.querySelector(".desc");
    if (desc) {
      desc.textContent = t.description;
      if (t.needs) {
        var unit = document.createElement("span");
        unit.className = "u";
        unit.textContent = "(" + t.needs + ")";
        desc.appendChild(document.createTextNode(" "));
        desc.appendChild(unit);
      }
    }
    var last = tile.querySelector(".lf");
    var previous = last && last.firstElementChild;
    if (previous && t.action) previous.replaceWith(runNode(t.action));
    var meta = tile.querySelector(".lf .meta");
    if (meta) meta.textContent = t.meta;
    var progress = tile.querySelector(".progmini");
    if (t.state === "running") {
      if (!progress) {
        progress = document.createElement("div");
        progress.className = "progmini";
        progress.appendChild(document.createElement("i"));
        if (last) last.before(progress);
      }
      progress.querySelector("i").style.width = (t.progress || 15) + "%";
    } else if (progress) {
      progress.remove();
    }
  }

  function setStarting(tile) {
    tile.className = "ltile running";
    var chip = tile.querySelector(".lh .chip");
    if (chip) {
      chip.className = "chip st-blue";
      chip.replaceChildren();
      var dot = document.createElement("span");
      dot.className = "d";
      chip.appendChild(dot);
      chip.appendChild(document.createTextNode("running"));
    }
    var meta = tile.querySelector(".lf .meta");
    if (meta) meta.textContent = "starting…";
    var previous = tile.querySelector(".lf").firstElementChild;
    if (previous) {
      var button = document.createElement("button");
      button.type = "button";
      button.disabled = true;
      button.className = "btn sm";
      var spin = document.createElement("span");
      spin.className = "spin";
      button.appendChild(spin);
      button.appendChild(document.createTextNode(" Running"));
      previous.replaceWith(button);
    }
  }

  function renderRun(run) {
    var log = document.getElementById("run-log");
    if (!log) return;
    log.dataset.runId = run.run_id;
    log.replaceChildren();
    (run.steps || []).forEach(function (step) {
      var row = document.createElement("div");
      row.className = "rstep " + step.css;
      var ic = document.createElement("span");
      ic.className = "ic";
      ic.textContent = step.ic;
      var tx = document.createElement("span");
      tx.className = "tx";
      tx.textContent = step.message;
      var ms = document.createElement("span");
      ms.className = "ms";
      ms.textContent = step.time;
      ms.title = step.at;
      row.appendChild(ic);
      row.appendChild(tx);
      row.appendChild(ms);
      log.appendChild(row);
    });
    var hint = document.querySelector("#run-panel .hint");
    if (hint && run.hint) hint.textContent = run.hint;
    var actions = document.getElementById("run-actions");
    if (actions) {
      actions.replaceChildren();
      (run.actions || []).forEach(function (action) {
        actions.appendChild(runNode(action));
      });
    }
    var evidence = document.getElementById("run-evidence");
    if (evidence) {
      evidence.hidden = !run.screenshot;
      var where = evidence.querySelector(".u");
      if (where) where.textContent = run.screenshot || "";
    }
  }

  function pollRun(tile, base, runId) {
    fetch(base + "/" + runId, {
      headers: { Accept: "application/json" },
      credentials: "same-origin"
    })
      .then(function (response) { return response.ok ? response.json() : null; })
      .then(function (run) {
        if (!run) return;
        renderRun(run);
        if (tile && run.tile) paintTile(tile, run.tile);
        if (run.status === "queued" || run.status === "running") {
          window.setTimeout(function () { pollRun(tile, base, runId); }, RUN_POLL_MS);
        } else if (!run.tile) {
          /* A run with no tile payload (a grant fill) changes the page's
             status chip and history, so repaint by reloading once. */
          window.location.reload();
        }
      })
      .catch(function () {
        window.setTimeout(function () { pollRun(tile, base, runId); }, RUN_POLL_MS);
      });
  }

  function startRun(form) {
    var tile = form.closest(".ltile");
    if (form.dataset.starting === "1") return;
    form.dataset.starting = "1";
    if (tile) setStarting(tile);
    var panel = document.getElementById("run-panel");
    fetch(form.action, {
      method: "POST",
      credentials: "same-origin",
      headers: { Accept: "application/json" }
    })
      .then(function (response) {
        if (!response.ok) throw new Error("run not started");
        return response.json();
      })
      .then(function (run) {
        /* A tile names its run API; a grant detail page posts from no tile, so
           the form's own action (".../fill") is the status base. */
        var base = (tile && tile.getAttribute("data-run-status-base")) ||
                   (panel && panel.getAttribute("data-run-status-base")) ||
                   form.action;
        if (panel) {
          if (tile) panel.setAttribute("data-channel-id", tile.getAttribute("data-channel-id"));
          if (base) panel.setAttribute("data-run-status-base", base);
          panel.setAttribute("data-run-status", "queued");
        }
        pollRun(tile, base, run.run_id);
      })
      .catch(function () { window.location.reload(); });
  }

  function bindRuns() {
    document.addEventListener("submit", function (event) {
      var form = event.target.closest ? event.target.closest("form[data-run-form]") : null;
      if (!form) return;
      event.preventDefault();
      startRun(form);
    });
    var panel = document.getElementById("run-panel");
    var log = document.getElementById("run-log");
    if (!panel || !log || !log.dataset.runId) return;
    var state = panel.getAttribute("data-run-status");
    if (state !== "queued" && state !== "running") return;
    var channelId = panel.getAttribute("data-channel-id");
    var tile = channelId
      ? document.querySelector('.ltile[data-channel-id="' + channelId + '"]')
      : null;
    pollRun(tile, panel.getAttribute("data-run-status-base"), log.dataset.runId);
  }

  document.addEventListener("DOMContentLoaded", function () {
    bindCells(document);
    bindAudience(document);
    bindPreview(document);
    bindEstimate(document);
    bindCopy(document);
    bindRuns();
  });
})();
