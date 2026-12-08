// Coste por unidad del descompuesto de una propuesta, recalculado al editar rendimientos,
// factores, mermas o precios, en la tarjeta del coste (con la diferencia en % frente al precio
// del proyectista: en rojo si lo supera, en verde si no). La misma fórmula que el banco (catalogos/calculos.py): cada línea,
// factor × rendimiento × (1 + merma %) × precio a 4 decimales; las líneas sin precio cuentan 0.
(function () {
  "use strict";

  // Número escrito en español: «1.234,56», «0,36» o «0.36»
  function numero(texto) {
    var t = String(texto == null ? "" : texto).replace(/\s/g, "");
    if (!t) return null;
    if (t.indexOf(",") >= 0) t = t.replace(/\./g, "").replace(",", ".");
    var n = Number(t);
    return isFinite(n) ? n : null;
  }

  var formato = new Intl.NumberFormat("es-ES", {
    minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: "always",
  });

  function valor(fila, pre, nombre) {
    var campo = fila.querySelector('[name="' + pre + "-" + nombre + '"]');
    return campo ? campo.value : null;
  }

  // Como conector/propuestas.diferencia_pct: el coste a 2 decimales, % entero redondeado
  function diferencia(tarjeta, total) {
    var proyectista = numero(tarjeta.dataset.proyectista);
    var caja = tarjeta.querySelector("[data-con-diferencia]");
    var salida = tarjeta.querySelector("[data-diferencia]");
    if (!caja || !salida) return;
    if (proyectista === null || proyectista <= 0) { caja.hidden = true; return; }
    var coste = Math.round(total * 100) / 100;
    var bruto = (coste - proyectista) * 100 / proyectista;
    var pct = (bruto < 0 ? -1 : 1) * Math.round(Math.abs(bruto));
    salida.textContent = (pct > 0 ? "+" : pct < 0 ? "\u2212" : "") + Math.abs(pct) + " %";
    salida.classList.toggle("text-danger", pct > 0);
    salida.classList.toggle("text-success", pct <= 0);
    tarjeta.classList.toggle("border-danger", pct > 0);
    tarjeta.classList.toggle("border-success", pct <= 0);
    caja.hidden = false;
  }

  function recalcular(caja) {
    var tarjeta = document.querySelector("[data-coste-propuesta]");
    var salida = tarjeta && tarjeta.querySelector("[data-coste]");
    if (!salida) return;
    var total = 0, sinPrecio = false;
    caja.querySelectorAll("tr[data-pre]").forEach(function (fila) {
      var pre = fila.dataset.pre;
      var quitar = fila.querySelector('[name="' + pre + '-quitar"]');
      if (quitar && quitar.checked) return;
      var escrito = valor(fila, pre, "precio");
      var precio = escrito !== null ? numero(escrito) : numero(fila.dataset.precio);
      if (precio === null) { sinPrecio = true; return; }
      var factor = numero(valor(fila, pre, "factor"));
      var rendimiento = numero(valor(fila, pre, "rendimiento")) || 0;
      var merma = numero(valor(fila, pre, "merma_pct")) || 0;
      if (factor === null) factor = 1;
      total += Math.round(factor * rendimiento * (1 + merma / 100) * precio * 10000) / 10000;
    });
    salida.textContent = formato.format(total);
    diferencia(tarjeta, total);
    var aviso = tarjeta.querySelector("[data-sin-precio]");
    if (aviso) aviso.hidden = !sinPrecio;
  }

  function alCambiar(evento) {
    var caja = evento.target.closest && evento.target.closest("[data-descompuesto]");
    if (caja) recalcular(caja);
  }

  document.addEventListener("input", alCambiar);
  document.addEventListener("change", alCambiar);
})();
