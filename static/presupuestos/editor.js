// Editor de capítulos y líneas del presupuesto (templates/presupuestos/_arbol.html).
//
// Fluido con miles de líneas: las filas no llevan botones; una sola barra de acciones se
// mueve a la fila que tiene el foco (con el ratón o el teclado). Cada acción pide al servidor
// y, si sale bien, mueve el nodo en la página sin repintarla:
// - editar, añadir: HTMX devuelve solo la fila o el nodo nuevo;
// - subir, bajar, sangrar, sacar, borrar, recuperar (una línea eliminada por el cliente): el
//   servidor responde sin contenido (204) o con el motivo (422), y aquí se mueve el nodo (o
//   se le quita la marca) igual que lo ha hecho el servidor.
// También cierra las ventanas de alta rápida de cliente y contacto cuando el servidor lo pide.
(() => {
  document.body.addEventListener("cerrar-modal", () => {
    document.querySelectorAll(".modal.show").forEach((modal) => {
      window.bootstrap?.Modal.getInstance(modal)?.hide();
      modal.querySelector("form")?.reset();
    });
  });

  // Al elegir una partida del banco en una línea, rellena lo que esté vacío (resumen, unidad y
  // descripción de trabajo) para que el formulario se pueda guardar tal cual
  document.body.addEventListener("partida-elegida", (e) => {
    const datos = e.detail || {};
    const selector = document.getElementById(`selector-${datos.ident}`);
    const formulario = (selector || e.target)?.closest?.("form");
    if (!formulario) return;
    const rellenar = (nombre, valor) => {
      const campo = formulario.querySelector(`[name="${nombre}"]`);
      if (campo && !campo.disabled && !campo.value.trim() && valor) campo.value = valor;
    };
    rellenar("resumen", datos.resumen);
    rellenar("unidad", datos.unidad);
    rellenar("descripcion_trabajo", datos.texto);
  });

  const arbol = document.getElementById("arbol");
  const barra = document.getElementById("barra-fila");
  if (!arbol || !barra) return;
  const base = arbol.dataset.urlBase;
  const avisos = document.getElementById("avisos-arbol");
  const raiz = arbol.querySelector("[data-raiz-hijos]");
  const csrf = JSON.parse(document.body.getAttribute("hx-headers") || "{}")["X-CSRFToken"];
  const cabeceras = { "X-CSRFToken": csrf };

  const avisar = (texto) => {
    avisos.textContent = texto || "";
    avisos.classList.toggle("d-none", !texto);
  };
  const filaDe = (nodo) => nodo.querySelector(":scope > .fila");
  const hijosDe = (nodo) => nodo.querySelector(":scope > .hijos");

  // La barra va a la fila activa
  // Sin fila activa, los botones están desactivados (y ocultos)
  const botones = (activos) => barra.querySelectorAll("button").forEach((b) => (b.disabled = !activos));
  const activar = (fila) => {
    if (!fila || fila.contains(barra)) return;
    const nodo = fila.closest(".nodo");
    if (!nodo) return;
    barra.querySelector('[data-accion="linea-dentro"]').hidden = !nodo.classList.contains("capitulo");
    barra.querySelector('[data-accion="recuperar"]').hidden = !nodo.classList.contains("eliminada");
    fila.append(barra);
    barra.classList.remove("d-none");
    botones(true);
  };
  const aparcar = () => {
    botones(false);
    barra.classList.add("d-none");
    arbol.querySelector(".card-body").append(barra);
  };
  aparcar();
  // Si htmx va a sustituir la fila que tiene la barra, primero se aparca (si no, se perdería)
  document.body.addEventListener("htmx:beforeSwap", (e) => {
    if (e.detail.target?.contains?.(barra)) aparcar();
  });
  arbol.addEventListener("focusin", (e) => activar(e.target.closest(".fila[data-fila]")));
  arbol.addEventListener("click", (e) => activar(e.target.closest(".fila[data-fila]")));

  const quitarVacio = () => raiz.querySelector("[data-vacio]")?.remove();

  // Añadir en la raíz
  arbol.querySelectorAll("[data-raiz]").forEach((boton) => {
    boton.addEventListener("click", () => {
      quitarVacio();
      window.htmx.ajax("POST", `${base}nuevo/`, {
        target: raiz, swap: "beforeend", values: { tipo: boton.dataset.raiz }, headers: cabeceras,
      });
    });
  });

  // Lo que hace en la página cada acción que el servidor ya ha hecho
  const aplicar = {
    arriba: (nodo) => nodo.previousElementSibling?.before(nodo),
    abajo: (nodo) => nodo.nextElementSibling?.after(nodo),
    sangrar: (nodo) => hijosDe(nodo.previousElementSibling).append(nodo),
    sacar: (nodo) => nodo.parentElement.closest(".nodo").after(nodo),
    borrar: (nodo) => nodo.remove(),
    // La línea vuelve a contar: fuera el tachado y la etiqueta, y el botón se esconde
    recuperar: (nodo) => {
      nodo.classList.remove("eliminada");
      const resumen = filaDe(nodo)?.querySelector(".col-resumen");
      resumen?.querySelector("[data-eliminada]")?.remove();
      const tachado = resumen?.querySelector("del");
      if (tachado) tachado.replaceWith(document.createTextNode(tachado.textContent));
      barra.querySelector('[data-accion="recuperar"]').hidden = true;
    },
  };

  barra.addEventListener("click", async (e) => {
    const boton = e.target.closest("[data-accion]");
    const nodo = boton?.closest(".nodo");
    if (!boton || boton.disabled || !nodo) return;  // sin fila activa, nada
    const clave = nodo.dataset.clave;
    const accion = boton.dataset.accion;
    avisar("");
    if (accion === "editar") {
      aparcar();
      window.htmx.ajax("GET", `${base}${clave}/?editar=1`, { target: filaDe(nodo), swap: "outerHTML" });
      return;
    }
    if (accion === "linea-debajo" || accion === "capitulo-debajo") {
      aparcar();
      const tipo = accion === "linea-debajo" ? "linea" : "capitulo";
      window.htmx.ajax("POST", `${base}nuevo/`, {
        target: nodo, swap: "afterend", values: { tipo, despues: clave }, headers: cabeceras,
      });
      return;
    }
    if (accion === "linea-dentro") {
      aparcar();
      window.htmx.ajax("POST", `${base}nuevo/`, {
        target: hijosDe(nodo), swap: "beforeend", values: { tipo: "linea", dentro: clave },
        headers: cabeceras,
      });
      return;
    }
    if (accion === "borrar") {
      const texto = nodo.classList.contains("capitulo")
        ? "¿Borrar el capítulo con todo lo que tiene dentro?" : "¿Borrar la línea?";
      if (window.confirmarEnPagina && !(await window.confirmarEnPagina(texto, "Sí, borrar"))) return;
    }
    const respuesta = await fetch(`${base}${clave}/${accion}/`, { method: "POST", headers: cabeceras });
    if (respuesta.status !== 204) {
      avisar((await respuesta.text()) || "No se ha podido hacer.");
      return;
    }
    if (accion === "borrar") aparcar();
    aplicar[accion](nodo);
    if (accion !== "borrar") filaDe(nodo)?.focus();
  });

  // Al aparecer una fila en edición (nueva o al pulsar editar), el foco va a su primer campo;
  // al guardarla, vuelve a la fila
  document.body.addEventListener("htmx:load", (e) => {
    const elemento = e.detail.elt;
    if (!(elemento instanceof Element) || !arbol.contains(elemento)) return;
    const editando = elemento.matches(".fila-editando") ? elemento : elemento.querySelector(".fila-editando");
    if (editando) {
      editando.querySelector("input:not([type=hidden]), select, textarea")?.focus();
    } else if (elemento.matches(".fila[data-fila]")) {
      elemento.focus();
    }
  });
  document.body.addEventListener("htmx:responseError", (e) => {
    if (arbol.contains(e.detail.target) || e.detail.target === arbol) {
      avisar(e.detail.xhr.responseText || "No se ha podido hacer.");
    }
  });
})();
