/* Scroll-driven hero: one sticky section, one progress value (0 to 1), one render function.
   0-.2 phone rises and settles · .2-.45 shopper types · .45-.7 reply + store card · .7-1 stock ticks 3 to 2, caption fades in. */
(function () {
  var section = document.getElementById("hero-scroll");
  var phone = document.getElementById("hero-phone");
  var caption = document.getElementById("hero-caption");
  if (!section || !phone) return;

  var typed = phone.querySelector(".typed");
  var rest = phone.querySelector(".rest");
  var user = phone.querySelector(".msg-user");
  var reply = phone.querySelector(".msg-ai");
  var card = phone.querySelector(".store-card");
  var badge = phone.querySelector(".badge");
  var count = phone.querySelector(".count");
  var sold = phone.querySelector(".sold-note");
  var FULL = typed.textContent;

  var clamp = function (v) { return Math.min(1, Math.max(0, v)); };
  var seg = function (p, a, b) { return clamp((p - a) / (b - a)); };
  var easeOut = function (t) { return 1 - Math.pow(1 - t, 3); };

  var lastCount = 3;
  function render(p) {
    // phone rises, scales up and untilts
    var t = easeOut(seg(p, 0, 0.2));
    var rise = (1 - t) * 18;      // vh
    var scale = 0.86 + 0.14 * t;
    phone.style.transform = "perspective(1400px) translateY(" + rise + "vh) scale(" + scale + ") rotateX(" + ((1 - t) * 14) + "deg) rotateZ(" + ((1 - t) * -3) + "deg)";
    phone.style.opacity = 0.35 + 0.65 * seg(p, 0, 0.12);

    // shopper message types in
    var k = seg(p, 0.2, 0.45);
    var n = Math.round(FULL.length * k);
    typed.textContent = FULL.slice(0, n);
    rest.textContent = FULL.slice(n);
    user.style.opacity = k > 0 ? 1 : 0;

    // AI reply
    var r = easeOut(seg(p, 0.45, 0.53));
    reply.style.opacity = r;
    reply.style.transform = "translateY(" + (1 - r) * 10 + "px)";

    // store card slides in
    var c = easeOut(seg(p, 0.55, 0.7));
    card.style.opacity = c;
    card.style.transform = "translateY(" + (1 - c) * 36 + "px)";

    // stock ticks 3 -> 2
    var now = p >= 0.76 ? 2 : 3;
    if (now !== lastCount) {
      count.textContent = now;
      badge.classList.remove("tick");
      if (now === 2) { void badge.offsetWidth; badge.classList.add("tick"); }
      lastCount = now;
    }
    sold.style.opacity = seg(p, 0.77, 0.83);
    caption.style.opacity = easeOut(seg(p, 0.8, 0.95));
  }

  var reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
  function showFinal() {
    ["transform", "opacity"].forEach(function (prop) {
      [phone, user, reply, card, sold, caption].forEach(function (el) { el.style[prop] = ""; });
    });
    typed.textContent = FULL; rest.textContent = "";
    count.textContent = 2; badge.classList.remove("tick");
  }

  var queued = false;
  function progress() {
    var r = section.getBoundingClientRect();
    var range = section.offsetHeight - window.innerHeight;
    return range > 0 ? clamp(-r.top / range) : 1;
  }
  function onScroll() {
    if (queued) return;
    queued = true;
    requestAnimationFrame(function () { queued = false; render(progress()); });
  }

  function start() {
    if (reduce.matches) { window.removeEventListener("scroll", onScroll); window.removeEventListener("resize", onScroll); showFinal(); return; }
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    render(progress());
  }
  if (reduce.addEventListener) reduce.addEventListener("change", start);
  start();
})();
