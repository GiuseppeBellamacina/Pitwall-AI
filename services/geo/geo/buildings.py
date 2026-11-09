"""Buildings: height from OSM tags and the single extruded GLB sent to the client."""

import numpy as np

from geo.terrain import height_at


def building_height(t):
    """Building height from OSM tags: height, then levels x 3.2 m, then a default per type."""
    try:
        return float(str(t["height"]).split()[0])
    except (KeyError, ValueError):
        pass
    try:
        return float(t["building:levels"]) * 3.2
    except (KeyError, ValueError):
        return {"grandstand": 12, "house": 7, "garage": 3, "shed": 3, "apartments": 15, "industrial": 10}.get(t.get("building"), 8)


def buildings_glb(geo: dict) -> bytes:
    """Extrude all buildings into one GLB (world coords x*S, h, -y*S; no normals, client uses flat shading)."""
    import shapely
    import trimesh

    s, parts, items = geo["scale"], [], []
    to_world = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], float)  # (x, y, z) -> (x, z, -y)
    for b in geo["buildings"]:
        if len(b["pts"]) < 3:
            continue
        poly = shapely.make_valid(shapely.Polygon(np.asarray(b["pts"], float) * s))
        for p in [poly] if poly.geom_type == "Polygon" else [g for g in getattr(poly, "geoms", []) if g.geom_type == "Polygon"]:
            if p.area >= 1:
                items.append((p, max(b["h"], 3.0), np.asarray(b["pts"], float)))  # some OSM tags say height=0
    # OSM often duplicates buildings (outline + parts): drop footprints mostly covered by a taller one
    tree = shapely.STRtree([it[0] for it in items])
    drop = set()
    for i, (p, h, _) in enumerate(items):
        for j in tree.query(p):
            if j != i and j not in drop and (items[j][1], -j) > (h, -i) and p.intersection(items[j][0]).area > 0.6 * p.area:
                drop.add(i)
                break
    for i, (p, h, pts) in enumerate(items):
        if i in drop:
            continue
        # base on the lowest ground under the footprint, reaching the highest (sloped sites like Monaco)
        ground = height_at(geo["terrain"], pts[:, 0], pts[:, 1])
        base, rise = (
            float(ground.min()) - 2.0,
            min(float(ground.max() - ground.min()), 15.0),
        )  # buried 2 m: client reshapes terrain near roads
        m = trimesh.creation.extrude_polygon(p, h + rise + 2.0)
        m.apply_transform(to_world)
        m.apply_translation([0, base, 0])
        parts.append(m)
    mesh = trimesh.util.concatenate(parts)
    return trimesh.Scene({"buildings": mesh}).export(file_type="glb", include_normals=False)
