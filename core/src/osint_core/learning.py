"""Portable heterogeneous graph exchange and optional PyTorch Geometric adapter."""

from datetime import datetime, timezone

from .normalize import instant


EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _timestamp(value):
    """Return a microsecond count and its precision, retaining missingness."""
    if value is None:
        return 0, 0
    try:
        normalized = instant(value)
    except (ValueError, OverflowError):
        return 0, 0
    date_only = len(normalized) == 10
    if date_only:
        normalized += "T00:00:00+00:00"
    delta = datetime.fromisoformat(normalized) - EPOCH
    return (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds, 1 if date_only else 2


def exchange(graph: dict, layer: str = "evidence", *, seeds=(), hops: int = 1) -> dict:
    if layer not in ("evidence", "hypothesis"):
        raise ValueError("select exactly one layer")
    if hops < 0:
        raise ValueError("hops must be non-negative")
    edges = [edge for edge in graph["edges"] if edge["layer"] == layer]
    nodes = {node["id"]: node for node in graph["nodes"]}
    eligible = {edge[field] for edge in edges for field in ("source", "target")}
    seeds = list(seeds)
    selected = set(seeds)
    if selected:
        if selected - eligible:
            raise ValueError("seed is unavailable in the selected layer or case")
        for _ in range(hops):
            neighbors = {edge[field] for edge in edges if selected.intersection((edge["source"], edge["target"]))
                         for field in ("source", "target")}
            if neighbors <= selected:
                break
            selected.update(neighbors)
    else:
        selected = eligible
    stores = {}
    positions = {}
    for node_id, node in nodes.items():
        if node_id not in selected:
            continue
        node_type = f"{node['kind']}:{node['type']}"
        store = stores.setdefault(node_type, [])
        positions[node_id] = node_type, len(store)
        store.append(node)
    relations = {}
    for edge in edges:
        if edge["source"] not in selected or edge["target"] not in selected:
            continue
        source_type, source_index = positions[edge["source"]]
        target_type, target_index = positions[edge["target"]]
        triplet = (source_type, edge["predicate"], target_type)
        store = relations.setdefault(triplet, {"type": list(triplet), "edge_index": [[], []], "assertions": []})
        store["edge_index"][0].append(source_index)
        store["edge_index"][1].append(target_index)
        store["assertions"].append(edge)
    return {"schema": "osint-core.pyg/v1", "case": graph["case"], "layer": layer,
            "selection": {"seeds": seeds, "hops": hops}, "time_unit": "utc_microseconds",
            "dataset": {"group": graph["case"]["id"], "split": None, "labels": None},
            "node_stores": stores, "edge_stores": list(relations.values())}


def to_heterodata(payload: dict):
    """Convert an exchange payload when torch and torch_geometric are installed."""
    if payload.get("schema") != "osint-core.pyg/v1":
        raise ValueError("unsupported exchange schema")
    import torch
    from torch_geometric.data import HeteroData

    def times(rows, field):
        values = [_timestamp(row.get(field)) for row in rows]
        return torch.tensor(values, dtype=torch.long).reshape(-1, 2)

    data = HeteroData()
    for node_type, rows in payload["node_stores"].items():
        store = data[node_type]
        store.num_nodes = len(rows)
        store.starts_at = times(rows, "starts_at")
        store.ends_at = times(rows, "ends_at")
    for group in payload["edge_stores"]:
        store = data[tuple(group["type"])]
        rows = group["assertions"]
        store.edge_index = torch.tensor(group["edge_index"], dtype=torch.long)
        store.polarity = torch.tensor([row["polarity"] for row in rows], dtype=torch.long)
        store.valid_from = times(rows, "valid_from")
        store.valid_to = times(rows, "valid_to")
    return data
