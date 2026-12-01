/* Telegram Mini App: каталог, запись, заказ, мои записи. Весь пользовательский текст выводится через textContent. */
(function () {
  "use strict";
  var tg = window.Telegram && window.Telegram.WebApp;
  if (tg) { try { tg.ready(); tg.expand(); } catch (e) {} }
  var BOT = document.body.dataset.bot, API = "/miniapp/" + BOT + "/api";
  var initData = tg && tg.initData ? tg.initData : "";
  var $ = function (s) { return document.querySelector(s); };
  var view = $("#view"), sheet = $("#sheet"), sbody = $("#sheet-body");
  var state = { data: null, tab: "catalog", cat: 0 };

  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function clear(n) { while (n.firstChild) n.removeChild(n.firstChild); return n; }
  function toast(msg) { var t = $("#toast"); t.textContent = msg; t.hidden = false; clearTimeout(toast._t); toast._t = setTimeout(function () { t.hidden = true; }, 2800); }
  function haptic(kind) { try { tg.HapticFeedback.notificationOccurred(kind); } catch (e) {} }

  function api(path, body) {
    var opts = body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(Object.assign({ init_data: initData }, body)) } : {};
    return fetch(API + path, opts).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (!r.ok) { var m = typeof j.detail === "string" ? j.detail : (r.status === 422 ? "Проверьте введённые данные" : "Ошибка. Попробуйте ещё раз."); throw new Error(m); }
        return j;
      });
    });
  }
  function needTg() { if (!initData) { toast("Откройте приложение из Telegram"); return true; } return false; }

  /* ---------- листы (всплывающие окна) ---------- */
  function openSheet(build) { clear(sbody); build(sbody); sheet.hidden = false; }
  function closeSheet() { sheet.hidden = true; }
  sheet.addEventListener("click", function (e) { if (e.target.hasAttribute("data-close")) closeSheet(); });

  function phoneField(root, saved) {
    var f = el("label", "field", "Телефон для связи"), i = el("input"); i.type = "tel"; i.autocomplete = "tel";
    i.placeholder = "+7 999 123-45-67"; i.value = saved || localStorage.getItem("bp_phone") || ""; f.appendChild(i); root.appendChild(f); return i;
  }

  function bookFlow(item) {
    if (needTg()) return;
    openSheet(function (b) {
      b.appendChild(el("h2", "", item.title)); b.appendChild(el("p", "sub", item.price + (item.duration ? " · " + item.duration + " мин" : "")));
      var step = el("div"); b.appendChild(step);
      function chooseDay() {
        clear(step); step.appendChild(el("p", "sub", "Выберите день"));
        api("/days").then(function (days) {
          if (!days.length) { step.appendChild(el("div", "empty", "Свободных мест на ближайшие дни нет")); return; }
          var g = el("div", "grid d");
          days.forEach(function (d) { var c = el("button", "cell", d.weekday); c.appendChild(el("small", "", d.label)); c.onclick = function () { chooseTime(d); }; g.appendChild(c); });
          step.appendChild(g);
        }).catch(function (e) { step.appendChild(el("div", "empty", e.message)); });
      }
      function chooseTime(d) {
        clear(step); step.appendChild(el("p", "sub", d.weekday + " " + d.label + " — выберите время"));
        api("/slots?day=" + d.day).then(function (slots) {
          if (!slots.length) { step.appendChild(el("div", "empty", "На этот день мест нет")); }
          var g = el("div", "grid");
          slots.forEach(function (s) { var c = el("button", "cell", s.label); c.onclick = function () { confirmStep(d, s); }; g.appendChild(c); });
          step.appendChild(g); var back = el("button", "btn ghost full", "← Другой день"); back.onclick = chooseDay; step.appendChild(back);
        }).catch(function (e) { step.appendChild(el("div", "empty", e.message)); });
      }
      function confirmStep(d, s) {
        clear(step);
        var sum = el("div", "sum");
        [["Услуга", item.title], ["Когда", d.weekday + " " + d.label + ", " + s.label], ["Цена", item.price]].forEach(function (r) { var row = el("div"); row.appendChild(el("span", "", r[0])); row.appendChild(el("b", "", r[1])); sum.appendChild(row); });
        step.appendChild(sum);
        var phone = phoneField(step), go = el("button", "btn full", "Записаться");
        go.onclick = function () {
          go.disabled = true;
          api("/book", { item_id: item.id, ts: s.ts, phone: phone.value }).then(function (r) {
            localStorage.setItem("bp_phone", phone.value); haptic("success");
            clear(step); var ok = el("div", "ok"); ok.appendChild(el("div", "big", "✅")); ok.appendChild(el("h2", "", "Вы записаны!")); ok.appendChild(el("p", "sub", r.when + " — мы напомним за 2 часа"));
            var done = el("button", "btn full", "Готово"); done.onclick = function () { closeSheet(); setTab("my"); }; ok.appendChild(done); step.appendChild(ok);
          }).catch(function (e) { go.disabled = false; haptic("error"); toast(e.message); });
        };
        step.appendChild(go);
      }
      chooseDay();
    });
  }

  function orderFlow(item) {
    if (needTg()) return;
    openSheet(function (b) {
      var qty = 1;
      b.appendChild(el("h2", "", item.title)); b.appendChild(el("p", "sub", item.price));
      var q = el("div", "qty"), minus = el("button", "", "−"), num = el("b", "", "1"), plus = el("button", "", "+");
      minus.onclick = function () { if (qty > 1) num.textContent = --qty; }; plus.onclick = function () { if (qty < 5) num.textContent = ++qty; };
      q.appendChild(minus); q.appendChild(num); q.appendChild(plus); b.appendChild(q);
      var phone = phoneField(b), go = el("button", "btn full", "Заказать");
      go.onclick = function () {
        go.disabled = true;
        api("/order", { item_id: item.id, qty: qty, phone: phone.value }).then(function (r) {
          localStorage.setItem("bp_phone", phone.value); haptic("success"); clear(b);
          var ok = el("div", "ok"); ok.appendChild(el("div", "big", "✅")); ok.appendChild(el("h2", "", "Заказ №" + r.order_id + " оформлен")); ok.appendChild(el("p", "sub", "Итого: " + r.total + ". Мы свяжемся с вами."));
          var done = el("button", "btn full", "Готово"); done.onclick = closeSheet; ok.appendChild(done); b.appendChild(ok);
        }).catch(function (e) { go.disabled = false; haptic("error"); toast(e.message); });
      };
      b.appendChild(go);
    });
  }

  /* ---------- вкладки ---------- */
  function itemCard(it) {
    var c = el("article", "item"), ph = el("div", "ph"), img = it.media.filter(function (m) { return m.kind === "image"; })[0], vid = it.media.filter(function (m) { return m.kind === "video"; })[0];
    if (img) { var im = el("img"); im.src = img.url; im.alt = it.title; im.loading = "lazy"; ph.appendChild(im); if (it.media.length > 1) ph.appendChild(el("span", "n", "+" + (it.media.length - 1))); }
    else if (vid) { var v = el("video"); v.src = vid.url + "#t=0.1"; v.controls = true; v.playsInline = true; v.preload = "metadata"; ph.appendChild(v); }
    else ph.textContent = it.kind === "service" ? "📅" : "🛍";
    c.appendChild(ph);
    var b = el("div", "b"); b.appendChild(el("h3", "", it.title)); if (it.description) b.appendChild(el("p", "", it.description));
    var row = el("div", "row"), pr = el("span", "price", it.price); if (it.duration) pr.appendChild(el("span", "dur", it.duration + " мин")); row.appendChild(pr);
    var btn = el("button", "btn", it.kind === "service" ? "Записаться" : "Заказать"); btn.onclick = function () { it.kind === "service" ? bookFlow(it) : orderFlow(it); };
    row.appendChild(btn); b.appendChild(row); c.appendChild(b); return c;
  }

  function renderCatalog() {
    clear(view); var d = state.data;
    if (d.categories.length) {
      var cats = el("div", "cats"); [{ id: 0, title: "Все" }].concat(d.categories).forEach(function (c) {
        var ch = el("button", "chip" + (state.cat === c.id ? " on" : ""), c.title); ch.onclick = function () { state.cat = c.id; renderCatalog(); }; cats.appendChild(ch);
      }); view.appendChild(cats);
    }
    var items = d.items.filter(function (i) { return !state.cat || i.category_id === state.cat; });
    if (!items.length) view.appendChild(el("div", "empty", "Здесь пока ничего нет"));
    items.forEach(function (i) { view.appendChild(itemCard(i)); });
    if (d.gallery.length && !state.cat) {
      view.appendChild(el("h3", "", "Галерея")); var g = el("div", "gal");
      d.gallery.forEach(function (m) { var im = el("img"); im.src = m.url; im.alt = ""; im.loading = "lazy"; g.appendChild(im); }); view.appendChild(g);
    }
  }

  function renderBook() {
    clear(view); var s = state.data.items.filter(function (i) { return i.kind === "service"; });
    view.appendChild(el("p", "sub", "Выберите услугу")); if (!s.length) view.appendChild(el("div", "empty", "Онлайн-запись пока недоступна"));
    s.forEach(function (i) { view.appendChild(itemCard(i)); });
  }

  function renderMy() {
    clear(view);
    if (!initData) { view.appendChild(el("div", "empty", "Откройте приложение из Telegram, чтобы увидеть свои записи")); return; }
    view.appendChild(el("div", "empty", "Загрузка…"));
    api("/my", {}).then(function (r) {
      clear(view); if (!r.bookings.length) view.appendChild(el("div", "empty", "Предстоящих записей нет"));
      r.bookings.forEach(function (b) {
        var c = el("div", "bk"), t = el("div", "t", b.title); t.appendChild(el("span", "pill", b.status === "confirmed" ? "подтверждена" : "ожидает"));
        c.appendChild(t); c.appendChild(el("div", "w", b.when));
        var x = el("button", "btn ghost", "Отменить запись");
        x.onclick = function () { if (!confirm("Отменить запись?")) return; api("/cancel", { booking_id: b.id }).then(function () { toast("Запись отменена"); renderMy(); }).catch(function (e) { toast(e.message); }); };
        c.appendChild(x); view.appendChild(c);
      });
    }).catch(function (e) { clear(view); view.appendChild(el("div", "empty", e.message)); });
  }

  function renderInfo() {
    clear(view); var b = state.data.bot, box = el("div", "info");
    [["О компании", b.description], ["Телефон", b.phone], ["Адрес", b.address], ["Часы работы", b.hours]].forEach(function (r) {
      var d = el("div"); d.appendChild(el("small", "", r[0])); d.appendChild(el("span", "", r[1] || "не указано")); box.appendChild(d);
    }); view.appendChild(box);
  }

  function setTab(t) {
    state.tab = t; document.querySelectorAll(".tabs button").forEach(function (b) { b.classList.toggle("on", b.dataset.tab === t); });
    if (t === "my") renderMy(); else if (!state.data) return; else if (t === "catalog") renderCatalog(); else if (t === "book") renderBook(); else renderInfo();
    window.scrollTo(0, 0);
  }
  document.querySelectorAll(".tabs button").forEach(function (b) { b.addEventListener("click", function () { setTab(b.dataset.tab); }); });

  if (!initData) $("#notice").hidden = false;
  api("/catalog").then(function (d) {
    state.data = d; $("#title").textContent = d.bot.title; $("#welcome").textContent = d.bot.welcome; document.title = d.bot.title; setTab("catalog");
  }).catch(function (e) { clear(view); view.appendChild(el("div", "empty", e.message)); });
})();
