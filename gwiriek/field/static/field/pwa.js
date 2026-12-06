// Field pages as a progressive web app: service worker, offline preparation and the outbox
// of inspections recorded without a connection.
//
// An inspection form is sent with fetch. Without a connection, the form data (signature and
// report included) is kept in IndexedDB and sent again when the connection comes back, on
// every field page and every minute. Each form carries a submission id, so the server
// records an inspection sent twice only once. The server keeps every rule: an inspection it
// refuses stays in the outbox with the reason, until it is discarded.
(function () {
  "use strict";

  var body = document.body;
  var texts = JSON.parse(document.getElementById("pwa-texts").textContent);
  var SCOPE = body.dataset.scope;
  var INDEX_URL = body.dataset.offlineIndex;
  var LOGIN_URL = body.dataset.login;
  var PAGES_CACHE = "gwiriek-pages";
  var RECORDED = "recorded";
  var RETRY_MS = 60000;

  function format(text, values) {
    return text.replace(/%\((\w+)\)[sd]/g, function (_m, key) {
      return values[key];
    });
  }

  // --- Service worker ---------------------------------------------------------------------

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register(body.dataset.sw, { scope: SCOPE }).catch(function () {
      // Not a secure context (plain HTTP on the network): pages work online only.
    });
  }

  // --- Outbox (IndexedDB) -------------------------------------------------------------------

  function openDb() {
    return new Promise(function (resolve, reject) {
      var request = indexedDB.open("gwiriek", 1);
      request.onupgradeneeded = function () {
        request.result.createObjectStore("outbox", { keyPath: "id" });
      };
      request.onsuccess = function () {
        resolve(request.result);
      };
      request.onerror = function () {
        reject(request.error);
      };
    });
  }

  function store(mode, action) {
    return openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction("outbox", mode);
        var result = action(tx.objectStore("outbox"));
        tx.oncomplete = function () {
          resolve(result && "result" in result ? result.result : undefined);
        };
        tx.onerror = function () {
          reject(tx.error);
        };
      });
    });
  }

  function allEntries() {
    return store("readonly", function (outbox) {
      return outbox.getAll();
    }).then(function (entries) {
      return (entries || []).sort(function (a, b) {
        return a.queuedAt.localeCompare(b.queuedAt);
      });
    });
  }

  function putEntry(entry) {
    return store("readwrite", function (outbox) {
      outbox.put(entry);
    });
  }

  function deleteEntry(id) {
    return store("readwrite", function (outbox) {
      outbox.delete(id);
    });
  }

  function formFields(form) {
    var fields = [];
    new FormData(form).forEach(function (value, name) {
      if (value instanceof File) {
        if (value.size) fields.push([name, value, value.name]);
      } else {
        fields.push([name, value]);
      }
    });
    return fields;
  }

  function toFormData(fields) {
    var data = new FormData();
    var token = csrfToken();
    fields.forEach(function (field) {
      var value = field[0] === "csrfmiddlewaretoken" && token ? token : field[1];
      if (field.length === 3) data.append(field[0], value, field[2]);
      else data.append(field[0], value);
    });
    return data;
  }

  function csrfToken() {
    var match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : "";
  }

  // --- Sending ------------------------------------------------------------------------------

  // Outcome of a POST: "recorded" (with the item URL), "login", "refused" (with the
  // server's reasons), or "unreachable".
  function send(url, data) {
    return fetch(url, { method: "POST", body: data, credentials: "same-origin" }).then(
      function (response) {
        var landed = new URL(response.url);
        if (response.redirected && landed.searchParams.has(RECORDED)) {
          return { outcome: "recorded", url: landed.pathname + landed.search };
        }
        if (landed.pathname.indexOf(LOGIN_URL) === 0 || response.status === 403) {
          return { outcome: "login" };
        }
        if (response.ok) {
          return response.text().then(function (html) {
            return { outcome: "refused", reasons: reasons(html), html: html };
          });
        }
        return { outcome: "unreachable" };
      },
      function () {
        return { outcome: "unreachable" };
      }
    );
  }

  // The server's reasons, each prefixed with the checklist point or field it is about.
  function reasons(html) {
    var page = new DOMParser().parseFromString(html, "text/html");
    var found = [];
    page.querySelectorAll(".errorlist li").forEach(function (node) {
      var text = node.textContent.trim();
      var holder = node.closest(".point, .field, fieldset");
      var label = holder && holder.querySelector(".point-label, label, legend");
      if (label) text = label.textContent.trim() + " — " + text;
      if (text && found.indexOf(text) < 0) found.push(text);
    });
    return found.join(" ; ");
  }

  // Whether the server answered the last probe; navigator.onLine only tells whether the
  // phone has a network, not whether that network reaches the server.
  var reachable = true;

  function probe() {
    return fetch(body.dataset.sw, { method: "HEAD", cache: "no-store" }).then(
      function () {
        reachable = true;
      },
      function () {
        reachable = false;
      }
    );
  }

  var flushing = false;

  function flush() {
    if (flushing) return Promise.resolve();
    flushing = true;
    return allEntries()
      .then(function (entries) {
        var pending = entries.filter(function (entry) {
          return entry.status === "pending";
        });
        return pending.reduce(function (previous, entry) {
          return previous.then(function (stop) {
            if (stop) return stop;
            return send(entry.url, toFormData(entry.fields)).then(function (result) {
              if (result.outcome === "recorded") {
                return deleteEntry(entry.id).then(function () {
                  if (location.pathname === entry.itemUrl) {
                    // The card on screen predates the inspection: show the current one.
                    location.replace(result.url);
                  } else {
                    toast(format(texts.sent, { item: entry.item }));
                  }
                });
              }
              if (result.outcome === "refused") {
                entry.status = "refused";
                entry.reasons = result.reasons || texts.refusedUnknown;
                return putEntry(entry);
              }
              return result.outcome; // "login" or "unreachable": try again later
            });
          });
        }, Promise.resolve());
      })
      .then(function (stop) {
        flushing = false;
        if (stop === "unreachable") reachable = false;
        return render(stop === "login");
      })
      .catch(function () {
        flushing = false;
      });
  }

  function queue(form) {
    var item = form.dataset.item;
    var entry = {
      id: form.elements.submission_id.value,
      url: form.action,
      itemUrl: form.dataset.itemUrl,
      item: item,
      queuedAt: new Date().toISOString(),
      status: "pending",
      fields: formFields(form),
    };
    return putEntry(entry);
  }

  // --- Inspection form ----------------------------------------------------------------------

  var form = document.getElementById("inspection-form");
  if (form) {
    form.elements.submission_id.value = newId();
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var button = form.querySelector("button[type=submit]");
      button.disabled = true;
      send(form.action, new FormData(form)).then(function (result) {
        if (result.outcome === "recorded") {
          window.location.assign(result.url);
        } else if (result.outcome === "unreachable" || result.outcome === "login") {
          queue(form).then(function () {
            var next = form.dataset.itemUrl + "?queued=1";
            window.location.assign(result.outcome === "login" ? next + "&login=1" : next);
          });
        } else {
          // Refused: let the server show the form with its errors.
          form.submit();
        }
      });
    });
  }

  function newId() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID().replace(/-/g, "");
    var bytes = new Uint8Array(16);
    crypto.getRandomValues(bytes);
    return Array.prototype.map
      .call(bytes, function (b) {
        return ("0" + b.toString(16)).slice(-2);
      })
      .join("");
  }

  // --- Status bar ---------------------------------------------------------------------------

  var bar = document.getElementById("outbox");
  var params = new URLSearchParams(location.search);

  function toast(text) {
    var node = document.createElement("p");
    node.className = "message success";
    node.textContent = text;
    bar.parentNode.insertBefore(node, bar.nextSibling);
  }

  function render(needsLogin) {
    return allEntries().then(function (entries) {
      bar.textContent = "";
      if (!reachable) addLine("message offline", texts.offline);
      var pending = entries.filter(function (e) {
        return e.status === "pending";
      });
      if (pending.length) {
        var text = format(needsLogin ? texts.pendingLogin : texts.pending, {
          count: pending.length,
        });
        if (params.has("queued") && !needsLogin) text = texts.queued + " " + text;
        var line = addLine("message pending", text);
        if (needsLogin) {
          var link = document.createElement("a");
          link.href = LOGIN_URL + "?next=" + encodeURIComponent(location.pathname);
          link.textContent = texts.login;
          line.appendChild(document.createTextNode(" "));
          line.appendChild(link);
        } else {
          addButton(line, texts.sendNow, refresh);
        }
      }
      entries
        .filter(function (e) {
          return e.status === "refused";
        })
        .forEach(function (entry) {
          var line = addLine(
            "message error",
            format(texts.refused, { item: entry.item, reasons: entry.reasons })
          );
          var link = document.createElement("a");
          link.href = entry.itemUrl;
          link.textContent = texts.openItem;
          line.appendChild(document.createTextNode(" "));
          line.appendChild(link);
          addButton(line, texts.discard, function () {
            if (window.confirm(texts.discardConfirm)) deleteEntry(entry.id).then(render);
          });
        });
    });
  }

  function addLine(className, text) {
    var node = document.createElement("p");
    node.className = className;
    node.textContent = text;
    bar.appendChild(node);
    return node;
  }

  function addButton(line, label, action) {
    var button = document.createElement("button");
    button.type = "button";
    button.className = "button small";
    button.textContent = label;
    button.addEventListener("click", action);
    line.appendChild(document.createTextNode(" "));
    line.appendChild(button);
  }

  if (params.has(RECORDED)) toast(texts.recorded);

  // --- Offline preparation ------------------------------------------------------------------

  var prepare = document.getElementById("prepare-offline");
  var prepared = document.getElementById("prepared");

  function showPrepared() {
    if (!prepared || !("caches" in window)) return;
    caches
      .match(INDEX_URL, { cacheName: PAGES_CACHE })
      .then(function (response) {
        return response ? response.json() : null;
      })
      .then(function (index) {
        prepared.textContent = index
          ? format(texts.prepared, {
              count: index.items.length,
              date: new Date(index.prepared_at).toLocaleString(),
            })
          : texts.notPrepared;
      });
  }

  if (prepare) {
    if (!("caches" in window) || !("serviceWorker" in navigator)) {
      prepare.hidden = true;
    }
    prepare.addEventListener("click", function () {
      prepare.disabled = true;
      fetch(INDEX_URL, { credentials: "same-origin" })
        .then(function (response) {
          if (!response.ok || response.redirected) throw new Error("index");
          return response.clone().json().then(function (index) {
            return caches.open(PAGES_CACHE).then(function (cache) {
              return cache.put(INDEX_URL, response).then(function () {
                return download(cache, index.pages);
              });
            });
          });
        })
        .then(function (failed) {
          prepare.disabled = false;
          showPrepared();
          if (failed) toast(format(texts.prepareFailed, { count: failed }));
        })
        .catch(function () {
          prepare.disabled = false;
          prepared.textContent = texts.prepareError;
        });
    });
    showPrepared();
  }

  function download(cache, pages) {
    var queue = pages.slice();
    var done = 0;
    var failed = 0;
    function worker() {
      var url = queue.shift();
      if (!url) return Promise.resolve();
      return fetch(url, { credentials: "same-origin" })
        .then(function (response) {
          if (response.ok && !response.redirected && response.headers.get("X-Gwiriek-Cacheable")) {
            return cache.put(new URL(url, location.href).href, response);
          }
          failed += 1;
        })
        .catch(function () {
          failed += 1;
        })
        .then(function () {
          done += 1;
          prepared.textContent = format(texts.preparing, { done: done, total: pages.length });
          return worker();
        });
    }
    return Promise.all([worker(), worker(), worker(), worker()]).then(function () {
      return failed;
    });
  }

  // --- Start --------------------------------------------------------------------------------

  function refresh() {
    return probe().then(function () {
      return reachable ? flush() : render(false);
    });
  }

  window.addEventListener("online", refresh);
  window.addEventListener("offline", refresh);
  window.setInterval(refresh, RETRY_MS);
  refresh();
})();
