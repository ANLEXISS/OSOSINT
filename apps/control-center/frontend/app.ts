export {};
type JsonRecord = Record<string, any>;
type Check = { name: string; state: string; detail: unknown };
type Observation = { state: string; reason: string; checks: Check[]; snapshot: JsonRecord; csrf: string; settings: Record<string, number>; server_time: number };
type EventRow = { timestamp: number; severity: string; kind: string; detail: unknown };
const titles: Record<string, string> = { overview: 'Vue d’ensemble', tor: 'Passerelle Tor', firewall: 'Confinement et pare-feu', network: 'Réseau', events: 'Alertes et historique', settings: 'Configuration' };
const labels: Record<string, string> = { ok: 'Vérifié', operational: 'Opérationnel', partial: 'Partiellement opérationnel', unavailable: 'Indisponible', critical: 'Critique', warning: 'À vérifier', unknown: 'Indéterminé', info: 'Information' };
const checkNames: Record<string, string> = { rules_host: 'Garde du compte OSINT sur l’hôte', 'rules_osint-collect': 'Règles du domaine de collecte', 'rules_osint-tor-gw': 'Règles de la passerelle Tor', 'network_osint-collect': 'Namespace de collecte', 'network_osint-tor-gw': 'Namespace de la passerelle', configuration: 'Intégrité des configurations', leak_test: 'Dernier test de non-contournement', tor: 'Disponibilité de Tor', 'isolation_osint-collect': 'Isolation IP du domaine de collecte', 'isolation_osint-tor-gw': 'Isolation IP de la passerelle', postboot: 'Validation après redémarrage', metrics: 'Disponibilité des mesures', tor_restart: 'Redémarrage de Tor', blocked_traffic: 'Paquets rejetés', settings_updated: 'Seuils modifiés' };
let page = 'overview';
let renderedPage = '';
let state: Observation | null = null;
let events: EventRow[] = [];
let loading = false;
let trafficHistory: { time: number; rx: number; tx: number }[] = [];
let previousTraffic: { time: number; rx: number; tx: number } | null = null;
const $ = (id: string): HTMLElement => document.getElementById(id)!;
function element(tag: string, text?: string, className?: string): HTMLElement {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
}
function badge(status: string, text?: string): HTMLElement { return element('span', text || labels[status] || status, 'badge ' + status); }
function formatTime(timestamp: number): string { return timestamp ? new Date(timestamp * 1000).toLocaleString('fr-FR') : 'Indisponible'; }
function bytes(value: number): string {
    if (!Number.isFinite(value)) return 'Indisponible';
    const units = ['o', 'Ko', 'Mo', 'Go'];
    let unit = 0;
    while (value >= 1024 && unit < units.length - 1) { value /= 1024; unit++; }
    return value.toLocaleString('fr-FR', { maximumFractionDigits: 1 }) + ' ' + units[unit];
}
function panel(title: string): HTMLElement {
    const node = element('div', undefined, 'panel');
    node.append(element('h2', title));
    return node;
}
function details(title: string, value: unknown): HTMLElement {
    const node = element('details');
    node.append(element('summary', title), element('pre', typeof value === 'string' ? value : JSON.stringify(value, null, 2)));
    return node;
}
function table(headers: string[], rows: (string | HTMLElement)[][]): HTMLElement {
    const node = element('table');
    const head = element('tr');
    headers.forEach(value => head.append(element('th', value)));
    const thead = element('thead'); thead.append(head); node.append(thead);
    const body = element('tbody');
    rows.forEach(values => {
        const row = element('tr');
        values.forEach(value => { const cell = element('td'); cell.append(typeof value === 'string' ? document.createTextNode(value) : value); row.append(cell); });
        body.append(row);
    });
    node.append(body); return node;
}
function checks(items: Check[]): HTMLElement {
    const node = element('div');
    items.forEach(item => {
        const row = element('div', undefined, 'check');
        const content = element('div', checkNames[item.name] || item.name);
        if (item.name === 'leak_test' && typeof item.detail === 'object' && item.detail !== null) content.append(element('small', formatTime((item.detail as JsonRecord).timestamp)));
        row.append(content, badge(item.state)); node.append(row);
    });
    return node;
}
function addCard(parent: HTMLElement, title: string, value: string, subtitle: string): void {
    const card = element('div', undefined, 'card');
    card.append(element('div', title, 'label'), element('div', value, 'value'), element('div', subtitle, 'sub')); parent.append(card);
}
function torPanel(snapshot: JsonRecord): HTMLElement {
    const node = panel('Interfaces de la passerelle Tor');
    const tor = snapshot.tor || {};
    node.append(table(['Interface', 'Adresse locale', 'État'], [['SOCKS', '10.77.0.1 · 9050', badge(tor.listeners?.['9050'] === true ? 'ok' : tor.listeners?.['9050'] === false ? 'critical' : 'unknown')], ['TransPort', '10.77.0.1 · 9040', badge(tor.listeners?.['9040'] === true ? 'ok' : tor.listeners?.['9040'] === false ? 'critical' : 'unknown')], ['DNS', '10.77.0.1 · 5353 / UDP', badge(tor.listeners?.['5353'] === true ? 'ok' : tor.listeners?.['5353'] === false ? 'critical' : 'unknown')]]));
    return node;
}
function traffic(snapshot: JsonRecord): void {
    if (!snapshot.collected_at || previousTraffic?.time === snapshot.collected_at) return;
    const link = snapshot.networks?.['osint-tor-gw']?.links?.find((entry: JsonRecord) => entry.ifname === 'tap0');
    const stats = link?.stats64 || link?.stats;
    if (!stats) return;
    const sample = { time: snapshot.collected_at, rx: stats.rx.bytes, tx: stats.tx.bytes };
    if (previousTraffic && sample.time > previousTraffic.time && sample.rx >= previousTraffic.rx && sample.tx >= previousTraffic.tx) {
        const elapsed = sample.time - previousTraffic.time;
        trafficHistory.push({ time: sample.time, rx: (sample.rx - previousTraffic.rx) / elapsed, tx: (sample.tx - previousTraffic.tx) / elapsed });
        trafficHistory = trafficHistory.slice(-40);
    }
    previousTraffic = sample;
}
function chartPanel(): HTMLElement {
    const node = panel('Trafic de la liaison Tor');
    if (trafficHistory.length < 2) { node.append(element('div', 'Acquisition des mesures de débit. Deux intervalles de collecte sont nécessaires.', 'empty')); return node; }
    const canvas = document.createElement('canvas'); canvas.width = 900; canvas.height = 200;
    canvas.setAttribute('role', 'img');
    const last = trafficHistory[trafficHistory.length - 1];
    canvas.setAttribute('aria-label', `Débit entrant ${bytes(last.rx)} par seconde, sortant ${bytes(last.tx)} par seconde`);
    node.append(canvas);
    const context = canvas.getContext('2d')!;
    const maximum = Math.max(...trafficHistory.map(sample => Math.max(sample.rx, sample.tx)), 1024);
    context.strokeStyle = '#24354b'; context.lineWidth = 1;
    for (let line = 0; line < 4; line++) { const y = 20 + line * 50; context.beginPath(); context.moveTo(0, y); context.lineTo(900, y); context.stroke(); }
    for (const [key, color] of [['rx', '#65d8c0'], ['tx', '#789dec']]) {
        context.strokeStyle = color; context.lineWidth = 2.5; context.beginPath();
        trafficHistory.forEach((sample, index) => { const x = index / (trafficHistory.length - 1) * 900; const y = 180 - (sample[key as 'rx' | 'tx'] / maximum) * 155; if (index === 0) context.moveTo(x, y); else context.lineTo(x, y); }); context.stroke();
    }
    const legend = element('div', undefined, 'legend'); legend.append(element('span', 'Entrant · ' + bytes(last.rx) + '/s'), element('span', 'Sortant · ' + bytes(last.tx) + '/s')); node.append(legend);
    return node;
}
function renderOverview(container: HTMLElement, observation: Observation): void {
    const snapshot = observation.snapshot;
    const hero = element('div', undefined, 'hero ' + observation.state);
    const text = element('div');
    text.append(element('span', 'ÉTAT DU CONFINEMENT OSINT', 'eyebrow'), element('h2', observation.state === 'ok' ? 'Conformité vérifiée' : labels[observation.state]), element('p', observation.reason + '. Collecte ' + formatTime(snapshot.collected_at) + '.'));
    hero.append(text, badge(observation.state)); container.append(hero);
    const cards = element('div', undefined, 'cards');
    addCard(cards, 'PASSERELLE TOR', labels[snapshot.tor?.state || 'unknown'], 'Bootstrap ' + (snapshot.tor?.bootstrap ?? 'indéterminé') + ' %');
    addCard(cards, 'RÈGLES DE CONFINEMENT', observation.checks.filter(item => item.name.startsWith('rules_') && item.state === 'ok').length + ' / 3', 'Hôte · collecte · passerelle');
    addCard(cards, 'DERNIER TEST DE FUITE', snapshot.validation?.status || 'Indéterminé', formatTime(snapshot.validation?.mtime));
    const critical = observation.checks.filter(item => item.state === 'critical').length;
    addCard(cards, 'CONTRÔLES CRITIQUES', String(critical), observation.checks.length + ' contrôles évalués'); container.append(cards);
    const columns = element('div', undefined, 'columns');
    columns.append(chartPanel(), torPanel(snapshot)); container.append(columns);
    const bottom = element('div', undefined, 'columns');
    const confinement = panel('Vérifications du domaine de collecte'); confinement.append(checks(observation.checks.filter(item => !item.name.endsWith('.service'))));
    const recent = panel('Derniers événements'); recent.append(eventTable(events.slice(0, 7))); bottom.append(confinement, recent); container.append(bottom);
}
function eventTable(rows: EventRow[]): HTMLElement {
    if (!rows.length) return element('div', 'Aucun événement enregistré.', 'empty');
    return table(['Heure', 'Événement', 'État'], rows.map(row => [formatTime(row.timestamp), checkNames[row.kind] || row.kind, badge(row.severity)]));
}
function render(): void {
    if (!state) return;
    const content = $('content');
    const samePage = renderedPage === page;
    const scrollPosition = samePage ? window.scrollY : 0;
    const detailKey = (node: HTMLDetailsElement): string =>
        (node.closest('.panel')?.querySelector('h2')?.textContent || '') + '|' + (node.querySelector('summary')?.textContent || '');
    const expanded = new Set(Array.from(content.querySelectorAll<HTMLDetailsElement>('details[open]')).map(detailKey));
    content.replaceChildren();
    $('page-title').textContent = titles[page];
    $('freshness').textContent = state.snapshot.collected_at ? 'Mesures · ' + new Date(state.snapshot.collected_at * 1000).toLocaleTimeString('fr-FR') : 'Mesures indisponibles';
    $('clock').textContent = formatTime(state.server_time);
    $('alert-count').textContent = String(state.checks.filter(item => ['critical', 'warning'].includes(item.state)).length || '');
    const snapshot = state.snapshot;
    if (page === 'overview') renderOverview(content, state);
    if (page === 'tor') {
        const node = panel('État observé de Tor'); node.append(badge(snapshot.tor?.state || 'unknown'), element('p', 'Bootstrap ' + (snapshot.tor?.bootstrap ?? 'indéterminé') + ' %. Démarrage ' + (snapshot.tor?.started_at || 'indisponible') + '.', 'muted'), element('p', snapshot.tor?.circuits_reason || 'Circuits indéterminés.', 'muted'));
        const incident = events.find(event => (event.kind === 'tor' || event.kind === 'tor_restart') && event.severity !== 'info');
        const reconnect = events.find(event => event.kind === 'tor_restart' || (event.kind === 'tor' && (event.detail as JsonRecord)?.state === 'ok'));
        const start = Number(snapshot.services?.['osint-tor-gateway.service']?.ActiveEnterTimestampMonotonic);
        if (start && snapshot.uptime_seconds) node.append(element('p', 'Temps de fonctionnement · ' + Math.max(0, Math.floor((snapshot.uptime_seconds - start / 1000000) / 60)) + ' min', 'muted'));
        node.append(element('p', 'Dernier incident observé · ' + (incident ? formatTime(incident.timestamp) : 'Aucun incident enregistré'), 'muted'), element('p', 'Dernière reprise observée · ' + (reconnect ? formatTime(reconnect.timestamp) : 'Indéterminée'), 'muted'));
        content.append(node, torPanel(snapshot));
        const circuitPanel = panel('Circuits Tor');
        if (snapshot.tor?.circuits) circuitPanel.append(table(['Circuit', 'État'], snapshot.tor.circuits.map((circuit: JsonRecord) => [circuit.id, circuit.state])));
        else circuitPanel.append(element('p', 'État indéterminé · ' + (snapshot.tor?.circuits_reason || 'Mesures absentes'), 'muted'));
        const control = snapshot.tor?.control;
        if (control?.available) circuitPanel.append(element('p', 'Octets Tor reçus / émis · ' + bytes(control.bytes_read) + ' / ' + bytes(control.bytes_written), 'muted'), details('Connexions relais par état', control.connection_states));
        content.append(circuitPanel);
        const connections = panel('Connexions de la passerelle'); connections.append(element('pre', snapshot.networks?.['osint-tor-gw']?.connections ?? 'Indisponibles')); content.append(connections);
        const errors = panel('Erreurs Tor récentes'); errors.append(element('pre', snapshot.tor?.errors?.join('\n') || 'Aucune erreur dans la fenêtre de journal observée.')); content.append(errors);
    }
    if (page === 'firewall') {
        const node = panel('Conformité au modèle de référence'); node.append(checks(state.checks.filter(item => item.name.startsWith('rules_') || ['configuration', 'leak_test'].includes(item.name))), element('p', 'Les compteurs et les identifiants techniques de règles sont exclus de la comparaison. Le modèle est enregistré à partir de l’état validé. Une conformité actuelle ne remplace pas un test de sortie récent.', 'muted')); content.append(node);
        Object.entries(snapshot.networks || {}).forEach(([name, data]) => {
            const network = data as JsonRecord; const displayedRules = network.display_rules || network.rules; const rules = displayedRules?.nftables || [];
            const panelNode = panel(name === 'host' ? 'Pare-feu du réseau administratif' : name);
            const chains = rules.filter((item: JsonRecord) => item.chain).map((item: JsonRecord) => [item.chain.table, item.chain.name, item.chain.hook || '—', item.chain.policy || '—']);
            panelNode.append(table(['Table', 'Chaîne', 'Hook', 'Politique'], chains));
            rules.filter((item: JsonRecord) => item.counter).forEach((item: JsonRecord) => panelNode.append(element('p', item.counter.name + ' · ' + item.counter.packets + ' paquets · ' + bytes(item.counter.bytes), 'muted')));
            panelNode.append(details('Règles actives', displayedRules ?? 'Indisponibles')); content.append(panelNode);
        });
    }
    if (page === 'network') {
        const services = panel('Accès administratif et services'); services.append(checks(state.checks.filter(item => item.name.endsWith('.service')))); content.append(services);
        Object.entries(snapshot.networks || {}).forEach(([name, value]) => {
            const network = value as JsonRecord; const node = panel(name === 'host' ? 'Réseau d’administration' : 'Collecte · ' + name);
            const rows = (network.links || []).map((link: JsonRecord) => {
                const statistics = link.stats64 || link.stats;
                return [link.ifname, link.operstate || '—', (link.addr_info || []).map((address: JsonRecord) => address.local + '/' + address.prefixlen).join(', '), statistics ? bytes(statistics.rx.bytes) + ' / ' + bytes(statistics.tx.bytes) : '—'];
            });
            node.append(table(['Interface', 'Lien', 'Adresse', 'Reçu / émis'], rows), details('Routes et passerelles', network.routes ?? 'Indisponibles'), details('Connexions et processus', network.connections ?? 'Indisponibles')); content.append(node);
        });
        const dns = panel('Résolveurs DNS'); dns.append(details('Administration', snapshot.resolvers?.administration ?? 'Indisponible'), details('Collecte OSINT', snapshot.resolvers?.collection ?? 'Indisponible')); content.append(dns);
    }
    if (page === 'events') {
        const node = panel('Historique local'); node.append(eventTable(events));
        events.slice(0, 30).forEach(event => node.append(details(formatTime(event.timestamp) + ' · ' + (checkNames[event.kind] || event.kind), event.detail))); content.append(node);
    }
    if (page === 'settings') renderSettings(content);
    if (snapshot.errors?.length) { const errors = panel('Limites de collecte'); errors.append(details('Sources indisponibles', snapshot.errors)); content.append(errors); }
    if (samePage) {
        content.querySelectorAll<HTMLDetailsElement>('details').forEach(node => { node.open = expanded.has(detailKey(node)); });
    }
    renderedPage = page;
    requestAnimationFrame(() => window.scrollTo(0, scrollPosition));
}
function renderSettings(container: HTMLElement): void {
    const node = panel('Seuils de supervision');
    const form = document.createElement('form'); const fields = element('div', undefined, 'fields');
    const names: Record<string, string> = { stale_seconds: 'Péremption des mesures (secondes)', test_max_age: 'Âge maximal du test de fuite (secondes)', blocked_threshold: 'Seuil de paquets rejetés par intervalle', retention_days: 'Conservation des événements (jours)' };
    Object.entries(names).forEach(([key, name]) => { const label = element('label', name); const input = document.createElement('input'); input.name = key; input.type = 'number'; input.required = true; input.value = String(state!.settings[key]); label.append(input); fields.append(label); });
    const actions = element('div', undefined, 'settings-actions'); const button = element('button', 'Enregistrer'); const status = element('span'); actions.append(button, status); form.append(fields, actions);
    form.onsubmit = async event => {
        event.preventDefault(); const values: Record<string, number> = {}; new FormData(form).forEach((value, key) => { values[key] = Number(value); });
        try { await api('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': state!.csrf }, body: JSON.stringify(values) }); status.textContent = 'Seuils enregistrés'; }
        catch (error) { status.textContent = String(error); }
    };
    node.append(form, element('p', 'Ces paramètres ajustent les alertes et la conservation de l’historique. La référence du confinement est gérée par l’administrateur dans la configuration système.', 'muted')); container.append(node);
}
async function api(url: string, options?: RequestInit): Promise<any> {
    const response = await fetch(url, { ...options, credentials: 'same-origin' });
    if (response.status === 401) { $('login').hidden = false; $('application').hidden = true; throw new Error('Authentification requise'); }
    if (!response.ok) { const error = await response.json(); throw new Error(error.detail || 'Erreur de supervision'); }
    return response.json();
}
async function refresh(): Promise<void> {
    if (loading) return;
    loading = true;
    try {
        const observation = await api('/api/state'); const rows = await api('/api/events');
        state = observation; events = rows; traffic(state!.snapshot);
        $('login').hidden = true; $('application').hidden = false; $('connection-error').hidden = true;
        if (page !== 'settings' || document.activeElement?.tagName !== 'INPUT') render();
    } catch (error) {
        if (!$('application').hidden) {
            state = { state: 'unknown', checks: [], snapshot: {}, reason: 'L’API de supervision est indisponible', csrf: '', settings: state?.settings || {}, server_time: Date.now() / 1000 };
            $('connection-error').hidden = false; $('connection-error').textContent = 'Données indisponibles. Les anciens états ont été retirés.'; render();
        }
    } finally { loading = false; }
}
($('login-form') as HTMLFormElement).onsubmit = async event => {
    event.preventDefault(); $('login-error').textContent = '';
    try {
        await api('/api/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ password: ($('password') as HTMLInputElement).value }) });
        ($('password') as HTMLInputElement).value = ''; await refresh();
    } catch (error) { $('login-error').textContent = String(error); }
};
document.querySelectorAll<HTMLButtonElement>('nav button').forEach(button => { button.onclick = () => { page = button.dataset.page!; document.querySelectorAll('nav button').forEach(item => item.classList.toggle('selected', item === button)); render(); }; });
$('refresh').onclick = refresh;
$('logout').onclick = async () => { try { await api('/api/logout', { method: 'POST', headers: { 'X-CSRF-Token': state?.csrf || '' } }); } finally { state = null; $('login').hidden = false; $('application').hidden = true; } };
refresh(); setInterval(refresh, 5000);
