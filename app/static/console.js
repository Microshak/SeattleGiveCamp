/* The console's only JavaScript. Six progressive enhancements, one module:
   - save one roster or audience cell without a page reload (PRD 42);
   - add or remove campaign-audience rows and refresh the panel (PRD 44);
   - redraw the campaign template preview 250ms after typing stops (PRD 45);
   - start a listing or grant run and stream its steps every 1.5s (PRD 47/50);
   - copy a community's draft to the clipboard (PRD 48);
   - open the assistant's popover and run plan -> apply -> undo (PRD 54).
   Without this file every form still POSTs and redirects; the copy button
   falls back to selecting the text so a person can copy it by hand. The
   assistant's button is the one thing that is inert without it, because a
   plan cannot be shown without asking the server for one. */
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

  /* PRD 54: the assistant. The Ask button and the popover are in base.html so
     every screen has them; this handler is the only thing that talks to
     /assistant/ask, /assistant/apply and /assistant/undo. The plan card is the
     mockup's (steps, note, Apply / Change) and the result card adds Open /
     Undo. Nothing here sends: there is no op for it on the server either. */
  var ASSISTANT_GAP = 23;

  function bindAssistant() {
    var root = document.getElementById("assistant");
    if (!root) return;
    var drawer = document.getElementById("assistant-drawer");
    var fab = document.getElementById("assistant-fab");
    var log = document.getElementById("assistant-log");
    var form = document.getElementById("assistant-form");
    var input = document.getElementById("assistant-message");
    var closer = document.getElementById("assistant-close");
    if (!drawer || !fab || !log || !form || !input) return;

    var route = root.getAttribute("data-route") || window.location.pathname;
    var opener = null;
    var busy = false;

    function mk(tag, className, text) {
      var node = document.createElement(tag);
      if (className) node.className = className;
      if (text !== undefined && text !== null) node.textContent = text;
      return node;
    }

    function scrollDown() { log.scrollTop = log.scrollHeight; }

    function addBubble(who, text, me) {
      if (!text) return;
      var msg = mk("div", me ? "msg me" : "msg");
      msg.appendChild(mk("span", "who", who));
      msg.appendChild(mk("div", "bub", text));
      log.appendChild(msg);
      scrollDown();
    }

    function contextIds() {
      /* The campaign page names the campaign it shows; every other screen
         names none, and the server falls back to matching the sentence. */
      var match = /^\/volunteers\/campaigns\/([^\/?#]+)/.exec(route || "");
      return match ? [decodeURIComponent(match[1])] : [];
    }

    function post(url, body) {
      return fetch(url, {
        method: "POST",
        headers: { "content-type": "application/json", accept: "application/json" },
        body: JSON.stringify(body),
        credentials: "same-origin"
      }).then(function (response) {
        return response.json().catch(function () { return {}; }).then(function (data) {
          return { ok: response.ok, status: response.status, data: data || {} };
        });
      });
    }

    function addPlan(data) {
      var card = mk("div", "plan");
      var head = mk("div", "ph");
      var count = (data.plan || []).length;
      head.appendChild(document.createTextNode(
        "Plan · " + count + (count === 1 ? " change " : " changes ")
      ));
      head.appendChild(mk("span", "n", "nothing sent"));
      card.appendChild(head);
      (data.plan || []).forEach(function (step) {
        var row = mk("div", "pi");
        row.appendChild(mk("span", "ic", step.ic || "+"));
        var body = mk("div");
        body.appendChild(mk("b", null, step.summary || step.op));
        if (step.detail) body.appendChild(mk("span", null, step.detail));
        row.appendChild(body);
        card.appendChild(row);
      });
      if (data.note) card.appendChild(mk("div", "note2", data.note));
      var foot = mk("div", "pf");
      var apply = mk("button", "btn sm " + (data.confirm ? "danger" : "primary"),
        data.apply_label || "Apply");
      apply.type = "button";
      apply.addEventListener("click", function () {
        applyPlan(data.plan_id, !!data.confirm, apply);
      });
      var change = mk("button", "btn sm", "Change");
      change.type = "button";
      change.addEventListener("click", function () {
        input.placeholder = "Tell me what to change, then press Enter";
        input.focus();
      });
      foot.appendChild(apply);
      foot.appendChild(change);
      card.appendChild(foot);
      log.appendChild(card);
      scrollDown();
    }

    function addResult(data) {
      var results = data.results || [];
      var card = mk("div", "plan");
      var head = mk("div", "ph");
      head.appendChild(document.createTextNode(
        "Done · " + results.length + (results.length === 1 ? " change " : " changes ")
      ));
      head.appendChild(mk("span", "n", (data.card && data.card.badge) || "done"));
      card.appendChild(head);
      var row = mk("div", "pi");
      row.appendChild(mk("span", "ic", "✓"));
      var body = mk("div");
      body.appendChild(mk("b", null, (data.card && data.card.title) || "Done"));
      if (data.card && data.card.detail) {
        body.appendChild(mk("span", null, data.card.detail));
      }
      row.appendChild(body);
      card.appendChild(row);
      results.forEach(function (result) {
        if (result.ok) return;
        card.appendChild(mk("div", "note2",
          result.message || (result.op + " could not run")));
      });
      var campaign = data.campaign || (data.card && data.card.campaign) || null;
      if (!data.undo && data.note) card.appendChild(mk("div", "note2", data.note));
      var foot = mk("div", "pf");
      if (campaign && campaign.url) {
        var open = mk("a", "btn go sm", "Open campaign");
        open.href = campaign.url;
        foot.appendChild(open);
      }
      if (data.undo) {
        var undo = mk("button", "btn sm", "Undo");
        undo.type = "button";
        undo.addEventListener("click", function () {
          undoPlan(data.plan_id, undo, card);
        });
        foot.appendChild(undo);
      }
      card.appendChild(foot);
      log.appendChild(card);
      scrollDown();
    }

    function applyPlan(planId, confirm, button) {
      if (busy) return;
      busy = true;
      var label = button.textContent;
      button.disabled = true;
      button.textContent = "Applying…";
      post("/assistant/apply", { plan_id: planId, confirm: !!confirm })
        .then(function (result) {
          var data = result.data || {};
          if (!result.ok) {
            button.disabled = false;
            button.textContent = label;
            addBubble("Assistant", data.reply || data.error ||
              "That plan could not be applied.");
            return;
          }
          addBubble("Assistant", data.message || "Done.");
          addResult(data);
        })
        .catch(function () {
          button.disabled = false;
          button.textContent = label;
          addBubble("Assistant", "The console did not answer. Nothing was changed.");
        })
        .finally(function () { busy = false; });
    }

    function undoPlan(planId, button, card) {
      if (busy) return;
      busy = true;
      button.disabled = true;
      button.textContent = "Undoing…";
      post("/assistant/undo", { plan_id: planId })
        .then(function (result) {
          var data = result.data || {};
          if (!result.ok) {
            button.disabled = false;
            button.textContent = "Undo";
            addBubble("Assistant", data.reply || data.error ||
              "That plan could not be undone.");
            return;
          }
          addBubble("Assistant", data.message || "Undone.");
          var badge = card.querySelector(".ph .n");
          if (badge) badge.textContent = "undone";
          var foot = card.querySelector(".pf");
          if (foot) {
            foot.replaceChildren();
            foot.appendChild(mk("span", "hint", "Undone."));
          }
        })
        .catch(function () {
          button.disabled = false;
          button.textContent = "Undo";
          addBubble("Assistant", "The console did not answer. Nothing was changed.");
        })
        .finally(function () { busy = false; });
    }

    function send(text) {
      var message = (text || "").trim();
      if (!message || busy) return;
      busy = true;
      input.value = "";
      input.placeholder = "Ask, or tell it what to change…";
      addBubble("You", message, true);
      post("/assistant/ask", {
        message: message,
        route: route,
        context_ids: contextIds()
      })
        .then(function (result) {
          var data = result.data || {};
          if (!result.ok) {
            addBubble("Assistant", data.reply || data.error ||
              "The assistant did not answer.");
            return;
          }
          addBubble("Assistant", data.reply || "");
          if (data.plan && data.plan.length) addPlan(data);
        })
        .catch(function () {
          addBubble("Assistant", "The console did not answer. Nothing was changed.");
        })
        .finally(function () {
          busy = false;
          input.focus();
        });
    }

    function position() {
      /* The popover sits ASSISTANT_GAP px above the button, measured from the
         button's real height rather than the mockup's fixed 86px. */
      var rect = fab.getBoundingClientRect();
      drawer.style.bottom = (window.innerHeight - rect.top + ASSISTANT_GAP) + "px";
    }

    function returnFocus() {
      var target = opener;
      if (!target || target === fab || !document.contains(target)) {
        target = document.querySelector("main.page") || document.querySelector("main");
        if (target) target.setAttribute("tabindex", "-1");
      }
      if (!target || !target.focus) return;
      try { target.focus({ preventScroll: true }); }
      catch (error) { target.focus(); }
    }

    function open() {
      if (!drawer.hidden) return;
      opener = document.activeElement;
      drawer.hidden = false;
      fab.classList.add("is-open");
      fab.setAttribute("aria-expanded", "true");
      fab.title = "Close the chat";
      fab.querySelector(".sp").textContent = "×";
      fab.querySelector(".lb").textContent = "Close";
      position();
      input.focus();
    }

    function close() {
      if (drawer.hidden) return;
      drawer.hidden = true;
      fab.classList.remove("is-open");
      fab.setAttribute("aria-expanded", "false");
      fab.title = "Ask the assistant";
      fab.querySelector(".sp").textContent = "✦";
      fab.querySelector(".lb").textContent = "Ask";
      returnFocus();
    }

    fab.addEventListener("click", function () {
      if (drawer.hidden) open(); else close();
    });
    if (closer) closer.addEventListener("click", close);
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && !drawer.hidden) close();
    });
    window.addEventListener("resize", function () {
      if (!drawer.hidden) position();
    });
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      send(input.value);
    });
    root.querySelectorAll("[data-assistant-say]").forEach(function (chip) {
      chip.addEventListener("click", function () {
        send(chip.getAttribute("data-assistant-say"));
      });
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    bindCells(document);
    bindAudience(document);
    bindPreview(document);
    bindEstimate(document);
    bindCopy(document);
    bindRuns();
    bindAssistant();
  });
})();
