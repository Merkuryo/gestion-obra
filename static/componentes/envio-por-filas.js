// Formularios con muchas filas editables (vistas previas de importación): en vez de un campo
// por cada dato de cada fila, se envía un único campo JSON con las filas, para no pasar del
// límite de campos por petición.
//
// <form data-envio-filas="filas"> envía en «filas» {clave de la fila: {campo: valor}} de las
// filas que el usuario ha cambiado; con data-envio-todas, de todas. Cada fila lleva
// data-fila="<clave>" y sus campos data-campo="<nombre>" (las casillas van como "on" o "").
// Los campos de las filas no se envían sueltos. Sin este script, el formulario envía todos
// los campos como siempre (el servidor entiende las dos formas).
(() => {
  const cambiado = (campo) => {
    if (campo.type === "checkbox" || campo.type === "radio") {
      return campo.checked !== campo.defaultChecked;
    }
    if (campo.tagName === "SELECT") {
      return [...campo.options].some((o) => o.selected !== o.defaultSelected);
    }
    return campo.value !== campo.defaultValue;
  };
  const valor = (campo) =>
    campo.type === "checkbox" || campo.type === "radio" ? (campo.checked ? "on" : "") : campo.value;

  document.addEventListener("submit", (evento) => {
    const formulario = evento.target;
    const nombre = formulario.dataset.envioFilas;
    if (!nombre) return;
    const todas = "envioTodas" in formulario.dataset;
    const filas = {};
    formulario.querySelectorAll("[data-fila]").forEach((fila) => {
      const campos = [...fila.querySelectorAll("[data-campo]")];
      if (todas || campos.some(cambiado)) {
        const datos = {};
        campos.forEach((c) => (datos[c.dataset.campo] = valor(c)));
        filas[fila.dataset.fila] = datos;
      }
      // Desactivados no se envían sueltos (el JSON ya los lleva)
      campos.forEach((c) => (c.disabled = true));
    });
    let oculto = formulario.querySelector(`input[type="hidden"][name="${nombre}"]`);
    if (!oculto) {
      oculto = document.createElement("input");
      oculto.type = "hidden";
      oculto.name = nombre;
      formulario.append(oculto);
    }
    oculto.value = JSON.stringify(filas);
  });

  // Al volver atrás con el navegador, la página puede venir de la caché con los campos
  // desactivados
  window.addEventListener("pageshow", () => {
    document.querySelectorAll("form[data-envio-filas] [data-campo]").forEach((c) => {
      c.disabled = false;
    });
  });
})();
