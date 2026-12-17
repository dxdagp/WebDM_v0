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
  // Limpiar tabla: deja los mismos renglones, todos vacíos y sin errores (como recién abierta).
  document.getElementById("limpiar-tabla").addEventListener("click", function () {
    var lleno = filas().some(function (f) { return campos(f).some(function (el) { return el.value.trim(); }); });
    if (lleno && !window.confirm("¿Vaciar todos los renglones de la tabla? La cabecera (ticket, fecha, motivo) no se toca.")) return;
    var cuantos = filas().length;
    cuerpo.innerHTML = "";
    for (var i = 0; i < cuantos; i++) agregarFila();
    var estado = document.getElementById("estado-imagen");
    if (estado) { estado.className = "small text-secondary"; estado.textContent = "Tabla vacía. Pega otra imagen o captura los renglones."; }
    hayCambios = false;
  });
})();

/*
 * Leer la imagen de la carta (Dave, 14-dic-2026). Con el botón se elige un archivo; con Ctrl+V se
 * pega una imagen copiada (recorte de pantalla o escaneo). El servidor la lee (/cartas/leer-imagen/)
 * y devuelve los renglones; aquí se escriben en la tabla a partir del primer renglón vacío.
 * Lo que la carta no trae (Ruta, días sin X…) se queda vacío = lo toma de la tabla de dotaciones.
 */
(function () {
  "use strict";

  var form = document.getElementById("form-carta");
  var boton = document.getElementById("leer-imagen");
  if (!form || !boton) return;
  var archivo = document.getElementById("archivo-imagen");
  var estado = document.getElementById("estado-imagen");
  var url = JSON.parse(document.getElementById("url-leer-imagen").textContent);
  var cuerpo = document.getElementById("filas");
  var plantilla = document.getElementById("fila-vacia");
  var DIAS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"];

  function avisar(texto, error) {
    estado.textContent = texto;
    estado.className = "small " + (error ? "text-danger" : "text-success");
  }
  function vacia(fila) {
    return Array.prototype.every.call(fila.querySelectorAll("input"), function (el) { return !el.value.trim(); });
  }
  function filaLibre() {
    var libre = Array.prototype.filter.call(cuerpo.querySelectorAll("tr.wd-fila"), vacia)[0];
    if (libre) return libre;
    cuerpo.insertAdjacentHTML("beforeend", plantilla.innerHTML);
    return cuerpo.lastElementChild;
  }
  function poner(fila, nombre, valor) {
    var el = fila.querySelector('input[name="' + nombre + '"]');
    if (el && valor) el.value = valor;
  }

  function leer(imagen) {
    var datos = new FormData();
    datos.append("imagen", imagen, imagen.name || "carta.png");
    datos.append("csrfmiddlewaretoken", form.querySelector("[name=csrfmiddlewaretoken]").value);
    boton.disabled = true;
    avisar("Leyendo la imagen… (puede tardar unos segundos)", false);
    fetch(url, { method: "POST", body: datos, credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        if (res.error) { avisar(res.error, true); return; }
        res.renglones.forEach(function (r) {
          var fila = filaLibre();
          poner(fila, "equipo", r.equipo);
          poner(fila, "material", res.material);
          poner(fila, "centro_coste", r.centro_coste);
          poner(fila, "carga_maxima", r.carga_maxima);
          DIAS.forEach(function (d) { poner(fila, d, r[d]); });
          poner(fila, "observacion", r.observacion);
        });
        var fecha = document.getElementById("fecha_carta");
        if (res.fecha && !fecha.value) fecha.value = res.fecha;
        avisar("Leí " + res.renglones.length + " económico(s)" + (res.material ? " de " + res.material : "") +
               ". Revísalos contra la carta antes de guardar." + (res.avisos.length ? " " + res.avisos.join(" ") : ""),
               res.avisos.length > 0);
      })
      .catch(function () { avisar("No se pudo leer la imagen.", true); })
      .then(function () { boton.disabled = false; archivo.value = ""; });
  }

  boton.addEventListener("click", function () { archivo.click(); });
  // Botón "Pegar imagen del portapapeles" (Dave, 15-dic-2026). navigator.clipboard.read() solo existe
  // en https o en localhost, y el navegador pide permiso la primera vez. Si no se puede, queda Ctrl+V.
  var pegarBoton = document.getElementById("pegar-imagen");
  pegarBoton.addEventListener("click", function () {
    if (!navigator.clipboard || !navigator.clipboard.read) {
      avisar("Este navegador no deja leer el portapapeles con un botón: haz clic en la página y presiona Ctrl+V.", true);
      return;
    }
    navigator.clipboard.read().then(function (items) {
      for (var i = 0; i < items.length; i++) {
        var tipo = items[i].types.filter(function (t) { return t.indexOf("image/") === 0; })[0];
        if (tipo) {
          return items[i].getType(tipo).then(function (blob) { leer(new File([blob], "carta.png", { type: tipo })); });
        }
      }
      avisar("No hay una imagen en el portapapeles. Copia la carta (Win+Shift+S o clic derecho → Copiar imagen).", true);
    }).catch(function () {
      avisar("El navegador no dio permiso de leer el portapapeles: presiona Ctrl+V sobre la página.", true);
    });
  });
  archivo.addEventListener("change", function () { if (archivo.files[0]) leer(archivo.files[0]); });
  // Ctrl+V con una imagen en el portapapeles, en cualquier parte de la página.
  document.addEventListener("paste", function (e) {
    var items = (e.clipboardData && e.clipboardData.items) || [];
    for (var i = 0; i < items.length; i++) {
      if (items[i].kind === "file" && items[i].type.indexOf("image/") === 0) {
        e.preventDefault();
        leer(items[i].getAsFile());
        return;
      }
    }
  });
})();
