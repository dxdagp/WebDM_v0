/*
 * Tabla tipo Excel de STAT_ZRA (bloquear / desbloquear un material en un Centro).
 *
 * Columnas que se capturan: Material | Centro | Movimiento | Motivo
 * Automáticas: Descripción, Status actual (del catálogo, en ese Centro) y Status nuevo.
 *
 * Al escribir o pegar el Material, pregunta al servidor su descripción y su status en cada Centro
 * (/solicitudes/stat/material/?codigo=…). Es solo ayuda visual: al guardar, el servidor valida todo.
 */
(function () {
  "use strict";

  var form = document.getElementById("form-captura");
  if (!form) return;
  var cuerpo = document.getElementById("filas");
  var plantilla = document.getElementById("fila-vacia");
  var total = form.querySelector('input[name$="-TOTAL_FORMS"]');
  var urlMaterial = JSON.parse(document.getElementById("url-material").textContent);

  var COLUMNAS = ["codigo_sap", "centro", "movimiento", "motivo"];
  var STATUS_NUEVO = { BLOQUEAR: "ZB", DESBLOQUEAR: "(vacío)" };
  var porFila = new WeakMap(); // fila -> {status: {id de Centro: "ZB" | ""}}

  function filas() { return Array.prototype.slice.call(cuerpo.querySelectorAll("tr.wd-fila")); }
  function campo(fila, nombre) { return fila.querySelector('[name$="-' + nombre + '"]'); }
  function auto(fila, nombre, texto) { fila.querySelector('[data-auto="' + nombre + '"]').textContent = texto; }

  // Status actual del material en el Centro elegido, y el que quedará con el movimiento.
  function mostrarStatus(fila) {
    var m = porFila.get(fila);
    var centro = campo(fila, "centro").value;
    var actual = "—";
    if (m && centro) actual = (centro in m.status) ? (m.status[centro] || "(vacío)") : "No existe en el Centro";
    auto(fila, "status_actual", actual);
    auto(fila, "status_nuevo", STATUS_NUEVO[campo(fila, "movimiento").value] || "—");
  }

  function consultarMaterial(fila) {
    var codigo = campo(fila, "codigo_sap").value.trim();
    porFila.delete(fila);
    if (!/^\d{6}$/.test(codigo)) { auto(fila, "descripcion", codigo ? "Debe tener 6 dígitos" : "—"); mostrarStatus(fila); return; }
    fetch(urlMaterial + "?codigo=" + encodeURIComponent(codigo), { credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (m) {
        if (!m.existe) { auto(fila, "descripcion", "No existe en el catálogo"); mostrarStatus(fila); return; }
        porFila.set(fila, m);
        auto(fila, "descripcion", m.descripcion);
        mostrarStatus(fila);
      })
      .catch(function () { auto(fila, "descripcion", "—"); });
  }

  function siguienteNumero() {
    var mayor = 0;
    filas().forEach(function (f) { mayor = Math.max(mayor, parseInt(campo(f, "numero").value, 10) || 0); });
    return mayor + 10;
  }
  function agregarFila() {
    if (!plantilla) return null; // en la corrección no se agregan partidas
    var indice = parseInt(total.value, 10);
    cuerpo.insertAdjacentHTML("beforeend", plantilla.innerHTML.replace(/__prefix__/g, String(indice)));
    total.value = indice + 1;
    var fila = filas()[filas().length - 1];
    campo(fila, "numero").value = siguienteNumero();
    return fila;
  }
  function quitarFila(fila) {
    fila.querySelectorAll("input, select").forEach(function (el) { el.value = ""; });
    fila.hidden = true;
  }

  // Pegar "MTTU" en Centro o "Bloquear" / "desbloquear" en Movimiento: se busca por texto, sin importar mayúsculas.
  function elegirOpcion(select, texto) {
    var buscado = texto.trim().toUpperCase();
    var op = Array.prototype.filter.call(select.options, function (o) {
      return o.value && (o.text.toUpperCase() === buscado || o.value.toUpperCase() === buscado);
    })[0];
    select.value = op ? op.value : "";
    if (buscado && !op) select.closest("td").classList.add("con-error");
  }

  function pegar(evento) {
    var celda = evento.target;
    var fila = celda.closest("tr.wd-fila");
    var inicial = COLUMNAS.indexOf((celda.name || "").split("-").pop());
    var texto = (evento.clipboardData || window.clipboardData).getData("text");
    if (!fila || inicial === -1 || !/[\t\n]/.test(texto)) return; // una sola celda: pegado normal
    evento.preventDefault();
    var renglones = texto.replace(/\r/g, "").replace(/\n$/, "").split("\n");
    var visibles = filas().filter(function (f) { return !f.hidden; });
    var inicio = visibles.indexOf(fila);
    renglones.forEach(function (renglon, i) {
      var destino = visibles[inicio + i] || agregarFila();
      if (!destino) return;
      renglon.split("\t").forEach(function (valor, j) {
        var nombre = COLUMNAS[inicial + j];
        if (!nombre) return;
        var el = campo(destino, nombre);
        if (el.tagName === "SELECT") elegirOpcion(el, valor);
        else el.value = valor.trim();
      });
      consultarMaterial(destino);
    });
    hayCambios = true;
  }

  var hayCambios = false;
  window.addEventListener("beforeunload", function (e) { if (hayCambios) { e.preventDefault(); e.returnValue = ""; } });
  form.addEventListener("submit", function () { hayCambios = false; });

  cuerpo.addEventListener("paste", pegar);
  cuerpo.addEventListener("input", function () { hayCambios = true; });
  cuerpo.addEventListener("change", function (e) {
    hayCambios = true;
    var fila = e.target.closest("tr.wd-fila");
    if (e.target.name.split("-").pop() === "codigo_sap") consultarMaterial(fila);
    else mostrarStatus(fila);
  });
  cuerpo.addEventListener("click", function (e) {
    if (e.target.matches("[data-quitar]")) { quitarFila(e.target.closest("tr.wd-fila")); hayCambios = true; }
  });
  var botonAgregar = document.getElementById("agregar");
  if (botonAgregar) botonAgregar.addEventListener("click", function () { agregarFila(); });

  // Al abrir un borrador: mostrar descripción y status de lo que ya está capturado.
  filas().forEach(function (f) { if (campo(f, "codigo_sap").value) consultarMaterial(f); else mostrarStatus(f); });
})();
