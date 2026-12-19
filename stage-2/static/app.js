/* Tablekeeper Stage 2 browser UI.
 *
 * Vanilla JavaScript, no build step and no network assets. The server is the
 * only source of truth; nothing is rendered as a success from cached data.
 */
(function () {
  "use strict";

  var TOKEN_KEY = "tablekeeper.token";
  var NAME_KEY = "tablekeeper.name";

  var state = {
    token: readStorage(TOKEN_KEY),
    displayName: readStorage(NAME_KEY),
    restaurants: [],
    searchSeq: 0,
    currentSearch: null,
    booking: null,
    confirmation: null,
    lookup: null
  };

  // ---------------------------------------------------------------- storage
  function readStorage(key) {
    try {
      return window.localStorage.getItem(key) || "";
    } catch (err) {
      return "";
    }
  }

  function writeStorage(key, value) {
    try {
      if (value) {
        window.localStorage.setItem(key, value);
      } else {
        window.localStorage.removeItem(key);
      }
    } catch (err) {
      /* storage may be unavailable; the in-memory session still works */
    }
  }

  function setSession(token, displayName) {
    state.token = token || "";
    state.displayName = displayName || "";
    writeStorage(TOKEN_KEY, state.token);
    writeStorage(NAME_KEY, state.displayName);
  }

  function clearSession() {
    setSession("", "");
  }

  function signedIn() {
    return Boolean(state.token);
  }

  // ------------------------------------------------------------------- http
  function api(method, path, options) {
    options = options || {};
    var headers = {};
    if (options.body !== undefined) {
      headers["Content-Type"] = "application/json";
    }
    if (options.token) {
      headers["Authorization"] = "Bearer " + options.token;
    }
    if (options.idempotencyKey) {
      headers["Idempotency-Key"] = options.idempotencyKey;
    }
    var init = { method: method, headers: headers, cache: "no-store" };
    if (options.body !== undefined) {
      init.body = JSON.stringify(options.body);
    }
    return fetch(path, init).then(function (response) {
      return response.text().then(function (text) {
        var data = null;
        if (text) {
          try {
            data = JSON.parse(text);
          } catch (err) {
            data = null;
          }
        }
        return { status: response.status, data: data };
      });
    }).catch(function () {
      var error = new Error("network");
      error.network = true;
      throw error;
    });
  }

  // ---------------------------------------------------------------- helpers
  function escapeHtml(value) {
    return String(value === undefined || value === null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function newKey() {
    if (window.crypto && typeof window.crypto.randomUUID === "function") {
      try {
        return window.crypto.randomUUID();
      } catch (err) {
        /* fall through */
      }
    }
    var bytes = new Uint8Array(16);
    if (window.crypto && typeof window.crypto.getRandomValues === "function") {
      window.crypto.getRandomValues(bytes);
    } else {
      for (var i = 0; i < bytes.length; i += 1) {
        bytes[i] = Math.floor(Math.random() * 256);
      }
    }
    return Array.prototype.map.call(bytes, function (byte) {
      return byte.toString(16).padStart(2, "0");
    }).join("");
  }

  function humanize(code) {
    switch (code) {
      case "table_unavailable":
        return "That table was just taken. Please choose another option.";
      case "party_exceeds_capacity":
        return "That table is too small for this party. Try a larger table or a combination.";
      case "combination_not_allowed":
        return "Those two tables cannot be combined.";
      case "outside_opening_hours":
        return "That time is outside the restaurant's opening hours.";
      case "not_on_slot_grid":
        return "Please choose one of the offered times.";
      case "invalid_local_time":
        return "That local time does not exist on this date.";
      case "validation_failed":
        return "Please check the details and try again.";
      case "unauthorized":
      case "unauthenticated":
        return "Please sign in again.";
      case "not_found":
        return "We couldn't find that reservation.";
      case "cutoff_passed":
        return "This booking is too close to its start time to change.";
      case "reservation_cancelled":
        return "This reservation is already cancelled.";
      default:
        return code ? "Something went wrong. Please try again." : null;
    }
  }

  function messageFrom(data) {
    if (data && data.error) {
      return data.error.message || humanize(data.error.code);
    }
    return null;
  }

  function addDaysIso(days) {
    var date = new Date();
    date.setDate(date.getDate() + days);
    return [
      date.getFullYear(),
      String(date.getMonth() + 1).padStart(2, "0"),
      String(date.getDate()).padStart(2, "0")
    ].join("-");
  }

  function prettyDate(dateText) {
    if (!dateText) {
      return "";
    }
    var parts = String(dateText).split("-");
    if (parts.length !== 3) {
      return dateText;
    }
    var date = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
    try {
      return date.toLocaleDateString(undefined, {
        weekday: "short", day: "numeric", month: "short"
      });
    } catch (err) {
      return dateText;
    }
  }

  function prettyLocal(value) {
    if (!value) {
      return "";
    }
    var pieces = String(value).split("T");
    if (pieces.length !== 2) {
      return value;
    }
    return prettyDate(pieces[0]) + ", " + pieces[1];
  }

  function tableLabelMap(detail) {
    var map = {};
    var tables = (detail && detail.tables) || [];
    for (var i = 0; i < tables.length; i += 1) {
      var label = tables[i].label;
      map[tables[i].id] = (label === undefined || label === null || label === "")
        ? tables[i].id : String(label);
    }
    return map;
  }

  function labelFor(detail, tableId) {
    var map = tableLabelMap(detail);
    return Object.prototype.hasOwnProperty.call(map, tableId) ? map[tableId] : tableId;
  }

  function selectionLabel(tableIds, detail) {
    var labels = tableIds.map(function (id) { return labelFor(detail, id); });
    return labels.length === 1
      ? "Table " + labels[0]
      : "Tables " + labels.join(" + ");
  }

  function pairLabel(pair, detail) {
    return selectionLabel(pair, detail);
  }

  function queryString(values) {
    return Object.keys(values).map(function (key) {
      return encodeURIComponent(key) + "=" + encodeURIComponent(values[key]);
    }).join("&");
  }

  // ---------------------------------------------------------------- routing
  function renderHeader() {
    var header = document.getElementById("site-header");
    if (!header) {
      return;
    }
    var auth = signedIn()
      ? "<span class=\"user-chip\">Signed in as <span data-testid=\"current-user\">" +
        escapeHtml(state.displayName) + "</span></span>" +
        "<button type=\"button\" class=\"btn subtle\" data-testid=\"logout-button\">Log out</button>"
      : "<a class=\"nav-link\" href=\"/login\">Log in</a>" +
        "<a class=\"btn subtle\" href=\"/signup\">Sign up</a>";
    header.innerHTML =
      "<div class=\"brand\"><a href=\"/\" aria-label=\"Tablekeeper home\">" +
      "<span class=\"brand-mark\" aria-hidden=\"true\">T</span>" +
      "<span class=\"brand-name\">Tablekeeper</span></a></div>" +
      "<nav class=\"site-nav\" aria-label=\"Main\">" +
      "<a class=\"nav-link\" href=\"/\">Find a table</a>" +
      "<a class=\"nav-link\" href=\"/lookup\">My reservation</a>" +
      auth +
      "</nav>";
    var logout = header.querySelector("[data-testid=\"logout-button\"]");
    if (logout) {
      logout.addEventListener("click", function () {
        clearSession();
        renderRoute();
      });
    }
  }

  function renderRoute() {
    renderHeader();
    var main = document.getElementById("app");
    if (!main) {
      return;
    }
    var path = window.location.pathname;
    if (path === "/signup") {
      renderAuth(main, "signup");
    } else if (path === "/login") {
      renderAuth(main, "login");
    } else if (path === "/lookup") {
      renderLookup(main);
    } else {
      renderHome(main);
    }
  }

  // ------------------------------------------------------------------- auth
  function renderAuth(main, mode) {
    var isLogin = mode === "login";
    var title = isLogin ? "Welcome back" : "Join the table";
    var intro = isLogin
      ? "Sign in to book and manage your reservations."
      : "Create an account to hold your table in a few clicks.";
    var action = isLogin ? "/auth/login" : "/auth/signup";
    var submitLabel = isLogin ? "Sign in" : "Create account";

    main.innerHTML =
      "<section class=\"card auth-card\">" +
      "<div class=\"auth-intro\">" +
      "<p class=\"eyebrow\">Your table is waiting</p>" +
      "<h1>" + escapeHtml(title) + "</h1>" +
      "<p class=\"lede\">" + escapeHtml(intro) + "</p>" +
      "</div>" +
      "<form id=\"auth-form\" novalidate>" +
      field(mode + "-email", "Email", "email", "email", "you@example.com") +
      field(mode + "-password", "Password", "password", "password", "At least 8 characters") +
      (isLogin ? "" : field("signup-display-name", "Display name", "text",
                            "name", "How we should greet you")) +
      "<div id=\"auth-error-slot\"></div>" +
      "<button class=\"btn primary wide\" type=\"submit\" data-testid=\"" + mode + "-submit\">" +
      escapeHtml(submitLabel) + "</button>" +
      "</form>" +
      "<p class=\"switch-line\">" +
      (isLogin
        ? "New here? <a href=\"/signup\">Create an account</a>."
        : "Already have an account? <a href=\"/login\">Sign in</a>.") +
      "</p>" +
      "</section>";

    var form = document.getElementById("auth-form");
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var emailInput = form.querySelector("input[data-role=\"email\"]");
      var passwordInput = form.querySelector("input[data-role=\"password\"]");
      var nameInput = form.querySelector("input[data-role=\"name\"]");
      var body = {
        email: (emailInput || {}).value || "",
        password: (passwordInput || {}).value || ""
      };
      if (!isLogin) {
        body.display_name = (nameInput || {}).value || "";
      }
      showAuthError("");
      api("POST", action, { body: body }).then(function (result) {
        if (result.status === 200 || result.status === 201) {
          setSession(result.data.token, result.data.display_name);
          window.location.assign("/");
          return;
        }
        showAuthError(messageFrom(result.data) || "We couldn't sign you in. Please try again.");
      }).catch(function () {
        showAuthError("We couldn't reach the restaurant. Please check your connection and try again.");
      });
    });
  }

  function field(testId, label, type, role, placeholder) {
    return "<label class=\"field\"><span>" + escapeHtml(label) + "</span>" +
      "<input data-testid=\"" + escapeHtml(testId) + "\" data-role=\"" + escapeHtml(role) +
      "\" type=\"" + escapeHtml(type) + "\" placeholder=\"" + escapeHtml(placeholder) +
      "\" autocomplete=\"on\" required></label>";
  }

  function showAuthError(message) {
    var slot = document.getElementById("auth-error-slot");
    if (!slot) {
      return;
    }
    slot.innerHTML = message
      ? "<div class=\"error\" data-testid=\"auth-error\">" + escapeHtml(message) + "</div>"
      : "";
  }

  // ------------------------------------------------------------------- home
  function populateRestaurants(select, selected) {
    if (!select) {
      return;
    }
    var restaurants = state.restaurants || [];
    var previous = selected || select.value || "";
    var options = restaurants.map(function (restaurant) {
      return "<option value=\"" + escapeHtml(restaurant.id) + "\">" +
        escapeHtml(restaurant.name) + "</option>";
    }).join("");
    select.innerHTML = options || "<option value=\"\">No restaurants available</option>";
    if (previous) {
      select.value = previous;
    }
  }

  function renderHome(main) {
    main.innerHTML =
      "<section class=\"hero\">" +
      "<p class=\"eyebrow\">Warm tables, easy evenings</p>" +
      "<h1>Find your table</h1>" +
      "<p class=\"lede\">Pick a restaurant, a date and your party size. We'll show every table that can seat you.</p>" +
      "</section>" +
      "<section class=\"card search-card\">" +
      "<form id=\"search-form\" class=\"search-form\" novalidate>" +
      "<label class=\"field\"><span>Restaurant</span>" +
      "<select id=\"restaurant-select\" data-testid=\"restaurant-select\"></select></label>" +
      "<label class=\"field\"><span>Date</span>" +
      "<input id=\"date-input\" data-testid=\"date-input\" type=\"date\"></label>" +
      "<label class=\"field compact\"><span>Party size</span>" +
      "<input id=\"party-size-input\" data-testid=\"party-size-input\" type=\"number\" min=\"1\" step=\"1\" value=\"2\"></label>" +
      "<button class=\"btn primary\" type=\"submit\" data-testid=\"search-button\">Search tables</button>" +
      "</form>" +
      "</section>" +
      "<section id=\"results\" class=\"results\" aria-live=\"polite\"></section>" +
      "<section id=\"booking-area\"></section>" +
      "<section id=\"confirmation-area\"></section>";

    var select = document.getElementById("restaurant-select");
    populateRestaurants(select);
    var dateInput = document.getElementById("date-input");
    if (dateInput) {
      dateInput.value = addDaysIso(7);
    }
    var form = document.getElementById("search-form");
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      doSearch();
    });

    if (state.currentSearch) {
      renderResults();
    } else {
      renderResults();
    }
    renderBookingForm();
    renderConfirmation();
  }

  function doSearch() {
    var select = document.getElementById("restaurant-select");
    var dateInput = document.getElementById("date-input");
    var partyInput = document.getElementById("party-size-input");
    var results = document.getElementById("results");
    if (!select || !dateInput || !partyInput || !results) {
      return;
    }
    var restaurantId = select.value;
    var date = dateInput.value;
    var partySize = Number(partyInput.value);
    if (!restaurantId) {
      results.innerHTML = "<p class=\"error\">Please choose a restaurant.</p>";
      return;
    }
    if (!date) {
      results.innerHTML = "<p class=\"error\">Please choose a date.</p>";
      return;
    }
    if (!Number.isInteger(partySize) || partySize < 1) {
      results.innerHTML = "<p class=\"error\">Please enter a party size of at least 1.</p>";
      return;
    }

    var seq = state.searchSeq + 1;
    state.searchSeq = seq;
    state.booking = null;
    state.confirmation = null;
    renderBookingForm();
    renderConfirmation();
    results.innerHTML = "<div class=\"loading\" data-testid=\"search-loading\">" +
      "<span class=\"spinner\" aria-hidden=\"true\"></span> Checking the tables…</div>";

    Promise.all([
      api("GET", "/availability?" + queryString({
        restaurant_id: restaurantId,
        date: date,
        party_size: partySize
      })),
      api("GET", "/restaurants/" + encodeURIComponent(restaurantId))
    ]).then(function (responses) {
      if (seq !== state.searchSeq) {
        return; /* a later search has started; drop this result */
      }
      var availability = responses[0];
      var detail = responses[1];
      if (availability.status !== 200) {
        results.innerHTML = "<p class=\"error\" data-testid=\"search-error\">" +
          escapeHtml(messageFrom(availability.data) || "We couldn't load availability.") +
          "</p>";
        return;
      }
      if (detail.status !== 200) {
        results.innerHTML = "<p class=\"error\" data-testid=\"search-error\">" +
          escapeHtml("We couldn't load this restaurant.") + "</p>";
        return;
      }
      state.currentSearch = {
        restaurantId: restaurantId,
        date: date,
        partySize: partySize,
        availability: availability.data,
        detail: detail.data
      };
      renderResults();
    }).catch(function () {
      if (seq !== state.searchSeq) {
        return;
      }
      results.innerHTML = "<p class=\"error\" data-testid=\"search-error\">" +
        "We couldn't reach the restaurant. Please check your connection and try again.</p>";
    });
  }

  function renderResults() {
    var results = document.getElementById("results");
    if (!results) {
      return;
    }
    var search = state.currentSearch;
    if (!search) {
      results.innerHTML = "<p class=\"muted\">Choose a restaurant, date and party size to see available tables.</p>";
      return;
    }
    var slots = (search.availability && search.availability.slots) || [];
    if (!slots.length) {
      results.innerHTML =
        "<div class=\"empty\" data-testid=\"no-slots\">" +
        "<h2>No tables on this day</h2>" +
        "<p>The restaurant is closed or has no bookable times for this party size. Try another date.</p>" +
        "</div>";
      return;
    }

    var detail = search.detail || {};
    var tables = detail.tables || [];
    var combinable = detail.combinable || [];
    var capById = {};
    tables.forEach(function (t) { capById[t.id] = t.capacity; });
    var shownPairs = combinable.filter(function (p) { return (capById[p[0]] || 0) + (capById[p[1]] || 0) >= search.partySize; });
    var html = "<div class=\"grid-wrap\"><table class=\"availability-grid\" data-testid=\"availability-grid\">" +
      "<thead><tr><th class=\"time-col\" scope=\"col\">Time</th>";
    tables.forEach(function (table) {
      html += "<th scope=\"col\">Table " + escapeHtml(labelFor(detail, table.id)) + "</th>";
    });
    shownPairs.forEach(function (pair) {
      html += "<th scope=\"col\">" + escapeHtml(pairLabel(pair, detail)) + "</th>";
    });
    html += "</tr></thead><tbody>";

    slots.forEach(function (slot) {
      var time = String(slot.starts_at_local || "").split("T")[1] || "";
      var availableSingles = {};
      (slot.available_table_ids || []).forEach(function (id) { availableSingles[id] = true; });
      var availablePairs = {};
      (slot.available_options || []).forEach(function (option) {
        if (option.table_ids && option.table_ids.length === 2) {
          availablePairs[option.table_ids.slice().sort().join("+")] = option.table_ids.slice();
        }
      });
      html += "<tr><th class=\"time-col\" scope=\"row\">" + escapeHtml(time) + "</th>";
      tables.forEach(function (table) {
        var available = Boolean(availableSingles[table.id]);
        var start = escapeHtml(slot.starts_at_local || "");
        html += "<td><button type=\"button\" class=\"slot " +
          (available ? "available" : "unavailable") + "\" data-testid=\"slot-" +
          escapeHtml(table.id) + "-" + escapeHtml(time) + "\" data-available=\"" +
          (available ? "true" : "false") + "\" data-table-ids=\"" +
          escapeHtml(JSON.stringify([table.id])) + "\" data-start=\"" + start + "\"" +
          (available ? "" : " aria-disabled=\"true\" tabindex=\"-1\"") + ">" +
          (available ? escapeHtml(labelFor(detail, table.id)) : "<span aria-hidden=\"true\">—</span>") +
          "</button></td>";
      });
      shownPairs.forEach(function (pair) {
        var key = pair.slice().sort().join('+');
        var available = Boolean(availablePairs[key]);
        var ids = available ? availablePairs[key] : pair.slice();
        var testid = 'slot-' + pair.join('+') + '-' + time;
        html += '<td><button type="button" class="slot ' + (available ? 'available' : 'unavailable') + ' combo"' +
          ' data-testid="' + escapeHtml(testid) + '"' +
          ' data-available="' + (available ? 'true' : 'false') + '"' +
          ' data-table-ids="' + escapeHtml(JSON.stringify(ids)) + '"' +
          ' data-start="' + escapeHtml(slot.starts_at_local || '') + '"' +
          (available ? '' : ' aria-disabled="true" tabindex="-1"') + '>' +
          (available ? escapeHtml(pairLabel(pair, detail)) : '<span aria-hidden="true">—</span>') +
          '</button></td>';
      });
      html += "</tr>";
    });
    html += "</tbody></table></div>";
    html += "<p class=\"muted hint\">Select an available table to hold it for this time.</p>";
    results.innerHTML = html;

    var buttons = results.querySelectorAll("button.slot");
    Array.prototype.forEach.call(buttons, function (button) {
      button.addEventListener("click", function () {
        openBooking(button);
      });
    });
  }

  function openBooking(button) {
    if (button.getAttribute("data-available") !== "true") {
      return;
    }
    if (!signedIn()) {
      window.location.assign("/login");
      return;
    }
    var search = state.currentSearch;
    if (!search) {
      return;
    }
    var tableIds;
    try {
      tableIds = JSON.parse(button.getAttribute("data-table-ids") || "[]");
    } catch (err) {
      return;
    }
    if (!tableIds.length) {
      return;
    }
    var booking = {
      restaurantId: search.restaurantId,
      restaurantName: (search.detail && search.detail.name) || search.restaurantId,
      detail: search.detail,
      tableIds: tableIds,
      startsAtLocal: button.getAttribute("data-start") || "",
      partySize: search.partySize,
      currentParty: String(search.partySize),
      key: newKey(),
      keySignature: null,
      error: null,
      uncertain: null,
      loading: false
    };
    booking.keySignature = signature(booking, search.partySize);
    booking.label = selectionLabel(tableIds, search.detail);
    state.booking = booking;
    state.confirmation = null;
    renderBookingForm();
    renderConfirmation();
    var form = document.querySelector("[data-testid=\"booking-form\"]");
    if (form) {
      form.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }

  function signature(booking, partySize) {
    return [booking.restaurantId, booking.tableIds.join(","),
            booking.startsAtLocal, partySize].join("|");
  }

  function renderBookingForm() {
    var area = document.getElementById("booking-area");
    if (!area) {
      return;
    }
    var booking = state.booking;
    if (!booking) {
      area.innerHTML = "";
      return;
    }
    area.innerHTML =
      "<form class=\"card booking-form\" id=\"booking-form\" data-testid=\"booking-form\" novalidate>" +
      "<h2>Hold this table</h2>" +
      "<p class=\"booking-summary\" data-testid=\"booking-summary\">" +
      escapeHtml(booking.restaurantName) + " · " + escapeHtml(booking.label) + " · " +
      escapeHtml(prettyLocal(booking.startsAtLocal)) + "</p>" +
      (booking.uncertain
        ? "<div class=\"notice uncertain\" data-testid=\"booking-uncertain\">" +
          escapeHtml(booking.uncertain) + "</div>" : "") +
      (booking.error
        ? "<div class=\"error\" data-testid=\"booking-error\">" +
          escapeHtml(booking.error) + "</div>" : "") +
      "<label class=\"field compact\"><span>Party size</span>" +
      "<input id=\"booking-party-size\" data-testid=\"booking-party-size\" type=\"number\" " +
      "min=\"1\" step=\"1\" value=\"" + escapeHtml(booking.currentParty) + "\"></label>" +
      "<button class=\"btn primary wide\" type=\"submit\" data-testid=\"booking-submit\"" +
      (booking.loading ? " disabled" : "") + ">" +
      (booking.loading ? "Confirming…" : "Confirm booking") + "</button>" +
      "</form>";

    var form = document.getElementById("booking-form");
    var input = document.getElementById("booking-party-size");
    if (input) {
      input.addEventListener("input", function () {
        booking.currentParty = input.value;
      });
    }
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      submitBooking(booking);
    });
  }

  function submitBooking(booking) {
    if (booking.loading) {
      return;
    }
    var party = Number(booking.currentParty);
    if (!Number.isInteger(party) || party < 1) {
      booking.error = "Please choose a party size of at least 1.";
      booking.uncertain = null;
      renderBookingForm();
      return;
    }
    var currentSignature = signature(booking, party);
    if (currentSignature !== booking.keySignature) {
      booking.key = newKey();
      booking.keySignature = currentSignature;
      state.confirmation = null;
      renderConfirmation();
    }
    var body = {
      restaurant_id: booking.restaurantId,
      starts_at_local: booking.startsAtLocal,
      party_size: party
    };
    if (booking.tableIds.length === 1) {
      body.table_id = booking.tableIds[0];
    } else {
      body.table_ids = booking.tableIds.slice();
    }

    booking.loading = true;
    if (!booking.error) {
      booking.uncertain = null;
    }
    renderBookingForm();

    api("POST", "/reservations", {
      body: body,
      token: state.token,
      idempotencyKey: booking.key
    }).then(function (result) {
      booking.loading = false;
      if (result.status === 200 || result.status === 201) {
        booking.error = null;
        booking.uncertain = null;
        state.confirmation = result.data;
        renderBookingForm();
        renderConfirmation();
        return;
      }
      var code = result.data && result.data.error ? result.data.error.code : null;
      booking.error = messageFrom(result.data) ||
        "That table could not be booked. Please choose another option.";
      booking.uncertain = null;
      renderBookingForm();
      if (result.status === 409 && code === "table_unavailable") {
        refreshAvailability();
      }
    }).catch(function () {
      booking.loading = false;
      booking.error = null;
      booking.uncertain = "We didn't get a response, so your booking may not have gone through. " +
        "Press confirm again and we'll check the same reservation.";
      renderBookingForm();
    });
  }

  function refreshAvailability() {
    var search = state.currentSearch;
    if (!search) {
      return;
    }
    var seq = state.searchSeq + 1;
    state.searchSeq = seq;
    api("GET", "/availability?" + queryString({
      restaurant_id: search.restaurantId,
      date: search.date,
      party_size: search.partySize
    })).then(function (result) {
      if (seq !== state.searchSeq) {
        return;
      }
      if (result.status === 200) {
        search.availability = result.data;
        renderResults();
      }
    }).catch(function () {
      /* the booking error already tells the diner what happened */
    });
  }

  function renderConfirmation() {
    var area = document.getElementById("confirmation-area");
    if (!area) {
      return;
    }
    var confirmation = state.confirmation;
    var booking = state.booking;
    if (!confirmation) {
      area.innerHTML = "";
      return;
    }
    var labels = [];
    if (booking) {
      labels = booking.tableIds.map(function (id) {
        return labelFor(booking.detail, id);
      });
    } else {
      labels = (confirmation.table_ids || []).map(function (id) { return id; });
    }
    var restaurantName = booking ? booking.restaurantName
      : (confirmation.restaurant_id || "");
    var tableText = booking ? booking.label
      : (labels.length === 1 ? "Table " + labels[0] : "Tables " + labels.join(" + "));
    var startLocal = confirmation.starts_at_local ||
      (booking ? booking.startsAtLocal : "");
    area.innerHTML =
      "<section class=\"card confirmation\" data-testid=\"confirmation\">" +
      "<p class=\"eyebrow\">Reservation confirmed</p>" +
      "<h2>You're booked</h2>" +
      "<p class=\"reference\"><span data-testid=\"confirmation-reference\">" +
      escapeHtml(confirmation.reference || "") + "</span></p>" +
      "<p data-testid=\"confirmation-details\">" +
      escapeHtml(restaurantName) + " · " + escapeHtml(tableText) + " · " +
      escapeHtml(prettyLocal(startLocal)) + "</p>" +
      "<p class=\"tables\">Tables: <span data-testid=\"confirmation-tables\">" +
      escapeHtml(labels.join(", ")) + "</span></p>" +
      "<p class=\"muted\">Keep your reference to look up or cancel this booking.</p>" +
      "</section>";
  }

  // ----------------------------------------------------------------- lookup
  function renderLookup(main) {
    main.innerHTML =
      "<section class=\"hero\">" +
      "<p class=\"eyebrow\">Manage your evening</p>" +
      "<h1>Your reservation</h1>" +
      "<p class=\"lede\">Enter the reference from your confirmation to see or cancel your booking.</p>" +
      "</section>" +
      "<section class=\"card\">" +
      "<form id=\"lookup-form\" class=\"lookup-form\" novalidate>" +
      "<label class=\"field\"><span>Booking reference</span>" +
      "<input id=\"lookup-reference-input\" data-testid=\"lookup-reference-input\" " +
      "type=\"text\" autocomplete=\"off\" placeholder=\"e.g. K3P7QW\"></label>" +
      "<button class=\"btn primary\" type=\"submit\" data-testid=\"lookup-submit\">Find booking</button>" +
      "</form>" +
      "<div id=\"lookup-error-slot\" aria-live=\"polite\"></div>" +
      "</section>" +
      "<section id=\"lookup-detail\" class=\"results\"></section>";

    var form = document.getElementById("lookup-form");
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      lookupReservation();
    });
    if (state.lookup) {
      renderLookupDetail();
    }
  }

  function lookupReservation() {
    var input = document.getElementById("lookup-reference-input");
    var detail = document.getElementById("lookup-detail");
    var reference = input ? input.value.trim() : "";
    if (!reference) {
      showLookupError("Please enter a booking reference.");
      if (detail) {
        detail.innerHTML = "";
      }
      return;
    }
    if (!signedIn()) {
      showLookupError("Please sign in to look up your reservation.");
      if (detail) {
        detail.innerHTML = "";
      }
      return;
    }
    showLookupError("");
    if (detail) {
      detail.innerHTML = "<div class=\"loading\"><span class=\"spinner\" aria-hidden=\"true\"></span> Looking up your reservation…</div>";
    }
    api("GET", "/reservations/" + encodeURIComponent(reference), { token: state.token })
      .then(function (result) {
        if (result.status !== 200) {
          state.lookup = null;
          if (detail) {
            detail.innerHTML = "";
          }
          showLookupError(messageFrom(result.data) || "We couldn't find that reference.");
          return;
        }
        var reservation = result.data;
        return api("GET", "/restaurants/" + encodeURIComponent(reservation.restaurant_id))
          .then(function (restaurant) {
            state.lookup = {
              reservation: reservation,
              detail: restaurant.status === 200 ? restaurant.data : null
            };
            renderLookupDetail();
          });
      })
      .catch(function () {
        state.lookup = null;
        if (detail) {
          detail.innerHTML = "";
        }
        showLookupError("We couldn't reach the restaurant. Please check your connection and try again.");
      });
  }

  function renderLookupDetail() {
    var detailArea = document.getElementById("lookup-detail");
    if (!detailArea || !state.lookup) {
      return;
    }
    var reservation = state.lookup.reservation;
    var detail = state.lookup.detail;
    var tableIds = reservation.table_ids || (reservation.table_id ? [reservation.table_id] : []);
    var labels = tableIds.map(function (id) { return labelFor(detail, id); });
    var restaurantName = detail && detail.name ? detail.name : reservation.restaurant_id;
    var cancelButton = reservation.status === "confirmed"
      ? "<button type=\"button\" class=\"btn danger\" data-testid=\"reservation-cancel-button\">Cancel booking</button>"
      : "";
    detailArea.innerHTML =
      "<section class=\"card reservation-detail\" data-testid=\"reservation-detail\">" +
      "<div class=\"status-row\"><span class=\"badge " + escapeHtml(reservation.status) + "\">" +
      "<span data-testid=\"reservation-status\">" + escapeHtml(reservation.status) + "</span></span></div>" +
      "<h2>" + escapeHtml(restaurantName) + "</h2>" +
      "<p class=\"when\">" + escapeHtml(prettyLocal(reservation.starts_at_local)) + "</p>" +
      "<p>Table: <span data-testid=\"reservation-tables\">" + escapeHtml(labels.join(", ")) + "</span></p>" +
      "<p>Party of " + escapeHtml(String(reservation.party_size)) + "</p>" +
      "<p class=\"muted\">Reference " + escapeHtml(reservation.reference) + "</p>" +
      cancelButton +
      "</section>";
    var button = document.querySelector("[data-testid=\"reservation-cancel-button\"]");
    if (button) {
      button.addEventListener("click", cancelLookup);
    }
  }

  function cancelLookup() {
    if (!state.lookup) {
      return;
    }
    var reservation = state.lookup.reservation;
    var button = document.querySelector("[data-testid=\"reservation-cancel-button\"]");
    if (button) {
      button.disabled = true;
      button.textContent = "Cancelling…";
    }
    api("POST", "/reservations/" + encodeURIComponent(reservation.reference) + "/cancel",
        { token: state.token })
      .then(function (result) {
        if (result.status === 200) {
          showLookupError("");
          state.lookup.reservation = result.data;
          renderLookupDetail();
          return;
        }
        showLookupError(messageFrom(result.data) || "We couldn't cancel this reservation.");
        renderLookupDetail();
      })
      .catch(function () {
        showLookupError("We couldn't reach the restaurant. Please try again.");
        renderLookupDetail();
      });
  }

  function showLookupError(message) {
    var slot = document.getElementById("lookup-error-slot");
    if (!slot) {
      return;
    }
    slot.innerHTML = message
      ? "<div class=\"error\" data-testid=\"reservation-error\">" + escapeHtml(message) + "</div>"
      : "";
  }

  // ------------------------------------------------------------------- boot
  function loadRestaurants() {
    return api("GET", "/restaurants").then(function (result) {
      if (result.status === 200 && result.data) {
        state.restaurants = result.data.restaurants || [];
      }
    }).catch(function () {
      state.restaurants = [];
    });
  }

  function init() {
    renderRoute();
    loadRestaurants().then(function () {
      var select = document.getElementById("restaurant-select");
      if (select) {
        populateRestaurants(select);
      }
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
