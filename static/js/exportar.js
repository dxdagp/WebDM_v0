/*
 * Copiar al portapapeles (pedido de Dave): pide al servidor el texto con tabuladores y lo copia.
 * Al pegarlo en Excel, cada dato cae en su celda. Los demás formatos (.txt, .csv, Excel) son
 * descargas normales. Sirve en dos pantallas:
 *
 *   - Catálogo: <button data-portapapeles="URL">  -> GET a esa URL (lo que dejan los filtros).
 *   - Bandeja de DM: <button data-portapapeles-form="URL"> -> POST del formulario del botón
 *     (las partidas marcadas y los Códigos SAP escritos), con formato=portapapeles.
 */
(function () {
  "use strict";

  function copiarViejo(texto) {
    // navigator.clipboard solo funciona en https o en localhost. En http dentro de la red
    // de la empresa usamos el método antiguo: un textarea oculto y execCommand("copy").
    var area = document.createElement("textarea");
    area.value = texto;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    var ok = document.execCommand("copy");
    document.body.removeChild(area);
    return ok ? Promise.resolve() : Promise.reject(new Error("No se pudo copiar"));
  }

  function copiar(texto) {
    return navigator.clipboard && window.isSecureContext ? navigator.clipboard.writeText(texto) : copiarViejo(texto);
  }

  // Muestra un aviso unos segundos en el propio botón y lo deja como estaba.
  function avisar(boton, original, texto) {
    boton.textContent = texto;
    setTimeout(function () { boton.textContent = original; boton.disabled = false; }, 2500);
  }

  // --- Catálogo -------------------------------------------------------------------------
  var delCatalogo = document.querySelector("[data-portapapeles]");
  if (delCatalogo) delCatalogo.addEventListener("click", function () {
    var boton = delCatalogo, original = boton.textContent;
    boton.disabled = true;
    boton.textContent = "Copiando…";
    fetch(boton.dataset.portapapeles, { credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function (texto) {
        var renglones = texto.split("\r\n").filter(Boolean).length - 1; // sin encabezados
        return copiar(texto).then(function () { avisar(boton, original, "Copiado: " + renglones + " renglón(es)"); });
      })
      .catch(function () { avisar(boton, original, "No se pudo copiar"); });
  });

  // --- Bandeja de Datos Maestros ----------------------------------------------------------
  var deBandeja = document.querySelector("[data-portapapeles-form]");
  if (deBandeja) deBandeja.addEventListener("click", function () {
    var boton = deBandeja, original = boton.textContent, form = boton.form;
    var aviso = document.querySelector("[data-portapapeles-aviso]");
    var mostrar = function (texto, error) {
      if (!aviso) return;
      aviso.textContent = texto;
      aviso.className = "small " + (error ? "text-danger" : "text-success");
    };
    if (!form.querySelector('input[name="partidas"]:checked')) { mostrar("Selecciona al menos una partida.", true); return; }
    // FormData toma TODO el formulario: casillas, Códigos SAP y el csrfmiddlewaretoken que Django exige en un POST.
    var datos = new FormData(form);
    datos.set("formato", "portapapeles");
    boton.disabled = true;
    boton.textContent = "Copiando…";
    fetch(boton.dataset.portapapelesForm, { method: "POST", body: datos, credentials: "same-origin" })
      .then(function (r) {
        // Si algo no se puede exportar, el servidor responde 400 con el motivo en texto.
        return r.text().then(function (texto) { if (!r.ok) throw new Error(texto); return texto; });
      })
      .then(function (texto) {
        var renglones = texto.split("\r\n").filter(Boolean).length;
        return copiar(texto).then(function () {
          mostrar("Copiado: " + renglones + " renglón(es). Pégalo en Excel con Ctrl+V.", false);
          avisar(boton, original, "Copiado");
          boton.closest("details").open = false; // cierra el menú
        });
      })
      .catch(function (e) {
        mostrar(e.message || "No se pudo copiar", true);
        avisar(boton, original, "No se pudo copiar");
      });
  });
})();
