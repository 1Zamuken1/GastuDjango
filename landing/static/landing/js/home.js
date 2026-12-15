/* =============================================================
   home.js  -  GastuApp
   Landing: entrada del hero (la tirilla se imprime) y la historia
   "Un mes con Gastu", que se recorre fotograma a fotograma con el
   scroll en escritorio. En movil o con movimiento reducido todo se
   muestra apilado y sin animaciones forzadas.
   ============================================================= */
(function () {
  'use strict';

  var gsap = window.gsap;
  var ScrollTrigger = window.ScrollTrigger;
  if (!gsap || !ScrollTrigger || window.GASTU_REDUCIR_MOVIMIENTO) return;
  gsap.registerPlugin(ScrollTrigger);

  var pesos = new Intl.NumberFormat('es-CO');

  /* ── Hero: una sola secuencia al cargar ─────────────────── */
  (function hero() {
    var lineas = gsap.utils.toArray('[data-hero]');
    var filas = gsap.utils.toArray('#tirilla .tirilla__row');
    var total = document.getElementById('tirilla-total');
    var valorFinal = total ? Number(total.dataset.total) : 0;
    var contador = { v: 0 };

    var tl = gsap.timeline({ defaults: { ease: 'power3.out' } });
    tl.from(lineas, { y: 28, autoAlpha: 0, duration: 0.7, stagger: 0.08 })
      .from('#tirilla', { yPercent: -18, autoAlpha: 0, rotate: -2, duration: 0.8 }, 0.15)
      .from(filas, { autoAlpha: 0, x: -10, duration: 0.25, stagger: 0.09 }, 0.5)
      .to(contador, {
        v: valorFinal,
        duration: 0.7,
        ease: 'power2.out',
        onUpdate: function () { if (total) total.textContent = '$' + pesos.format(Math.round(contador.v)); }
      }, '-=0.2')
      .from('.tirilla__stamp', { scale: 1.8, autoAlpha: 0, duration: 0.35, ease: 'back.out(2)' }, '-=0.15')
      .from('#hero-owl', { y: 60, autoAlpha: 0, duration: 0.8, ease: 'back.out(1.4)' }, 0.35);
  })();

  /* ── Animaciones internas de cada fotograma ─────────────── */
  function interior(capitulo, tl, posicion) {
    var aparece = capitulo.querySelectorAll('[data-aparece]');
    var barras = capitulo.querySelectorAll('.f-fill');
    var anillo = capitulo.querySelector('#anillo');
    var etiqueta = capitulo.querySelector('#anillo-label');
    var monto = capitulo.querySelector('[data-cuenta]');

    if (barras.length) {
      tl.from(barras, { scaleX: 0, duration: 0.6, stagger: 0.08, ease: 'power2.out' }, posicion);
    }
    if (anillo) {
      var circ = 326.7;
      var meta = { p: 0 };
      tl.fromTo(anillo, { attr: { 'stroke-dashoffset': circ } },
        { attr: { 'stroke-dashoffset': 117.6 }, duration: 0.8, ease: 'power2.out' }, posicion);
      tl.to(meta, {
        p: 64, duration: 0.8, ease: 'power2.out',
        onUpdate: function () { etiqueta.textContent = Math.round(meta.p) + '%'; }
      }, posicion);
    }
    if (monto) {
      var cuenta = { v: 0 };
      var fin = Number(monto.dataset.cuenta);
      tl.to(cuenta, {
        v: fin, duration: 0.5, ease: 'power1.out',
        onUpdate: function () { monto.textContent = '$' + pesos.format(Math.round(cuenta.v)); }
      }, posicion);
    }
    if (aparece.length) {
      tl.from(aparece, { autoAlpha: 0, y: 14, duration: 0.35, stagger: 0.14 }, posicion + 0.15);
    }
  }

  /* ── Historia: escritorio con scroll fijado ─────────────── */
  var historia = document.querySelector('.story');
  if (!historia) return;
  var capitulos = gsap.utils.toArray('.story .chapter');
  var rail = gsap.utils.toArray('.story__rail li');
  var relleno = document.querySelector('.story__rail-fill');

  var mm = gsap.matchMedia();

  mm.add('(min-width: 960px) and (min-height: 640px)', function () {
    historia.classList.add('story--scroll');

    var tl = gsap.timeline({ defaults: { ease: 'power2.inOut' } });
    var marcas = [];

    capitulos.forEach(function (cap, i) {
      var inicio = i === 0 ? 0 : tl.duration();
      if (i > 0) {
        var anterior = capitulos[i - 1];
        tl.to(anterior, { autoAlpha: 0, y: -40, duration: 0.5 }, inicio);
        tl.fromTo(cap, { autoAlpha: 0, y: 50 }, { autoAlpha: 1, y: 0, duration: 0.5 }, inicio + 0.2);
        inicio += 0.45;
      }
      interior(cap, tl, inicio);
      // Pausa en el fotograma para leerlo con calma
      var pausa = tl.duration() + 0.1;
      tl.addLabel('cap' + i, pausa);
      marcas.push(pausa);
      tl.to({}, { duration: 0.6 });
    });

    var duracion = tl.duration();
    var actual = -1;

    function marcar(progreso) {
      var t = progreso * duracion;
      var indice = 0;
      for (var i = 0; i < marcas.length; i++) {
        if (t >= marcas[i] - 0.6) indice = i;
      }
      if (relleno) relleno.style.transform = 'scaleY(' + progreso + ')';
      if (indice === actual) return;
      actual = indice;
      rail.forEach(function (li, j) { li.classList.toggle('is-active', j === indice); });
      historia.style.setProperty('--tinte', capitulos[indice].dataset.tinte);
    }

    ScrollTrigger.create({
      trigger: historia,
      start: 'top top',
      end: function () { return '+=' + window.innerHeight * (capitulos.length + 0.5); },
      pin: true,
      scrub: 0.6,
      animation: tl,
      onUpdate: function (self) { marcar(self.progress); }
    });
    marcar(0);

    return function () {
      historia.classList.remove('story--scroll');
      historia.style.removeProperty('--tinte');
      gsap.set(capitulos, { clearProps: 'all' });
    };
  });

  /* ── Movil: cada capitulo se anima al entrar ─────────────── */
  mm.add('(max-width: 959px), (max-height: 639px)', function () {
    capitulos.forEach(function (cap) {
      var tl = gsap.timeline({
        scrollTrigger: { trigger: cap.querySelector('.frame'), start: 'top 80%', once: true }
      });
      interior(cap, tl, 0);
    });
  });
})();
