"use strict";
const $ = (selector) => document.querySelector(selector);
const fields = ["law", "process", "phase", "application_year", "load_year", "load_month", "process_date"];
const statuses = {
  running: "En curso", completed: "Prueba completa — NO es una carga real",
  failed: "Prueba detenida por error", blocked: "Bloqueada: falta evidencia de éxito",
  report_pending: "Carga LOCAL confirmada; Excel pendiente",
  interrupted: "Prueba interrumpida", pending: "Pendiente",
  succeeded: "Éxito LOCAL confirmado", unconfirmed: "Sin confirmación",
  uncertain: "Resultado LOCAL incierto",
  effect_observed: "Efecto LOCAL observado",
  timed_out: "Tiempo LOCAL agotado",
};
const stages = {
  validation: "Validación", precheck: "Preverificación local", state_update: "Actualización de estados",
  generation: "Generación en Servicios", coverage: "Cobertura local", management: "Gestión Central",
  dataset_validation: "Validación de datos locales",
  reconciliation: "Conciliación local",
  results: "Resultados", excel: "Excel",
};
let pending = null;
let current = null;
let timer = null;
let posting = false;
let viewing = 0;
let config = null;

for (let i = 1; i <= 11; i++) $("#process").add(new Option(String(i), String(i)));
["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto",
  "Septiembre", "Octubre", "Noviembre", "Diciembre"].forEach((name, i) =>
  $("#load_month").add(new Option(name, String(i + 1))));

async function api(url, payload) {
  const options = payload === undefined ? {} : {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload),
  };
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "No se pudo completar la solicitud.");
  return data;
}

function row(values) {
  const tr = document.createElement("tr");
  values.forEach((value) => {
    const td = document.createElement("td");
    td.textContent = String(value);
    tr.append(td);
  });
  return tr;
}

function render(run) {
  current = run;
  $("#run-panel").hidden = false;
  $("#run-title").textContent = `PRUEBA · Ley ${run.parameters.law} · P${run.parameters.process} · Fase ${run.parameters.phase} · ${run.id}`;
  $("#run-status").textContent =
    `${statuses[run.status]} · ${stages[run.stage]}${run.error ? " · " + run.error : ""}`;
  $("#local-database-counts").hidden = !run.local_database_counts;
  if (run.local_database_counts) {
    const counts = run.local_database_counts;
    $("#local-database-counts").textContent =
      `SQLite local · filas agregadas LOCALES: origen Servicios ${counts.source} · destino Gestión ${counts.destination} · faltantes ${counts.missing} · sobrantes ${counts.extra}. No son registros individuales ni datos Oracle.`;
  }
  const coverage = run.coverage || [];
  const coverageStatuses = {
    confirmed_data: "Con datos confirmados", confirmed_empty: "Vacío confirmado", missing: "Omitido",
  };
  $("#coverage-panel").hidden = !run.coverage;
  $("#coverage").replaceChildren(...coverage.map((item) =>
    row([item.service, coverageStatuses[item.status], item.evidence])));
  $("#jobs").replaceChildren(...run.jobs.map((job) =>
    row([job.service, stages[job.stage], statuses[job.status], job.evidence])));
  $("#events").replaceChildren(...run.events.map((event) => {
    const item = document.createElement("li");
    item.textContent = `${new Date(event.at).toLocaleTimeString("es-CL")} · ${event.detail}`;
    return item;
  }));
  const byResolution = run.parameters.phase >= 3;
  const headers = byResolution
    ? ["Cantidad", "Estado", "Resolución LOCAL", "Fecha de carga"]
    : ["Cantidad", "Proceso", "Servicio LOCAL", "Fecha de carga"];
  const heading = document.createElement("tr");
  headers.forEach((text) => {
    const th = document.createElement("th");
    th.textContent = text;
    heading.append(th);
  });
  $("#result-head").replaceChildren(heading);
  $("#results-panel").hidden = run.results.length === 0;
  $("#results").replaceChildren(...run.results.map((result) =>
    row([result.cantidad, byResolution ? result.estado : run.parameters.process,
      byResolution ? result.resolucion : result.codigo_servicio, result.fecha_carga])));
  $("#total").textContent = `Total de conteos LOCALES: ${run.results.reduce((sum, item) => sum + item.cantidad, 0)}. No acredita personas únicas.`;
  $("#excel").hidden = run.status !== "completed";
  $("#excel").href = `/api/test/runs/${run.id}/excel`;
  $("#retry").hidden = run.status !== "report_pending";
  $("#retry").disabled = posting;
  $("#verify-destination").hidden = run.status !== "uncertain";
  $("#verify-destination").disabled = posting;
  $("#review-button").disabled = posting || run.status === "running";
}

async function history() {
  const runs = await api("/api/test/runs");
  $("#test-history").replaceChildren(...runs.map((run) => {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = `${new Date(run.created_at).toLocaleString("es-CL")} · Ley ${run.parameters.law} · P${run.parameters.process} · Fase ${run.parameters.phase} · ${statuses[run.status]}`;
    button.addEventListener("click", () => watch(run.id));
    item.append(button);
    return item;
  }));
  return runs;
}

async function watch(id) {
  clearTimeout(timer);
  const token = ++viewing;
  try {
    const run = await api(`/api/test/runs/${id}`);
    if (token !== viewing) return;
    render(run);
    if (run.status === "running") timer = setTimeout(() => watch(id), 500);
    else await history();
  } catch (error) {
    $("#message").textContent = `No se puede confirmar el estado: ${error.message} Recargue la página; no reinicie la prueba a ciegas.`;
  }
}

$("#test-form").addEventListener("input", () => { pending = null; $("#review").hidden = true; });
$("#test-form").addEventListener("change", () => { pending = null; $("#review").hidden = true; });
$("#test-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if (posting || !config) return;
  pending = {
    parameters: Object.fromEntries(fields.map((id) =>
      [id, ["law", "process_date"].includes(id) ? $(`#${id}`).value : Number($(`#${id}`).value)])),
    scenario: $("#scenario").value,
  };
  $("#summary").replaceChildren();
  [...fields, "scenario"].forEach((id) => {
    const input = $(`#${id}`);
    const term = document.createElement("dt");
    term.textContent = input.closest("label").firstChild.textContent;
    const value = document.createElement("dd");
    value.textContent = input.tagName === "SELECT" ? input.selectedOptions[0].textContent : input.value;
    $("#summary").append(term, value);
  });
  $("#review").hidden = false;
});

async function submit(url, payload) {
  if (posting) return;
  posting = true;
  $("#start").disabled = true;
  $("#retry").disabled = true;
  $("#verify-destination").disabled = true;
  $("#message").textContent = "Guardando prueba local...";
  try {
    const run = await api(url, payload);
    pending = null;
    $("#review").hidden = true;
    $("#message").textContent = "Prueba local guardada. No se ejecutan cargas reales.";
    await watch(run.id);
    await history();
  } catch (error) {
    $("#message").textContent = `${error.message} Consulte el historial antes de volver a iniciar.`;
  } finally {
    posting = false;
    $("#start").disabled = false;
    $("#retry").disabled = false;
    $("#verify-destination").disabled = false;
    $("#review-button").disabled = current?.status === "running";
  }
}
$("#start").addEventListener("click", () => { if (pending) submit("/api/test/runs", pending); });
$("#retry").addEventListener("click", () => {
  if (current?.status === "report_pending") submit(`/api/test/runs/${current.id}/retry-report`, {});
});
$("#verify-destination").addEventListener("click", () => {
  if (current?.status === "uncertain") submit(`/api/test/runs/${current.id}/verify-destination`, {});
});

async function initialize() {
  try {
    config = await api("/api/test/config");
    if (config.mode !== "local_test" || config.oracle_enabled !== false) {
      throw new Error("No se pudo verificar el aislamiento del entorno.");
    }
    Object.entries(config.scenarios).forEach(([key, text]) => $("#scenario").add(new Option(text, key)));
    const runs = await history();
    $("#review-button").disabled = false;
    const latest = runs.find((run) => run.status === "running") || runs[0];
    if (latest) await watch(latest.id);
  } catch (error) {
    $("#review-button").disabled = true;
    $("#message").textContent = `No se pudo iniciar el entorno: ${error.message}`;
  }
}
initialize();
