/*
 * Captura de carta petición (Dave, 14-dic-2026): tabla tipo Excel.
 *
 *   - Pegar desde Excel: un bloque con tabuladores y saltos de línea se reparte en las celdas,
 *     empezando en la celda donde pegas. Si faltan renglones, se agregan solos.
 *   - "Hoy en la tabla": al escribir el Económico y el Material, pregunta al servidor qué tiene la
 *     tabla de dotaciones (/cartas/buscar/). Es solo ayuda visual: al guardar, el servidor revisa todo.
 *   - Quitar: vacía el renglón (un renglón vacío no se guarda).
 */
(function () {
  "use strict";

  var form = document.getElementById("form-carta");
  if (!form) return;
  var cuerpo = document.getElementById("filas");
  var plantilla = document.getElementById("fila-vacia");
  var urlBuscar = JSON.parse(document.getElementById("url-buscar").textContent);

  function filas() { return Array.prototype.slice.call(cuerpo.querySelectorAll("tr.wd-fila")); }
  function campos(fila) { return Array.prototype.slice.call(fila.querySelectorAll("input")); }
  function campo(fila, nombre) { return fila.querySelector('input[name="' + nombre + '"]'); }
  function auto(fila, nombre, texto) { fila.querySelector('[data-auto="' + nombre + '"]').textContent = texto; }

  function agregarFila() {
    cuerpo.insertAdjacentHTML("beforeend", plantilla.innerHTML);
    return filas()[filas().length - 1];
  }

  // Lo que tiene hoy la tabla de dotaciones para el Económico + Material (+ Centro, si se escribió).
  var temporizador = new WeakMap();
  function consultar(fila) {
    clearTimeout(temporizador.get(fila));
    temporizador.set(fila, setTimeout(function () {
      var equipo = campo(fila, "equipo").value.trim(), material = campo(fila, "material").value.trim();
      if (!equipo || !material) { auto(fila, "actual", "—"); return; }
      var url = urlBuscar + "?equipo=" + encodeURIComponent(equipo) + "&material=" + encodeURIComponent(material) +
                "&centro=" + encodeURIComponent(campo(fila, "centro").value.trim());
      fetch(url, { credentials: "same-origin" })
        .then(function (r) { return r.json(); })
        .then(function (datos) {
          var rs = datos.renglones;
          if (!rs.length) { auto(fila, "actual", "No existe en la tabla (si ya lo creaste en SAP: X en Alta)"); return; }
          if (rs.length > 1) { auto(fila, "actual", "En varios Centros: " + rs.map(function (r) { return r.centro; }).join(", ")); return; }
          auto(fila, "actual", rs[0].centro + " · " + rs[0].actual);
        })
        .catch(function () { auto(fila, "actual", "—"); });
    }, 250));
  }

  function pegar(evento) {
    var celda = evento.target;
    var fila = celda.closest("tr.wd-fila");
    var texto = (evento.clipboardData || window.clipboardData).getData("text");
    if (!fila || !/[\t\n]/.test(texto)) return; // una sola celda: pegado normal
    evento.preventDefault();
    var inicial = campos(fila).indexOf(celda);
    var renglones = texto.replace(/\r/g, "").replace(/\n$/, "").split("\n");
    var todas = filas(), inicio = todas.indexOf(fila);
    renglones.forEach(function (renglon, i) {
      var destino = todas[inicio + i] || agregarFila();
      var celdas = campos(destino);
      renglon.split("\t").forEach(function (valor, j) {
        var el = celdas[inicial + j];
        if (el) el.value = valor.trim();
      });
      consultar(destino);
    });
    hayCambios = true;
  }

  var hayCambios = false;
  window.addEventListener("beforeunload", function (e) { if (hayCambios) { e.preventDefault(); e.returnValue = ""; } });
  form.addEventListener("submit", function () { hayCambios = false; });

  cuerpo.addEventListener("paste", pegar);
  cuerpo.addEventListener("input", function (e) {
    hayCambios = true;
    if (/^(equipo|material|centro)$/.test(e.target.name)) consultar(e.target.closest("tr.wd-fila"));
  });
  cuerpo.addEventListener("click", function (e) {
    if (!e.target.matches("[data-quitar]")) return;
    var fila = e.target.closest("tr.wd-fila");
    campos(fila).forEach(function (el) { el.value = ""; });
    auto(fila, "actual", "—");
    auto(fila, "cambios", "—");
    hayCambios = true;
  });
  document.getElementById("agregar").addEventListener("click", function () { agregarFila(); });
})();
