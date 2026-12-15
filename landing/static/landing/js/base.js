/* =============================================================
   base.js  -  GastuApp
   Comun a la landing y a las paginas de acceso: iconos, navbar
   y scroll suave (Lenis enlazado a ScrollTrigger).
   ============================================================= */
(function () {
  'use strict';

  if (window.lucide) window.lucide.createIcons();

  var reducir = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  window.GASTU_REDUCIR_MOVIMIENTO = reducir;

  // Navbar: fondo al bajar
  var nav = document.getElementById('navbar');
  function marcarNav() {
    if (nav) nav.classList.toggle('is-scrolled', window.scrollY > 24);
  }
  marcarNav();
  window.addEventListener('scroll', marcarNav, { passive: true });

  // Scroll suave. Sin Lenis (CDN caido) o con movimiento reducido, scroll nativo.
  if (reducir || typeof window.Lenis !== 'function') return;

  var lenis = new window.Lenis({ lerp: 0.11, wheelMultiplier: 1 });
  window.gastuLenis = lenis;

  if (window.gsap && window.ScrollTrigger) {
    window.gsap.registerPlugin(window.ScrollTrigger);
    lenis.on('scroll', window.ScrollTrigger.update);
    window.gsap.ticker.add(function (tiempo) { lenis.raf(tiempo * 1000); });
    window.gsap.ticker.lagSmoothing(0);
  } else {
    var bucle = function (t) { lenis.raf(t); requestAnimationFrame(bucle); };
    requestAnimationFrame(bucle);
  }

  // Anclas internas con el mismo scroll suave (compensa la navbar fija)
  document.addEventListener('click', function (e) {
    var enlace = e.target.closest('a[href*="#"]');
    if (!enlace) return;
    var url = new URL(enlace.href, window.location.href);
    if (url.pathname !== window.location.pathname || !url.hash) return;
    var destino = document.querySelector(url.hash);
    if (!destino) return;
    e.preventDefault();
    lenis.scrollTo(destino, { offset: -72 });
    history.replaceState(null, '', url.hash);
  });
})();
