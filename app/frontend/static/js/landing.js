/* Лендинг: анимированный чат-демо, DEMO-плеер, появление блоков. Без внешних зависимостей. */
(function () {
  "use strict";

  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function runScript(container, script, opts) {
    opts = opts || {};
    let timer = null, i = 0, stopped = false;
    const max = opts.max || 6;
    function add(step) {
      let el;
      if (step.kb) {
        el = document.createElement("div");
        el.className = "kb";
        step.kb.forEach(function (t) { const s = document.createElement("span"); s.textContent = t; el.appendChild(s); });
      } else {
        el = document.createElement("div");
        el.className = "msg " + step.from;
        if (step.card) { const c = document.createElement("div"); c.className = "card-img"; el.appendChild(c); }
        el.appendChild(document.createTextNode(step.text));
      }
      container.appendChild(el);
      while (container.children.length > max) container.removeChild(container.firstChild);
    }
    function next() {
      if (stopped) return;
      if (i >= script.length) { i = 0; if (opts.onLoop) opts.onLoop(); timer = setTimeout(function () { container.innerHTML = ""; next(); }, 1800); return; }
      add(script[i]);
      if (opts.onStep) opts.onStep(i, script.length);
      i++;
      timer = setTimeout(next, script[i - 1].wait || 1300);
    }
    if (reduce) { script.forEach(add); return { stop: function () {}, start: function () {} }; }
    return {
      start: function () { stopped = false; clearTimeout(timer); next(); },
      stop: function () { stopped = true; clearTimeout(timer); },
      reset: function () { stopped = true; clearTimeout(timer); i = 0; container.innerHTML = ""; }
    };
  }

  const heroScript = [
    { from: "bot", text: "Привет! Это бот барбершопа «Борода» ✂️", wait: 1100 },
    { kb: ["🛍 Каталог", "📅 Запись", "🖼 Галерея", "📍 Контакты"], wait: 1200 },
    { from: "me", text: "📅 Запись", wait: 900 },
    { from: "bot", text: "Выберите услугу:\n• Стрижка — 1 500 ₽\n• Борода — 900 ₽", wait: 1400 },
    { from: "me", text: "Стрижка, завтра 15:00", wait: 1000 },
    { from: "bot", text: "✅ Вы записаны на завтра в 15:00. Напомним за 2 часа.", wait: 2600 }
  ];

  const heroChat = document.getElementById("hero-chat");
  if (heroChat) runScript(heroChat, heroScript, { max: 6 }).start();

  /* DEMO-плеер: собственная анимация интерфейса, не реальное видео */
  const stage = document.getElementById("demo-chat");
  const btn = document.getElementById("demo-play");
  const prog = document.getElementById("demo-progress");
  if (stage && btn && prog) {
    let playing = true;
    const player = runScript(stage, heroScript, {
      max: 5,
      onStep: function (i, n) { prog.style.width = Math.round(((i + 1) / n) * 100) + "%"; }
    });
    player.start();
    btn.addEventListener("click", function () {
      playing = !playing;
      btn.textContent = playing ? "❚❚" : "▶";
      btn.setAttribute("aria-label", playing ? "Пауза" : "Воспроизвести");
      if (playing) player.start(); else player.stop();
    });
  }

  /* появление при прокрутке */
  const els = document.querySelectorAll(".reveal");
  if ("IntersectionObserver" in window && !reduce) {
    const io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); } });
    }, { threshold: 0.12 });
    els.forEach(function (el) { io.observe(el); });
  } else {
    els.forEach(function (el) { el.classList.add("in"); });
  }
})();
