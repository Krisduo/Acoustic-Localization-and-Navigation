"""Offline candidate screening with fixed tag height and no prior information."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from v1_hierarchical.paper_b import load_frozen_config, new_output, read_settings
from v1_hierarchical.replay import write_csv
from v1_hierarchical.solver import lambda_min_2x2

STATIONS = ("BS1", "BS2", "BS3", "BS4")


def vector(value, size: int, field: str) -> np.ndarray:
    raw = np.asarray(value)
    if raw.shape != (size,) or raw.dtype.kind not in "iuf" or not np.isfinite(raw).all():
        raise ValueError(f"{field} must be a finite numeric {size}-vector")
    return raw.astype(float)


def axes(direction):
    axis = vector(direction, 2, "corridor_direction_xy")
    norm = np.hypot(*axis)
    if not 0 < norm < np.inf:
        raise ValueError("A nonzero finite corridor direction is required")
    axis /= norm
    return axis, np.array([-axis[1], axis[0]])


def station_table(anchors_xyz_m):
    if not isinstance(anchors_xyz_m, dict) or set(anchors_xyz_m) != set(STATIONS):
        raise ValueError("Expected exactly the four BS1…BS4 station coordinates")
    return np.stack([vector(anchors_xyz_m[k], 3, k) for k in STATIONS])


def _subset(delta, distances, sigma, normal, threshold):
    # G uses the same horizontal, all-healthy directions as the online gate.
    # F uses the measurement-domain Jacobian and has units m^-2.
    horizontal = np.linalg.norm(delta, axis=1)
    g_min = None
    if np.all(horizontal > 0):
        u = delta / horizontal[:, None]
        g_min = lambda_min_2x2(u.T @ u)
    result = dict(lambda_min_G=g_min, lambda_min_F_m_inv2=None, rank=None,
                  sigma_cross_m=None, singular=True, degraded=True, reason="undefined_jacobian")
    if np.any(distances <= 0):
        return result, None
    whitened = (delta / distances[:, None]) / sigma[:, None]
    info = whitened.T @ whitened
    if not np.isfinite(info).all():
        raise ValueError("Nonfinite range information")
    values = np.linalg.eigvalsh(info)
    rank = int(np.linalg.matrix_rank(info, hermitian=True))
    result.update(lambda_min_F_m_inv2=max(0.0, float(values[0])), rank=rank)
    if rank < 2:
        result["reason"] = "rank_deficient"
        return result, None
    covariance = np.linalg.inv(info)
    redundancy = 1 - np.sum((whitened @ covariance) * whitened, axis=1)
    reason = ("undefined_horizontal_direction" if g_min is None else
              "weak_horizontal_geometry" if g_min < threshold else "")
    result.update(singular=False, degraded=bool(reason), reason=reason,
                  sigma_cross_m=float(np.sqrt(normal @ covariance @ normal)))
    return result, redundancy


def screen_geometry(*, anchors_xyz_m, candidates_xy_m, tag_z_m, corridor_direction_xy,
                    sigma_m, range_domain):
    """Return five rows per candidate. Missing information is represented by None."""
    xyz = station_table(anchors_xyz_m)
    z = vector([tag_z_m], 1, "tag_z_m")[0]
    axis, normal = axes(corridor_direction_xy)
    if not isinstance(candidates_xy_m, dict) or not candidates_xy_m:
        raise ValueError("Provide a nonempty map from point IDs to XY")
    if range_domain not in ("slant", "horizontal"):
        raise ValueError("range_domain must be slant or horizontal")
    if isinstance(sigma_m, dict):
        if set(sigma_m) != set(STATIONS):
            raise ValueError("Missing per-station sigma_m")
        sigma_m = [sigma_m[k] for k in STATIONS]
    elif np.isscalar(sigma_m):
        sigma_m = [sigma_m] * 4
    sigma = vector(sigma_m, 4, "sigma_m")
    if np.any(sigma <= 0):
        raise ValueError("Standard deviations must be positive")
    threshold = load_frozen_config()["geometry"]["lambda_crit"]
    rows = []
    for point_id, value in candidates_xy_m.items():
        point = vector(value, 2, "candidate XY")
        delta = point - xyz[:, :2]
        distances = np.linalg.norm(delta, axis=1)
        if range_domain == "slant":
            distances = np.hypot(distances, z - xyz[:, 2])
        for removed in (None, *STATIONS):
            keep = np.array([station != removed for station in STATIONS])
            ids = [station for station in STATIONS if station != removed]
            result, redundancy = _subset(delta[keep], distances[keep], sigma[keep], normal, threshold)
            row = dict(point_id=point_id, x_m=point[0], y_m=point[1], tag_z_m=z,
                       axis_x=axis[0], axis_y=axis[1], range_domain=range_domain,
                       removed_station=removed, stations=",".join(ids),
                       prior_mode="pure_snapshot", lambda_crit_G=threshold, **result)
            values = dict(zip(ids, redundancy)) if redundancy is not None else {}
            row.update({f"r_{station}": values.get(station) for station in STATIONS})
            if removed is None:
                baseline = row
            row["removed_r_before"] = baseline[f"r_{removed}"] if removed else None
            before, after = baseline["sigma_cross_m"], row["sigma_cross_m"]
            row["sigma_cross_ratio"] = after / before if before and after is not None else None
            rows.append(row)
    return rows


def provenance(settings, digest, *tools):
    root = Path(__file__).resolve().parents[1]
    package = root / "v1_hierarchical"
    paths = [Path(__file__).resolve(), *(Path(tool).resolve() for tool in tools),
             *sorted(package.glob("*.py")), package / "config.yaml"]
    return dict(settings=settings, settings_sha256=digest,
                source_sha256={str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
                               for p in paths})


def run_screen(config_path, output):
    settings, digest = read_settings(Path(config_path))
    rows = screen_geometry(**settings)
    metadata = provenance(settings, digest)
    metadata.update(prior_mode="pure_snapshot", measurement_only=True,
                    G="horizontal unit directions, all station health weights equal to one",
                    F="measurement domain Jacobian, inverse variance weighting, m^-2")
    destination = new_output(Path(output))
    write_csv(destination / "geometry.csv", rows)
    (destination / "metadata.json").write_text(
        json.dumps(metadata, allow_nan=False, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    run_screen(args.config, args.output)
