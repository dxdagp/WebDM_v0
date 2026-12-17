/*
 * Copiar al portapapeles (pedido de Dave): pide al servidor el texto con tabuladores y lo copia.
 * Al pegarlo en Excel, cada dato cae en su celda. Los demás formatos (.txt, .csv, Excel) son
 * descargas normales. Sirve en dos pantallas:
 *
 *   - Catálogo: <button data-portapapeles="URL">  -> GET a esa URL (lo que dejan los filtros).
 *   - Bandeja de DM: <button data-portapapeles-form="URL"> -> POST del formulario del botón
 *     (las partidas marcadas, o todas las de la tabla si no hay ninguna marcada, y los Códigos SAP
 *     escritos), con formato=portapapeles.
 */
(function () {
  "use strict";

  // --- Cerrar el menú Exportar ▾ (pedido de Dave, 9-dic-2026) ------------------------------
  // El menú es un <details>: solo se cerraba volviendo a hacer clic en "Exportar ▾". Ahora se
  // cierra al elegir una opción, al hacer clic en cualquier otra parte de la página o con Esc.
  // Un solo "escucha" en todo el documento atiende los menús del catálogo y de la bandeja.
  // Quitar el atributo `open` no cancela la opción elegida: la descarga o la copia siguen igual.
  function cerrarMenus(excepto) {
    document.querySelectorAll("details.wd-exportar[open]").forEach(function (menu) {
      if (menu !== excepto) menu.open = false;
    });
  }
  document.addEventListener("click", function (e) {
    var menu = e.target.closest("details.wd-exportar");
    if (menu && e.target.closest(".wd-exportar-menu a, .wd-exportar-menu button")) {
      cerrarMenus(null);      // clic en una opción: se cierra este menú (y cualquier otro)
    } else {
      cerrarMenus(menu);      // clic afuera: se cierran todos; clic en "Exportar ▾" lo abre/cierra como siempre
    }
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") cerrarMenus(null);
  });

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
    if (navigator.clipboard && window.isSecureContext) {
      // Si el navegador niega writeText, todavía probamos el método antiguo.
      return navigator.clipboard.writeText(texto).catch(function () { return copiarViejo(texto); });
    }
    return copiarViejo(texto);
  }

  // Pide el texto al servidor y lo copia. `pedido` es la promesa del fetch que devuelve el texto.
  //
  // Por qué no basta con copiar cuando llega la respuesta: el navegador solo deja escribir en el
  // portapapeles "justo después de un clic". Si el servidor tarda unos segundos, ese permiso ya
  // venció y la copia falla en silencio. ClipboardItem resuelve eso: se pide el portapapeles EN el
  // clic y se le entrega una promesa que el navegador espera hasta que llegue el texto.
  function copiarDesde(pedido) {
    if (window.ClipboardItem && navigator.clipboard && navigator.clipboard.write && window.isSecureContext) {
      var item;
      try {
        item = new ClipboardItem({ "text/plain": pedido.then(function (t) { return new Blob([t], { type: "text/plain" }); }) });
      } catch (e) { item = null; }
      if (item) return navigator.clipboard.write([item]).catch(function () { return pedido.then(copiar); }).then(function () { return pedido; });
    }
    return pedido.then(function (t) { return copiar(t).then(function () { return t; }); });
  }

  // Último recurso: si el navegador no deja copiar, se muestra el texto ya seleccionado para Ctrl+C.
  function copiaManual(texto, junto) {
    var area = document.getElementById("wd-copia-manual") || document.createElement("textarea");
    area.id = "wd-copia-manual";
    area.className = "form-control form-control-sm mt-2";
    area.rows = 4;
    area.value = texto;
    junto.insertAdjacentElement("afterend", area);
    area.focus();
    area.select();
  }

  // Lee la respuesta; si el servidor contesta con error, el motivo viene como texto.
  function texto(r) {
    return r.text().then(function (t) {
      if (!r.ok) { var e = new Error(t || "Error " + r.status); e.servidor = true; throw e; }
      return t;
    });
  }

  // Muestra un aviso unos segundos en el propio botón y lo deja como estaba.
  function avisar(boton, original, texto) {
    boton.textContent = texto;
    setTimeout(function () { boton.textContent = original; boton.disabled = false; }, 2500);
  }

  // --- Catálogo -------------------------------------------------------------------------
  // Puede haber más de uno en la página (Cartas petición: aplicar y regresar a la normalidad).
  document.querySelectorAll("[data-portapapeles]").forEach(function (delCatalogo) { delCatalogo.addEventListener("click", function () {
    var boton = delCatalogo, original = boton.textContent;
    boton.disabled = true;
    boton.textContent = "Copiando…";
    var pedido = fetch(boton.dataset.portapapeles, { credentials: "same-origin" }).then(texto);
    copiarDesde(pedido)
      .then(function (t) {
        var renglones = t.split("\r\n").filter(Boolean).length - 1; // sin encabezados
        avisar(boton, original, "Copiado: " + renglones + " renglón(es)");
      })
      .catch(function (e) {
        avisar(boton, original, "No se pudo copiar");
        if (!e.servidor) pedido.then(function (t) { copiaManual(t, boton.closest("details")); });
      });
  }); });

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
    // FormData toma TODO el formulario: casillas, Códigos SAP y el csrfmiddlewaretoken que Django exige en un POST.
    var datos = new FormData(form);
    // Sin nada marcado se copian TODAS las partidas de la tabla (las que deja ver el filtro),
    // pedido de Dave, 10-dic-2026. Con alguna marcada, solo las marcadas (FormData ya las trae).
    if (!form.querySelector('input[name="partidas"]:checked')) {
      form.querySelectorAll('input[name="partidas"]').forEach(function (c) { datos.append("partidas", c.value); });
    }
    datos.set("formato", "portapapeles");
    boton.disabled = true;
    boton.textContent = "Copiando…";
    // Si algo no se puede exportar, el servidor responde 400 con el motivo en texto.
    var pedido = fetch(boton.dataset.portapapelesForm, { method: "POST", body: datos, credentials: "same-origin" }).then(texto);
    copiarDesde(pedido)
      .then(function (t) {
        var renglones = t.split("\r\n").filter(Boolean).length;
        mostrar("Copiado: " + renglones + " renglón(es). Pégalo en Excel con Ctrl+V.", false);
        avisar(boton, original, "Copiado");
        boton.closest("details").open = false; // cierra el menú
      })
      .catch(function (e) {
        avisar(boton, original, "No se pudo copiar");
        if (e.servidor) { mostrar(e.message, true); return; }
        mostrar("El navegador no dejó copiar: el texto quedó seleccionado abajo, presiona Ctrl+C.", true);
        pedido.then(function (t) { copiaManual(t, boton.closest(".wd-acciones")); });
      });
  });
})();
