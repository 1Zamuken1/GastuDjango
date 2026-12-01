document.addEventListener('DOMContentLoaded', () => {
  const raiz = document.getElementById('ia-root');
  if (!raiz) return;

  /* -- Helpers -------------------------------------------------- */
  function getCsrf() {
    return document.querySelector('meta[name="csrf-token"]')?.content
      || document.cookie.split(';').find(c => c.trim().startsWith('csrftoken='))?.split('=')[1] || '';
  }

  async function post(url, cuerpo) {
    const esJson = !(cuerpo instanceof FormData);
    const opciones = {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'X-CSRFToken': getCsrf() },
    };
    if (esJson) {
      opciones.headers['Content-Type'] = 'application/json';
      opciones.body = JSON.stringify(cuerpo || {});
    } else {
      opciones.body = cuerpo;
    }
    const resp = await fetch(url, opciones);
    try {
      return await resp.json();
    } catch (e) {
      return { ok: false, errors: { _: 'Respuesta inesperada del servidor.' } };
    }
  }

  function ok(msg) { window.GastuAlerts.toastSuccess(msg); }
  function fallo(msg) { window.GastuAlerts.toastError(msg); }
  function abrir(id) { document.getElementById(id)?.classList.add('open'); }
  function cerrar(id) { document.getElementById(id)?.classList.remove('open'); }

  function textoErrores(res) {
    return Object.values(res.errors || {}).join(' ') || res.msg || 'No se pudo completar la acción.';
  }

  function recargar() { setTimeout(() => location.reload(), 700); }

  document.querySelectorAll('.js-close-modal').forEach(btn => {
    btn.addEventListener('click', () => cerrar(btn.dataset.modal));
  });
  document.querySelectorAll('.modal-overlay').forEach(m => {
    m.addEventListener('click', e => { if (e.target === m) m.classList.remove('open'); });
  });

  /* -- Proveedores ---------------------------------------------- */
  document.querySelectorAll('.js-toggle-proveedor').forEach(chk => {
    chk.addEventListener('change', async () => {
      const activar = chk.checked;
      const nombre = chk.dataset.nombre;
      const confirmado = await window.GastuAlerts.confirmar(
        activar ? 'Activar proveedor' : 'Desactivar proveedor',
        activar ? `Se usará ${nombre} en las cadenas de modelos.` : `Se dejará de usar ${nombre} en todos los modos.`,
        activar ? 'Sí, activar' : 'Sí, desactivar',
      );
      if (!confirmado) { chk.checked = !activar; return; }
      const res = await post(`/admin-panel/ia/proveedores/${chk.dataset.id}/toggle/`);
      if (res.ok) { ok(res.activo ? 'Proveedor activado.' : 'Proveedor desactivado.'); recargar(); }
      else { chk.checked = !activar; fallo(textoErrores(res)); }
    });
  });

  document.querySelectorAll('.js-probar-proveedor').forEach(btn => {
    btn.addEventListener('click', async () => {
      btn.disabled = true;
      try {
        const res = await post(`/admin-panel/ia/proveedores/${btn.dataset.id}/probar/`);
        if (res.ok) ok(`${btn.dataset.nombre}: ${res.detalle}`);
        else fallo(`${btn.dataset.nombre}: ${res.detalle || textoErrores(res)}`);
      } finally {
        btn.disabled = false;
      }
    });
  });

  /* -- Modelos -------------------------------------------------- */
  function datosModelo(origen, activo) {
    const fd = new FormData();
    fd.append('nombre_visible', origen.dataset.nombre);
    fd.append('palabra_clave', origen.dataset.clave);
    fd.append('max_tokens_salida', origen.dataset.max);
    fd.append('opciones_extra', origen.dataset.opciones);
    if (activo) fd.append('activo', 'on');
    return fd;
  }

  document.querySelectorAll('.js-toggle-modelo').forEach(chk => {
    chk.addEventListener('change', async () => {
      const activar = chk.checked;
      const res = await post(`/admin-panel/ia/modelos/${chk.dataset.id}/editar/`, datosModelo(chk, activar));
      if (res.ok) { ok(activar ? 'Modelo activado.' : 'Modelo desactivado.'); recargar(); }
      else { chk.checked = !activar; fallo(textoErrores(res)); }
    });
  });

  document.querySelectorAll('.js-editar-modelo').forEach(btn => {
    btn.addEventListener('click', () => {
      document.getElementById('editar-modelo-id').value = btn.dataset.id;
      document.getElementById('editar-modelo-nombre').value = btn.dataset.nombre;
      document.getElementById('editar-modelo-clave').value = btn.dataset.clave;
      document.getElementById('editar-modelo-max').value = btn.dataset.max;
      document.getElementById('editar-modelo-opciones').value = btn.dataset.opciones;
      document.getElementById('editar-modelo-activo').checked = btn.dataset.activo === '1';
      document.getElementById('msg-editar-modelo').textContent = '';
      abrir('modal-editar-modelo');
    });
  });

  document.getElementById('form-editar-modelo')?.addEventListener('submit', async function (e) {
    e.preventDefault();
    const id = document.getElementById('editar-modelo-id').value;
    const res = await post(`/admin-panel/ia/modelos/${id}/editar/`, new FormData(this));
    const msg = document.getElementById('msg-editar-modelo');
    if (res.ok) { ok(res.msg); cerrar('modal-editar-modelo'); recargar(); }
    else { msg.style.color = '#ef4444'; msg.textContent = textoErrores(res); }
  });

  document.getElementById('btn-nuevo-modelo')?.addEventListener('click', () => {
    document.getElementById('form-crear-modelo')?.reset();
    document.getElementById('msg-crear-modelo').textContent = '';
    abrir('modal-crear-modelo');
  });

  document.getElementById('form-crear-modelo')?.addEventListener('submit', async function (e) {
    e.preventDefault();
    const res = await post(raiz.dataset.urlCrearModelo, new FormData(this));
    const msg = document.getElementById('msg-crear-modelo');
    if (res.ok) { ok(res.msg); cerrar('modal-crear-modelo'); recargar(); }
    else { msg.style.color = '#ef4444'; msg.textContent = textoErrores(res); }
  });

  /* -- Orden ---------------------------------------------------- */
  async function guardarOrden(tabla) {
    const ids = [...tabla.querySelectorAll('tbody tr[data-id]')].map(tr => Number(tr.dataset.id));
    const res = await post(raiz.dataset.urlOrden, { modo: tabla.dataset.modo, ids });
    if (res.ok) ok('Orden guardado.');
    else { fallo(textoErrores(res)); recargar(); }
  }

  document.querySelectorAll('.js-subir, .js-bajar').forEach(btn => {
    btn.addEventListener('click', async () => {
      const fila = btn.closest('tr');
      const sube = btn.classList.contains('js-subir');
      const vecina = sube ? fila.previousElementSibling : fila.nextElementSibling;
      if (!vecina || !vecina.dataset.id) return;
      if (sube) vecina.before(fila); else vecina.after(fila);
      await guardarOrden(fila.closest('table'));
    });
  });

  /* -- Cupos ---------------------------------------------------- */
  document.getElementById('form-cupos')?.addEventListener('submit', async function (e) {
    e.preventDefault();
    const res = await post(raiz.dataset.urlCupos, new FormData(this));
    const msg = document.getElementById('msg-cupos');
    if (res.ok) { msg.textContent = ''; ok(res.msg); recargar(); }
    else { msg.style.color = '#ef4444'; msg.textContent = textoErrores(res); }
  });
});
