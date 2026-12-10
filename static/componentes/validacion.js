// Mensajes de la validación del navegador (campos obligatorios, correo…) en español, pida lo que
// pida el navegador. El servidor valida igualmente: esto solo cambia el texto del aviso.
(function () {
  function mensaje(campo) {
    const v = campo.validity;
    if (v.valueMissing) {
      if (campo.type === "checkbox") return "Marca esta casilla para seguir.";
      if (campo.tagName === "SELECT") return "Elige una opción.";
      return "Este campo es obligatorio.";
    }
    if (v.typeMismatch && campo.type === "email") return "Escribe un correo electrónico válido.";
    if (v.tooLong) return "El texto es demasiado largo.";
    if (v.tooShort) return "Escribe al menos " + campo.minLength + " caracteres.";
    if (v.rangeUnderflow || v.rangeOverflow) return "El valor está fuera del rango permitido.";
    return "El valor no es válido.";
  }

  document.addEventListener("invalid", function (evento) {
    const campo = evento.target;
    if (typeof campo.setCustomValidity !== "function") return;
    campo.setCustomValidity("");
    if (!campo.validity.valid) campo.setCustomValidity(mensaje(campo));
  }, true);

  function limpiar(evento) {
    if (typeof evento.target.setCustomValidity === "function") evento.target.setCustomValidity("");
  }
  document.addEventListener("input", limpiar, true);
  document.addEventListener("change", limpiar, true);
})();
