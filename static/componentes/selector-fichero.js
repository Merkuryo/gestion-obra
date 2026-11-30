// Selector de fichero en español (templates/componentes/_selector_fichero.html): enseña el
// nombre del fichero elegido o «Ningún fichero elegido».
document.addEventListener("change", (evento) => {
  const campo = evento.target;
  if (!(campo instanceof HTMLInputElement) || campo.type !== "file") return;
  const nombre = campo.closest(".selector-fichero")?.querySelector("[data-nombre-fichero]");
  if (!nombre) return;
  const ficheros = [...campo.files].map((f) => f.name);
  nombre.textContent = ficheros.length ? ficheros.join(", ") : "Ningún fichero elegido";
});
