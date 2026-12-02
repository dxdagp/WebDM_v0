/*
 * Movimiento tipo Excel en TODAS las tablas de datos de WebDM (pedido de Dave, 2-dic-2026).
 * Se carga en base.html, así que aplica a cualquier pantalla con tablas.
 *
 *   Flechas ↑ ↓      cambian de renglón.
 *   Flechas ← →      cambian de columna. Dentro de un texto, primero mueven el cursor; al llegar
 *                    al principio o al final del texto (o si todo está seleccionado) saltan de celda.
 *   Tab / Shift+Tab  celda de la derecha / izquierda (al final del renglón sigue en el siguiente).
 *   Enter / Shift+Enter  celda de abajo / arriba.
 *   Ctrl+Enter       lo que antes hacía Enter: Validar en la captura, Finalizar o Terminar en
 *                    Datos Maestros, Aprobar en validación.
 *   Ctrl+C           en una celda que no se edita (descripción, código, etc.) copia su valor.
 *
 * Una celda "se activa" así: si tiene un campo (texto, lista, casilla) se pone el foco en él;
 * si no, la celda misma recibe el foco (tabindex="-1") y se marca con el borde verde.
 */
(function () {
  "use strict";

  var TABLAS = ".wd-contenido table";
  var CAMPO = 'input:not([type="hidden"]):not([type="file"]):not([disabled]), select:not([disabled]), textarea:not([disabled])';

  function celdaDe(el) {
    var td = el && el.closest ? el.closest("td") : null;
    return td && td.closest(TABLAS) && td.closest("tbody") ? td : null;
  }

  function renglones(tabla) {
    return Array.prototype.filter.call(tabla.tBodies[0] ? tabla.tBodies[0].rows : [], function (tr) {
      return !tr.hidden && tr.offsetParent !== null;
    });
  }

  function activar(td) {
    if (!td) return false;
    var campo = td.querySelector(CAMPO);
    if (campo) {
      campo.focus();
      // Como Excel: al llegar a una celda, su texto queda seleccionado y lo que escribas lo reemplaza.
      if (campo.select && /^(text|search|number|)$/.test(campo.type || "") || campo.tagName === "TEXTAREA") {
        try { campo.select(); } catch (e) { /* number en algunos navegadores */ }
      }
    } else {
      td.setAttribute("tabindex", "-1");
      td.focus();
    }
    td.scrollIntoView({ block: "nearest", inline: "nearest" });
    return true;
  }

  // La celda vecina. Se usa la posición en pantalla de la columna (cellIndex) del renglón.
  function vecina(td, dFila, dCol, envolver) {
    var tabla = td.closest("table");
    var filas = renglones(tabla);
    var f = filas.indexOf(td.parentElement);
    var c = td.cellIndex;
    if (dCol) {
      c += dCol;
      if (envolver && c >= filas[f].cells.length) { f += 1; c = 0; }
      if (envolver && c < 0) { f -= 1; c = f >= 0 ? filas[f].cells.length - 1 : 0; }
    }
    f += dFila;
    if (f < 0 || f >= filas.length) return null;
    var cells = filas[f].cells;
    if (c < 0 || c >= cells.length) return null;
    return cells[c];
  }

  // ¿El cursor está en el borde del texto (para que ← → salten de celda)?
  function enBorde(el, haciaAdelante) {
    if (!/^(INPUT|TEXTAREA)$/.test(el.tagName) || el.type === "checkbox" || el.type === "radio") return true;
    var largo = (el.value || "").length;
    var ini, fin;
    try { ini = el.selectionStart; fin = el.selectionEnd; } catch (e) { return true; }
    if (ini === null || ini === undefined) return true; // number, date: sin cursor
    if (ini === 0 && fin === largo) return true; // todo seleccionado (recién llegado a la celda)
    return haciaAdelante ? fin === largo : ini === 0;
  }

  function copiar(texto, td) {
    function marcar() {
      td.classList.add("wd-copiada");
      setTimeout(function () { td.classList.remove("wd-copiada"); }, 600);
    }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(texto).then(marcar, function () { copiarViejo(texto); marcar(); });
    } else {
      copiarViejo(texto);
      marcar();
    }
  }

  function copiarViejo(texto) {
    var caja = document.createElement("textarea");
    caja.value = texto;
    caja.style.position = "fixed";
    caja.style.opacity = "0";
    document.body.appendChild(caja);
    caja.select();
    try { document.execCommand("copy"); } catch (e) { /* sin permiso: no se copia */ }
    document.body.removeChild(caja);
  }

  // Ctrl+Enter: el botón que antes tomaba Enter (el invisible .wd-enter o el primero del formulario).
  function accionPrincipal(el) {
    var form = el.closest("form");
    if (!form) return;
    var boton = form.querySelector(".wd-enter") || form.querySelector('button[type="submit"], button:not([type])');
    if (boton) boton.click(); // click() y no submit(): así corren las confirmaciones de cada botón
  }

  document.addEventListener("keydown", function (e) {
    var td = celdaDe(e.target);
    if (!td || e.altKey) return;
    var el = e.target;
    var destino = null;

    if (e.key === "Enter") {
      e.preventDefault(); // nunca envía el formulario desde una celda
      if (e.ctrlKey || e.metaKey) { accionPrincipal(el); return; }
      destino = vecina(td, e.shiftKey ? -1 : 1, 0);
    } else if (e.key === "Tab") {
      destino = vecina(td, 0, e.shiftKey ? -1 : 1, true);
      if (!destino) return; // fuera de la tabla: Tab normal del navegador
      e.preventDefault();
    } else if (e.key === "ArrowUp" || e.key === "ArrowDown") {
      if (e.ctrlKey || e.metaKey || e.shiftKey) return;
      if (el.tagName === "SELECT") e.preventDefault(); // que no cambie la opción elegida
      destino = vecina(td, e.key === "ArrowUp" ? -1 : 1, 0);
      if (destino) e.preventDefault(); // en un número, que no sume ni reste
    } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      if (e.ctrlKey || e.metaKey || e.shiftKey) return;
      var adelante = e.key === "ArrowRight";
      if (!enBorde(el, adelante)) return; // mueve el cursor dentro del texto
      destino = vecina(td, 0, adelante ? 1 : -1);
      if (destino) e.preventDefault();
    } else if ((e.ctrlKey || e.metaKey) && (e.key === "c" || e.key === "C") && el === td) {
      // Celda sin campo: copia su texto (si no hay texto seleccionado con el ratón).
      if (String(window.getSelection())) return;
      e.preventDefault();
      copiar(td.innerText.trim(), td);
      return;
    } else {
      return;
    }
    if (destino) activar(destino);
  });

  // Clic en una celda sin campo: queda activa (para moverse o copiar desde ahí).
  document.addEventListener("mousedown", function (e) {
    var td = celdaDe(e.target);
    if (!td || e.target.closest("a, button, label, " + CAMPO)) return;
    if (td.querySelector(CAMPO)) return; // la celda tiene campo: el clic normal lo enfoca
    td.setAttribute("tabindex", "-1");
    setTimeout(function () { if (!String(window.getSelection())) td.focus(); }, 0);
  });
})();
