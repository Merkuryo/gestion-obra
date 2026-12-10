// Confirmación dentro de la página con el modal de templates/componentes/_confirmar.html.
// - <button type="submit" data-confirmar="¿…?" data-confirmar-si="Sí, enviar">: pide
//   confirmación antes de enviar su formulario.
// - window.confirmarEnPagina(texto, si) → Promise<boolean>, para el código propio.
(() => {
  const modal = document.getElementById("modal-confirmar");
  if (!modal || !window.bootstrap) return;
  const texto = document.getElementById("modal-confirmar-texto");
  const si = document.getElementById("modal-confirmar-si");
  const ventana = window.bootstrap.Modal.getOrCreateInstance(modal);
  let responder = null;

  window.confirmarEnPagina = (pregunta, textoSi = "Sí, continuar") => {
    texto.textContent = pregunta;
    si.textContent = textoSi;
    ventana.show();
    return new Promise((resolver) => { responder = resolver; });
  };
  si.addEventListener("click", () => {
    const r = responder;
    responder = null;
    ventana.hide();
    r?.(true);
  });
  modal.addEventListener("hidden.bs.modal", () => {
    const r = responder;
    responder = null;
    r?.(false);
  });
  modal.addEventListener("shown.bs.modal", () => si.focus());

  document.addEventListener("click", async (e) => {
    const boton = e.target.closest("[data-confirmar]");
    if (!boton || boton.dataset.confirmado) return;
    e.preventDefault();
    if (!(await window.confirmarEnPagina(boton.dataset.confirmar, boton.dataset.confirmarSi))) return;
    boton.dataset.confirmado = "1";
    const formulario = boton.form;
    if (formulario) formulario.requestSubmit(boton);
    else boton.click();
    delete boton.dataset.confirmado;
  });
})();
