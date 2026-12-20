"""Evaluate only measured COLMAP landmarks in the selected reconstruction."""

import json
from collections import Counter, defaultdict

import numpy as np
import pycolmap as pc


def analyze(model, index, items):
    views = {}
    totals = Counter()
    for k, im in model.images.items():
        if not im.has_pose:
            continue
        source = index[im.name]["source"]
        totals[source] += 1
        cam = model.cameras[im.camera_id]
        views[k] = (
            source,
            im.projection_center(),
            im.cam_from_world().matrix(),
            cam.calibration_matrix(),
            cam.width,
            cam.height,
        )
    if not views:
        raise ValueError("No registered views")
    centers = np.array([v[1] for v in views.values()])
    origin = np.median(centers, axis=0)
    spread = max(float(np.median(np.linalg.norm(centers - origin, axis=1))), 1e-6)
    counts = Counter()
    unique = Counter()
    cells = defaultdict(list)
    for p in model.points3D.values():
        hits = []
        for e in p.track.elements:
            if e.image_id not in views:
                continue
            source, c, m, K, w, h = views[e.image_id]
            x, y, z = K @ (m[:, :3] @ p.xyz + m[:, 3])
            if z > 0 and 0 <= x < w * z and 0 <= y < h * z:
                hits.append((source, c))
        if len(hits) < 2:
            continue
        sources = {a for a, _ in hits}
        counts.update(sources)
        if len(sources) == 1:
            unique.update(sources)
        directions = np.array([c - p.xyz for _, c in hits])
        directions /= np.maximum(
            np.linalg.norm(directions, axis=1, keepdims=True), 1e-9
        )
        extent = float(
            np.degrees(np.arccos(np.clip((directions @ directions.T).min(), -1, 1)))
        )
        cells[tuple(np.floor((p.xyz - origin) / (spread * 0.35)))].append(
            (p.xyz, extent, len(hits), p.error, sources)
        )
    if not cells:
        raise ValueError("No triangulated observations in camera frustums")
    density = max(3, np.median([len(v) for v in cells.values()]))
    heat = []
    for points in sorted(cells.values(), key=len, reverse=True):
        xyz = np.mean([v[0] for v in points], axis=0)
        angle, n, error = np.median([v[1:4] for v in points], axis=0)
        good = bool(len(points) >= density and angle >= 12 and n >= 3 and error <= 2)
        heat.append(
            dict(
                xyz=xyz.tolist(),
                angle=round(float(angle), 1),
                hits=int(n),
                count=len(points),
                good=good,
                sources=sorted(set.union(*(v[4] for v in points))),
            )
        )
    for item in items:
        k = item["id"]
        item.update(registered=totals[k], landmarks=counts[k], exclusive=unique[k])
        if not totals[k]:
            item.setdefault("issue", "No registration in shared model")
        elif item["kind"] == "video" and totals[k] < 3:
            item["issue"] = "Insufficient registered frames for a tour"
        elif counts[k] and unique[k] / counts[k] < 0.02:
            item["issue"] = "Mostly shared landmarks"
    weak = next((v for v in heat if v["angle"] < 12), None)
    advice = None
    if weak:
        target = np.array(weak["xyz"])
        _, c, m, *_ = min(views.values(), key=lambda v: np.linalg.norm(target - v[1]))
        right = m[0, :3]
        side = 1 if np.dot(origin - c, right) <= 0 else -1
        advice = dict(
            position=(c + side * right * spread * 0.7).tolist(),
            target=target.tolist(),
            text=f"Try recording from the {'right' if side > 0 else 'left'} of the nearest camera, facing the amber target. Observed angle {weak['angle']}°. Check access first.",
        )
    return dict(
        cells=heat,
        observed=len(heat),
        strong=sum(v["good"] for v in heat),
        advice=advice,
        scale=spread,
        points=sum(v["count"] for v in heat),
        registered=sum(totals.values()),
    )


def build(work, index, items):
    model = pc.Reconstruction(work / "brush" / "sparse")
    result = analyze(model, index, items)
    groups = json.loads((work / "groups.json").read_text())
    result["groups"] = [
        dict(Counter(index[n]["source"] for n in names)) for names in groups.values()
    ]
    return result
