// Filtro por tipo de cambio en las tablas de comparación (actualizar mediciones y comparar
// versiones). Cada botón [data-filtro] de un [data-filtros="<id de la tabla>"] deja a la vista
// solo las filas ([data-tipos], con los tipos separados por espacios) que tienen ese tipo;
// «todas» las enseña todas. La cabecera de un capítulo ([data-cabecera="<grupo>"]) se oculta si
// no le queda ninguna fila a la vista ([data-grupo="<grupo>"]); el total no se toca. Solo
// oculta filas: las casillas marcadas o desmarcadas siguen como estén y se envían igual. Sin
// este script se ven todas.
(() => {
  document.querySelectorAll("[data-filtros]").forEach((grupo) => {
    const tabla = document.getElementById(grupo.dataset.filtros);
    if (!tabla) return;
    const vacio = tabla.querySelector("[data-sin-filas]");
    grupo.addEventListener("click", (e) => {
      const boton = e.target.closest("[data-filtro]");
      if (!boton) return;
      const filtro = boton.dataset.filtro;
      let vistas = 0;
      tabla.querySelectorAll("[data-tipos]").forEach((fila) => {
        const ver = filtro === "todas" || fila.dataset.tipos.split(" ").includes(filtro);
        fila.hidden = !ver;
        if (ver) vistas += 1;
      });
      if (vacio) vacio.hidden = vistas > 0;
      tabla.querySelectorAll("[data-cabecera]").forEach((cabecera) => {
        const clave = cabecera.dataset.cabecera;
        cabecera.hidden = !tabla.querySelector(`[data-grupo="${clave}"]:not([hidden])`);
      });
      grupo.querySelectorAll("[data-filtro]").forEach((b) => {
        const activo = b === boton;
        b.classList.toggle("active", activo);
        b.setAttribute("aria-pressed", activo ? "true" : "false");
      });
    });
  });
})();
