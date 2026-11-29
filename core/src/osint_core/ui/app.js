"use strict";

const content = document.querySelector("#content");
const notice = document.querySelector("#notice");
const caseSelect = document.querySelector("#case-select");
const navigation = [...document.querySelectorAll("nav button")];
const pending = new Map();
let sequence = 0;
let caseId = null;
let snapshot = null;
let activePage = "overview";
let busy = false;

window.receive = ({id, value, error}) => {
    const request = pending.get(id);
    if (!request) return;
    pending.delete(id);
    if (error) request.reject(new Error(error));
    else request.resolve(value);
};

function request(action, data = {}) {
    return new Promise((resolve, reject) => {
        const id = ++sequence;
        pending.set(id, {resolve, reject});
        window.webkit.messageHandlers.core.postMessage(JSON.stringify({id, action, data}));
    });
}

function element(tag, text = "", className = "") {
    const node = document.createElement(tag);
    node.textContent = text;
    node.className = className;
    return node;
}

function button(text, callback, primary = false) {
    const node = element("button", text, primary ? "primary" : "");
    node.type = "button";
    node.onclick = () => perform(callback);
    return node;
}

function showNotice(text, success = false) {
    notice.hidden = !text;
    notice.classList.toggle("success", success);
    notice.textContent = text;
}

async function perform(callback) {
    if (busy) return;
    busy = true;
    caseSelect.disabled = true;
    showNotice("");
    try {
        await callback();
    } catch (error) {
        showNotice(error.message);
    } finally {
        caseSelect.disabled = !caseSelect.options.length || caseSelect.options[0].value === "";
        busy = false;
    }
}

function select(options) {
    const field = element("select");
    for (const [value, label] of options) {
        const option = element("option", label);
        option.value = value;
        field.append(option);
    }
    return field;
}

function panel(title, ...children) {
    const box = element("section", "", "panel");
    box.append(element("h2", title), ...children);
    return box;
}

function badge(text, tone = "") {
    return element("span", text, `badge ${tone}`);
}

function table(headers, rows, emptyText) {
    if (!rows.length) return element("p", emptyText, "muted passive");
    const wrapper = element("div", "", "table-wrap");
    const grid = element("table");
    const top = grid.createTHead().insertRow();
    for (const header of headers) top.append(element("th", header));
    const body = grid.createTBody();
    for (const values of rows) {
        const row = body.insertRow();
        for (const value of values) {
            const cell = row.insertCell();
            cell.append(value instanceof Node ? value : String(value ?? "—"));
        }
    }
    wrapper.append(grid);
    return wrapper;
}

function actions(...items) {
    const row = element("div", "", "actions");
    row.append(...items);
    return row;
}

function field(label, control) {
    const wrapper = element("label", label);
    wrapper.append(control);
    return wrapper;
}

async function refresh(preferred = caseId) {
    const cases = await request("cases");
    caseId = cases.find(item => item.id === preferred)?.id ?? cases[0]?.id ?? null;
    caseSelect.replaceChildren(...select(cases.length
        ? cases.map(item => [item.id, item.title]) : [["", "Aucun dossier"]]).options);
    caseSelect.value = caseId ?? "";
    snapshot = caseId === null ? null : await request("summary", {case: caseId});
    document.querySelector("#freshness").textContent =
        snapshot ? "Dossier " + caseId + " · " + new Date().toLocaleTimeString("fr-FR") : "";
    render();
}

function openPage(page) {
    activePage = page;
    showNotice("");
    render();
}

function overview() {
    if (!snapshot) {
        const hero = element("section", "", "hero");
        const intro = element("div");
        intro.append(element("h2", "Votre espace d’investigation"),
            element("p", "Créez un dossier pour importer vos éléments ou chargez l’exemple fictif fourni."),
            actions(button("Créer un dossier", () => openPage("cases"), true), demoButton()));
        hero.append(intro);
        content.append(hero);
        return;
    }
    const {case: dossier, audit, analysis, graph} = snapshot;
    const hero = element("section", "", "hero" + (audit.ok ? "" : " warning"));
    const intro = element("div");
    intro.append(element("span", "DOSSIER ACTIF", "eyebrow"), element("h2", dossier.title));
    if (dossier.description) intro.append(element("p", dossier.description));
    hero.append(intro, badge(audit.ok ? "Intégrité vérifiée" : "Audit à examiner", audit.ok ? "" : "warning"));
    const cards = element("div", "", "cards");
    const metrics = [
        ["ENTITÉS", audit.counts.entities, "Identifiants : " + audit.counts.identifiers],
        ["ÉVÉNEMENTS", audit.counts.events, "Dans le dossier actif"],
        ["ASSERTIONS SOURCÉES", audit.assertion_layers.evidence, "Sources : " + audit.counts.sources],
        ["HYPOTHÈSES", audit.assertion_layers.hypothesis, "Couche de travail"],
    ];
    for (const [label, value, detail] of metrics) {
        const card = element("div", "", "card");
        card.append(element("div", label, "label"), element("div", value, "value"), element("div", detail, "sub"));
        cards.append(card);
    }
    const columns = element("div", "", "columns");
    columns.append(
        panel("Recoupements", table(["Type de piste", "Résultats"], [
            ["Identités candidates", analysis.identity_candidates.length],
            ["Corroborations candidates", analysis.corroboration_candidates.length],
            ["Contradictions candidates", analysis.contradiction_candidates.length],
        ]), actions(button("Examiner les recoupements", () => openPage("analysis")))),
        panel("Événements", table(["Événement", "Date"], graph.nodes
            .filter(node => node.kind === "event").map(node => [node.label, node.starts_at]),
        "Aucun événement dans le dossier."), actions(button("Ouvrir le graphe", () => openPage("graph")))),
    );
    const raw = element("details");
    raw.append(element("summary", "Détails de l’audit SQLite"), element("pre", JSON.stringify(audit, null, 2)));
    content.append(hero, cards, columns, panel("Intégrité du dossier", raw));
}

function demoButton() {
    return button("Charger le dossier fictif", async () => {
        await refresh(await request("demo"));
        openPage("overview");
        showNotice("Dossier fictif chargé.", true);
    });
}

function casesPage() {
    const create = element("form");
    const fields = element("div", "", "fields");
    const title = element("input");
    title.required = true;
    const description = element("input");
    fields.append(field("Titre du dossier", title), field("Description", description));
    const submit = element("button", "Créer le dossier", "primary");
    create.append(fields, actions(submit, demoButton()));
    create.onsubmit = event => {
        event.preventDefault();
        perform(async () => {
            await refresh(await request("create", {title: title.value, description: description.value}));
            showNotice("Dossier créé.", true);
        });
    };
    content.append(panel("Nouveau dossier", create));
    if (!snapshot) return;
    const mode = select([["structured", "Structuré · normaliser et classifier"], ["normalized", "Normalisé · conserver les types fournis"]]);
    mode.setAttribute("aria-label", "Mode d’import");
    content.append(panel("Importer des données",
        element("p", "Sélectionnez un fichier JSONL. Les pièces référencées doivent se trouver dans son répertoire.", "muted"),
        actions(mode, button("Choisir un fichier JSONL", async () => {
            const count = await request("import", {case: caseId, structured: mode.value === "structured"});
            if (count === null) return;
            await refresh();
            showNotice(count ? `${count} enregistrements importés.` : "Ce fichier a déjà été importé dans ce mode, ou il est vide.", true);
        }, true))),
    panel("Historique des imports", table(["Fichier", "Mode", "Horodatage UTC", "SHA-256"],
        snapshot.imports.map(item => [item.filename, item.mode, item.imported_at, item.sha256]), "Aucun import.")));
}

const statuses = [
    ["unreviewed", "À examiner"], ["accepted", "Acceptée"], ["rejected", "Rejetée"], ["disputed", "Contestée"],
];

function sourcesPage() {
    const {sources, graph} = snapshot;
    content.append(panel("Sources du dossier", table(["Source", "Type", "Collecte UTC", "Pièce conservée"],
        sources.map(source => [source.title, source.source_type, source.collected_at, source.filename]), "Aucune source.")));
    const labels = new Map(graph.nodes.map(node => [node.id, node.label]));
    const assertions = graph.edges.map(edge => {
        const detail = element("details");
        const legend = element("summary");
        legend.append(element("span", `${labels.get(edge.source)} · ${edge.polarity < 0 ? "NON " : ""}${edge.predicate} · ${labels.get(edge.target)}`),
            document.createTextNode("  "), badge(edge.layer === "hypothesis" ? "Hypothèse" : "Sourcée", edge.layer === "hypothesis" ? "warning" : ""));
        const source = edge.provenance;
        const description = source ? [source.title, source.locator].filter(Boolean).join(" · ") : edge.inference.rationale;
        const form = element("form");
        const fields = element("div", "", "fields");
        const state = select(statuses);
        state.value = edge.review_status;
        const reviewer = element("input");
        reviewer.required = true;
        const note = element("input");
        fields.append(field("Statut", state), field("Identifiant du réviseur", reviewer), field("Note", note));
        form.append(fields, actions(element("button", "Enregistrer la revue")));
        form.onsubmit = event => {
            event.preventDefault();
            perform(async () => {
                await request("review", {case: caseId, key: edge.key, status: state.value, reviewer: reviewer.value, note: note.value});
                await refresh();
                showNotice("Revue enregistrée.", true);
            });
        };
        detail.append(legend, element("p", description, "muted"), form,
            table(["Horodatage UTC", "Statut", "Réviseur", "Note"], (edge.review_history ?? []).map(item =>
                [item.reviewed_at, statuses.find(([id]) => id === item.new_status)?.[1], item.reviewer, item.note]), "Aucune revue enregistrée."));
        return detail;
    });
    content.append(panel("Assertions et hypothèses", ...(assertions.length ? assertions : [element("p", "Aucune assertion.", "muted")])));
}

function analysisPage() {
    const data = snapshot.analysis;
    const matchTable = (pairs, empty) => table(["Assertions", "Sources", "Recouvrement temporel"],
        pairs.map(pair => [pair.assertions.join(" · "), pair.sources.join(" · "),
            pair.temporal_overlap === "confirmed" ? "Confirmé" : "Inconnu"]), empty);
    content.append(
        panel("Contradictions candidates", matchTable(data.contradiction_candidates, "Aucune paire contradictoire détectée.")),
        panel("Corroborations candidates", matchTable(data.corroboration_candidates, "Aucune paire corroborante détectée.")),
        panel("Identités candidates", table(["Schéma", "Identifiant normalisé", "Entités"],
            data.identity_candidates.map(item => [item.scheme, item.normalized_value, Object.keys(item.entities).join(" · ")]),
            "Aucun identifiant normalisé partagé.")),
    );
}

function svg(tag, attributes) {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
    return node;
}

function drawGraph(viewport, details, layer) {
    const graph = snapshot.graph;
    const edges = graph.edges.filter(edge => edge.layer === layer);
    const endpoints = new Set(edges.flatMap(edge => [edge.source, edge.target]));
    const nodes = graph.nodes.filter(node => endpoints.has(node.id));
    details.hidden = true;
    details.textContent = "";
    if (!nodes.length) {
        viewport.replaceChildren(element("p", "Aucune relation dans cette couche.", "muted"));
        return;
    }
    const canvas = svg("svg", {viewBox: "0 0 800 440", role: "group", "aria-label": "Graphe du dossier"});
    const positions = new Map(nodes.map((node, i) => {
        const angle = i * 2 * Math.PI / nodes.length - Math.PI / 2;
        return [node.id, [400 + 260 * Math.cos(angle), 215 + 145 * Math.sin(angle)]];
    }));
    function inspect(shape, item) {
        const show = () => {
            details.textContent = JSON.stringify(item, null, 2);
            details.hidden = false;
        };
        shape.onclick = show;
        shape.onkeydown = event => {
            if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                show();
            }
        };
    }
    const pairs = new Map();
    for (const edge of edges) {
        const key = JSON.stringify([edge.source, edge.target].sort());
        if (!pairs.has(key)) pairs.set(key, []);
        pairs.get(key).push(edge);
    }
    for (const group of pairs.values()) {
        for (const [i, edge] of group.entries()) {
            const [x, y] = positions.get(edge.source);
            const [u, v] = positions.get(edge.target);
            const curve = (i - (group.length - 1) / 2) * 38;
            const distance = Math.hypot(x - u, y - v) || 1;
            const direction = edge.source < edge.target ? 1 : -1;
            const cx = (x + u) / 2 + direction * (y - v) / distance * curve;
            const cy = (y + v) / 2 + direction * (u - x) / distance * curve;
            const path = svg("path", {
                d: edge.source === edge.target ? `M${x - 6},${y - 11} C${x - 45 - i * 8},${y - 55} ${x + 45 + i * 8},${y - 55} ${x + 6},${y - 11}` : `M${x},${y} Q${cx},${cy} ${u},${v}`,
                fill: "none", class: `graph-line ${layer} ${edge.polarity < 0 ? "negative" : ""}`,
                tabindex: "0", role: "button", "aria-label": edge.predicate,
            });
            const tip = svg("title", {});
            tip.textContent = (edge.polarity < 0 ? "NON " : "") + edge.predicate;
            path.append(tip);
            inspect(path, edge);
            canvas.append(path);
        }
    }
    for (const node of nodes) {
        const [x, y] = positions.get(node.id);
        const group = svg("g", {class: `graph-node ${node.kind}`, tabindex: "0", role: "button", "aria-label": node.label});
        const label = svg("text", {x, y: y + 31});
        label.textContent = node.label.length > 34 ? node.label.slice(0, 33) + "…" : node.label;
        group.append(svg("circle", {cx: x, cy: y, r: 13}), label);
        inspect(group, node);
        canvas.append(group);
    }
    viewport.replaceChildren(canvas);
}

function graphPage() {
    const layer = select([["evidence", "Assertions sourcées"], ["hypothesis", "Hypothèses"]]);
    layer.setAttribute("aria-label", "Couche du graphe");
    const formats = select([["json", "Graphe JSON"], ["html", "Graphe HTML"],
        ["evidence", "PyG · assertions sourcées"], ["hypothesis", "PyG · hypothèses"]]);
    formats.setAttribute("aria-label", "Format d’export");
    const viewport = element("div", "", "graph-area");
    const details = element("pre");
    layer.onchange = () => drawGraph(viewport, details, layer.value);
    drawGraph(viewport, details, layer.value);
    content.append(panel("Graphe du dossier", layer, viewport, details),
        panel("Exports", actions(formats, button("Enregistrer l’export", async () => {
            const name = await request("export", {case: caseId, format: formats.value});
            if (name) showNotice(`Export enregistré : ${name}`, true);
        }, true))));
}

function render() {
    content.replaceChildren();
    for (const item of navigation) {
        const current = item.dataset.page === activePage;
        item.classList.toggle("selected", current);
        if (current) {
            item.setAttribute("aria-current", "page");
            document.querySelector("#page-title").textContent = item.textContent;
        } else item.removeAttribute("aria-current");
    }
    if (!snapshot && !["overview", "cases"].includes(activePage)) {
        content.append(panel("Aucun dossier actif", element("p", "Créez un dossier ou chargez l’exemple fictif.", "muted"),
            actions(button("Dossiers et imports", () => openPage("cases"), true))));
        return;
    }
    ({overview, cases: casesPage, sources: sourcesPage, analysis: analysisPage, graph: graphPage})[activePage]();
}

for (const item of navigation) item.onclick = () => { if (!busy) openPage(item.dataset.page); };
caseSelect.onchange = () => perform(() => refresh(Number(caseSelect.value)));
document.querySelector("#refresh").onclick = () => perform(() => refresh());
perform(() => refresh());
