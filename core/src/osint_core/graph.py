"""Case graph export with explicit evidence and hypothesis layers."""

from __future__ import annotations

import html
import json
import sqlite3
import re
from pathlib import Path


def _node_key(kind: str, row_id: int) -> str:
    return f"{kind}:{row_id}"


def export_graph(conn: sqlite3.Connection, case_id: int) -> dict:
    case = conn.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
    if case is None:
        raise ValueError(f"case {case_id} does not exist")
    nodes = []
    for row in conn.execute("SELECT * FROM entities WHERE case_id=? ORDER BY id", (case_id,)):
        nodes.append({
            "id": _node_key("entity", row["id"]), "kind": "entity", "type": row["entity_type"],
            "label": row["label"], "key": row["entity_key"], "attributes": json.loads(row["attributes_json"]),
        })
    for row in conn.execute("SELECT * FROM events WHERE case_id=? ORDER BY id", (case_id,)):
        nodes.append({
            "id": _node_key("event", row["id"]), "kind": "event", "type": row["event_type"],
            "label": row["label"], "key": row["event_key"], "starts_at": row["starts_at"],
            "ends_at": row["ends_at"], "attributes": json.loads(row["attributes_json"]),
        })
    sources = {
        row["id"]: {
            "key": row["source_key"], "type": row["source_type"], "title": row["title"], "uri": row["uri"],
            "collected_at": row["collected_at"], "sha256": row["sha256"],
            "metadata": json.loads(row["metadata_json"]),
        }
        for row in conn.execute("SELECT * FROM sources WHERE case_id=?", (case_id,))
    }
    runs = {
        row["id"]: {"key": row["run_key"], "engine": row["engine"], "engine_version": row["engine_version"]}
        for row in conn.execute("SELECT * FROM inference_runs WHERE case_id=?", (case_id,))
    }
    has_reviews = conn.execute("SELECT 1 FROM sqlite_master WHERE name='assertion_reviews'").fetchone()
    edges = []
    for row in conn.execute("SELECT * FROM assertions WHERE case_id=? ORDER BY id", (case_id,)):
        if row["object_kind"] == "literal":
            literal_id = _node_key("literal", row["id"])
            literal_value = json.loads(row["object_literal_json"])
            nodes.append({"id": literal_id, "kind": "literal", "type": "literal", "label": str(literal_value), "value": literal_value})
            target = literal_id
        else:
            target = _node_key(row["object_kind"], row["object_id"])
        edge = {
            "id": f"assertion:{row['id']}", "key": row["assertion_key"],
            "source": _node_key(row["subject_kind"], row["subject_id"]), "target": target,
            "predicate": row["predicate"], "polarity": row["polarity"], "layer": row["layer"],
            "review_status": row["review_status"], "confidence": row["confidence"],
            "valid_from": row["valid_from"], "valid_to": row["valid_to"], "created_at": row["created_at"],
        }
        if row["layer"] == "evidence":
            edge["provenance"] = {**sources[row["source_id"]], "locator": row["source_locator"]}
        else:
            parents = [
                parent[0] for parent in conn.execute(
                    """SELECT a.assertion_key FROM derivations d JOIN assertions a ON a.id=d.parent_assertion_id
                       WHERE d.hypothesis_assertion_id=? ORDER BY a.id""", (row["id"],)
                )
            ]
            edge["inference"] = {**runs[row["inference_run_id"]], "rationale": row["rationale"], "derived_from": parents}
        if has_reviews:
            edge["review_history"] = [dict(item) for item in conn.execute(
                """SELECT previous_status, new_status, reviewer, note, reviewed_at
                   FROM assertion_reviews WHERE assertion_id=? ORDER BY id""", (row["id"],)
            )]
        edges.append(edge)
    return {
        "schema": "osint-core.case-graph/v1", "case": {"id": case["id"], "title": case["title"]},
        "legend": {
            "evidence": "Claim recorded from an identified source; not automatically ground truth.",
            "hypothesis": "Derived or analyst-proposed claim; never promoted implicitly.",
        },
        "nodes": nodes, "edges": edges,
    }


def write_json(graph: dict, path: Path | str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(graph, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_html(graph: dict, path: Path | str) -> None:
    payload = json.dumps(graph, ensure_ascii=False).replace("</", "<\\/")
    title = html.escape(graph["case"]["title"])
    template = """<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'none'; base-uri 'none'; form-action 'none'">
<title>OSINT Core — __TITLE__</title>
<style>
:root{color-scheme:dark;background:#10141b;color:#e8edf5;font:14px system-ui,sans-serif}body{margin:0;display:grid;grid-template-columns:280px 1fr;height:100vh}aside{padding:18px;background:#171d27;border-right:1px solid #303a49;overflow:auto}h1{font-size:18px;margin:0 0 6px}.muted{color:#9aa8bb}.legend{margin:18px 0}.key{display:flex;gap:8px;align-items:center;margin:8px 0}.line{width:34px;border-top:3px solid #49b6a8}.line.h{border-top:3px dashed #d7a84b}label{display:block;margin:8px 0}main{position:relative;overflow:hidden}svg{width:100%;height:100%;background:#0e131a}.edge{stroke:#49b6a8;stroke-width:2}.edge.hypothesis{stroke:#d7a84b;stroke-dasharray:7 5}.edge.negative{stroke:#ef6b73}.edge-label{fill:#d6dfeb;font-size:11px;text-anchor:middle}.node circle{fill:#263447;stroke:#82aeea;stroke-width:2}.node.event circle{stroke:#56c9ad}.node.literal circle{stroke:#b58be5}.node text{fill:#eef3fa;font-size:12px;text-anchor:middle;pointer-events:none}.details{white-space:pre-wrap;font:12px ui-monospace,monospace;background:#0e131a;padding:10px;border-radius:8px;min-height:80px;overflow-wrap:anywhere}
</style></head><body><aside><h1>__TITLE__</h1><div class="muted" id="counts"></div><div class="legend"><div class="key"><span class="line"></span>Assertion sourcée</div><div class="key"><span class="line h"></span>Hypothèse</div></div><label><input id="evidence" type="checkbox" checked> Couche sourcée</label><label><input id="hypothesis" type="checkbox"> Hypothèses</label><h2>Détails</h2><div id="details" class="details">Cliquez un nœud ou une relation.</div></aside><main><svg id="canvas" viewBox="0 0 1100 760"></svg></main>
<script>const graph=__PAYLOAD__;const svg=document.querySelector('#canvas'),NS='http://www.w3.org/2000/svg';const pos=new Map();graph.nodes.forEach((n,i)=>{const a=2*Math.PI*i/graph.nodes.length,r=250+(i%3)*35;pos.set(n.id,{x:550+Math.cos(a)*r,y:380+Math.sin(a)*r})});function el(t,a={}){const e=document.createElementNS(NS,t);for(const[k,v]of Object.entries(a))e.setAttribute(k,v);return e}function show(o){document.querySelector('#details').textContent=JSON.stringify(o,null,2)}let dragged=null;svg.onpointermove=ev=>{if(!dragged)return;const pt=svg.createSVGPoint();pt.x=ev.clientX;pt.y=ev.clientY;const q=pt.matrixTransform(svg.getScreenCTM().inverse());dragged.x=q.x;dragged.y=q.y;draw()};svg.onlostpointercapture=()=>dragged=null;function draw(){svg.replaceChildren();const active=new Set;const linked=new Set;for(const e of graph.edges){linked.add(e.source);linked.add(e.target)}for(const e of graph.edges){if(!document.querySelector('#'+e.layer).checked)continue;active.add(e.source);active.add(e.target);const s=pos.get(e.source),t=pos.get(e.target);if(!s||!t)continue;const line=el('line',{x1:s.x,y1:s.y,x2:t.x,y2:t.y,class:`edge ${e.layer} ${e.polarity<0?'negative':''}`});line.onclick=()=>show(e);svg.append(line);const label=el('text',{x:(s.x+t.x)/2,y:(s.y+t.y)/2-6,class:'edge-label'});label.textContent=(e.polarity<0?'NON ':'')+e.predicate;label.onclick=()=>show(e);svg.append(label)}for(const n of graph.nodes){if(!active.has(n.id)&&linked.has(n.id))continue;const p=pos.get(n.id),g=el('g',{class:`node ${n.kind}`});g.append(el('circle',{cx:p.x,cy:p.y,r:34}));const tx=el('text',{x:p.x,y:p.y+52});tx.textContent=n.label.length>28?n.label.slice(0,27)+'…':n.label;g.append(tx);g.onclick=()=>show(n);g.onpointerdown=ev=>{show(n);dragged=p;svg.setPointerCapture(ev.pointerId)};svg.append(g)}document.querySelector('#counts').textContent=`${graph.nodes.length} nœuds · ${graph.edges.length} assertions`}document.querySelectorAll('input').forEach(x=>x.onchange=draw);draw();</script></body></html>"""
    replacements = {"__TITLE__": title, "__PAYLOAD__": payload}
    output = re.sub(r"__TITLE__|__PAYLOAD__", lambda match: replacements[match[0]], template)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(output, encoding="utf-8")

