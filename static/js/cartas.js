/*
 * Captura de carta petición (Dave, 14-dic-2026): tabla tipo Excel.
 *
 *   - Pegar desde Excel: un bloque con tabuladores y saltos de línea se reparte en las celdas,
 *     empezando en la celda donde pegas. Si faltan renglones, se agregan solos.
 *   - Al guardar, el servidor revisa todo y marca en rojo lo que hay que corregir.
 *   - Quitar: vacía el renglón (un renglón vacío no se guarda).
 */
(function () {
  "use strict";

  var form = document.getElementById("form-carta");
  if (!form) return;
  var cuerpo = document.getElementById("filas");
  var plantilla = document.getElementById("fila-vacia");

  function filas() { return Array.prototype.slice.call(cuerpo.querySelectorAll("tr.wd-fila")); }
  function campos(fila) { return Array.prototype.slice.call(fila.querySelectorAll("input")); }
  function campo(fila, nombre) { return fila.querySelector('input[name="' + nombre + '"]'); }
  function auto(fila, nombre, texto) { fila.querySelector('[data-auto="' + nombre + '"]').textContent = texto; }

  function agregarFila() {
    cuerpo.insertAdjacentHTML("beforeend", plantilla.innerHTML);
    return filas()[filas().length - 1];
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
    });
    hayCambios = true;
  }

  var hayCambios = false;
  window.addEventListener("beforeunload", function (e) { if (hayCambios) { e.preventDefault(); e.returnValue = ""; } });
  form.addEventListener("submit", function () { hayCambios = false; });

  cuerpo.addEventListener("paste", pegar);
  cuerpo.addEventListener("input", function () { hayCambios = true; });
  cuerpo.addEventListener("click", function (e) {
    if (!e.target.matches("[data-quitar]")) return;
    var fila = e.target.closest("tr.wd-fila");
    campos(fila).forEach(function (el) { el.value = ""; });
    auto(fila, "cambios", "—");
    hayCambios = true;
  });
  document.getElementById("agregar").addEventListener("click", function () { agregarFila(); });
})();
