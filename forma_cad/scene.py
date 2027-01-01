"""Parametric scene model — the Tinkercad-style editable source of truth.

A project is an ordered list of Features. Each Feature is either a PRIMITIVE
(box / cylinder / sphere / cone / grommet — a parametric solid with editable
params + a transform + a combine mode) or a MODIFIER (pushpull / fillet /
chamfer / shell — acts on the running shape). New face modifiers carry a
persisted source-feature role; legacy documents keep their old fingerprint.

The whole part is produced by evaluate(): start empty, apply each feature in
order. Nothing is "baked": editing any feature's numbers and re-evaluating
rebuilds the part, so every piece stays editable forever. scene.json holds the
features; the STEP + GLB are derived artifacts, regenerated after every change.

Replay caching: evaluate() memoizes the intermediate shape at every feature
index. Editing feature N only re-evaluates N..end from the cached shape at N-1.
The cache is invalidated on any reorder/delete/insert/parameter change.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import sys
from collections import ChainMap, Counter
from dataclasses import asdict, dataclass, field, fields, replace

import numpy as np

from . import catalogue, geometry, ops, regen, stop
from .catalogue import BOOL_MODE as _BOOL_MODE, JOINTS, MODIFIERS, PRIMITIVES  # noqa: F401 — read from here too
from .errors import InputError, OpError

COMBINE_MODES = frozenset(_BOOL_MODE)

_UNSET = object()


# ---------------------------------------------------------------------------
# replay cache: memoize intermediate shapes by feature-stack prefix
# ---------------------------------------------------------------------------
def _feature_digest(feat: Feature) -> str:
    """Hash the substantive fields of a feature for cache-key stability.
    Skips the id (auto-generated, not meaningful for geometry identity)
    but includes type, params, transform, mode, target, children so that
    any property edit changes the digest."""
    h = hashlib.sha256()
    h.update(feat.type.encode())
    h.update(json.dumps(feat.params, sort_keys=True, default=str).encode())
    h.update(json.dumps(feat.transform, sort_keys=True, default=str).encode())
    h.update(feat.mode.encode())
    if feat.target:
        h.update(json.dumps(feat.target, sort_keys=True, default=str).encode())
    if feat.children:
        h.update("".join(sorted(feat.children)).encode())
    return h.hexdigest()


def _compute_digests(features: list[Feature]) -> list[str]:
    """Pre-compute the feature digest for every index once."""
    return [_feature_digest(f) for f in features]


# The HTTP service constructs a fresh Project per request, so the cache must
# outlive Project instances to be worth anything: one shared dict per project,
# keyed here by (forma_root, name). Keys inside each cache are content-addressed
# digest chains, so a stale entry can never match changed geometry — the
# registry only needs bounding, not precise cross-instance invalidation.
_CACHE_REGISTRY: dict[tuple[str, str], dict] = {}
_CACHE_MAX_ENTRIES = 512


def delete_project(forma_root: str, name: str) -> None:
    """Remove a project directory entirely (features, STEP, history, imports)
    and drop its replay cache. The realpath guard means even a hand-crafted
    name can never delete anything outside projects/."""
    root = os.path.realpath(os.path.join(forma_root, "projects"))
    target = os.path.realpath(os.path.join(root, name))
    if target == root or not target.startswith(root + os.sep):
        raise ValueError(f"project escapes projects root: {name!r}")
    if not os.path.isdir(target):
        raise ValueError(f"no such project: {name!r}")
    shutil.rmtree(target)
    _CACHE_REGISTRY.pop((forma_root, name), None)


@dataclass
class Feature:
    id: str
    type: str
    params: dict = field(default_factory=dict)
    transform: dict = field(default_factory=dict)   # {pos:[x,y,z], rot:{axis:[..],angle_deg:..}}
    mode: str = "add"                                # add | cut | intersect (primitives)
    target: dict | None = None                      # legacy selector/fingerprint + topologyRef
    children: list | None = None                    # child feature ids (for group type)
    name: str | None = None                         # user label, geometry-neutral
    # A fillet or chamfer saved before 2026-12-22 was built at a smaller size when the one it
    # records did not fit. Those keep replaying that way; a new one is refused instead.
    shrink: bool = False


_FEATURE_FIELDS = {f.name for f in fields(Feature)}


def feature_from_dict(data: dict, warnings: list | None = None) -> Feature:
    """A Feature from a file or a history snapshot. An older or hand-written file may carry keys
    GaryCAD does not know: it still opens, and `warnings` says what was ignored."""
    kept = {key: value for key, value in data.items() if key in _FEATURE_FIELDS}
    kept.setdefault("shrink", data.get("type") in ("fillet", "chamfer"))
    feat = Feature(**kept)
    if warnings is not None:
        unknown = sorted(set(data) - _FEATURE_FIELDS)
        if unknown:
            warnings.append(f"{feat.id}: ignored unknown {', '.join(map(repr, unknown))}")
        warnings.extend(f"{feat.id}: {problem}"
                        for problem in catalogue.feature_warnings(feat.type, feat.params, feat.transform))
    return feat


# ---------------------------------------------------------------------------
# evaluation
# ---------------------------------------------------------------------------
def _make_primitive_shape(feat: Feature):
    """The bare solid of one primitive, before its transform."""
    try:
        return _build_primitive(feat)
    except OpError:
        raise
    except Exception as exc:  # noqa: BLE001 — bad numbers reach the kernel in many shapes; the caller gets one
        raise OpError(f"could not build the {feat.type}: {exc}",
                      hint="Check its sizes and points, or start from the shape's defaults.") from exc


def _build_primitive(feat: Feature):
    if feat.type == "script":
        from . import script_step
        return script_step.shape(feat.params)
    if feat.type == "import":
        from . import mesh_import
        from .paths import DATA_ROOT
        # `source` is relative to DATA_ROOT (that is where projects/ lives). Deriving a
        # root from this module's location instead resolves it under the read-only
        # install tree and every import fails in the packaged app — see paths.py.
        shape, _watertight = mesh_import.load_import_shape(
            DATA_ROOT, feat.params["source"], feat.params.get("remesh_tris"),
        )
        return shape
    if feat.type == "grommet":
        from . import templates
        keys = {p["key"] for p in templates.GROMMET_PARAMS}
        return templates.grommet(**{k: v for k, v in feat.params.items() if k in keys})
    if feat.type in ("torpedo", "teardrop", "ogive", "airfoil", "light_bezel"):
        # WO-39 streamlined shapes + the bezel template: same pattern as grommet —
        # the schema's keys are the accepted kwargs, anything else is dropped.
        from . import templates
        fn = getattr(templates, feat.type)
        schema = {p["key"] for p in templates.PARAMETRIC_SCHEMAS[feat.type]}
        return fn(**{k: v for k, v in feat.params.items() if k in schema})
    if feat.type == "text":
        from . import lettering
        return lettering.solid(feat.params, cut=feat.mode == "cut")
    if feat.type == "revolve":
        from . import templates
        return templates.revolve_profile(points=feat.params.get("points"),
                                         angle=feat.params.get("angle", 360.0))
    if feat.type == "sketch":
        from . import templates
        return templates.make_sketch_solid(feat.params)
    # A file on disk may carry a parameter GaryCAD does not know (load() warned about it).
    known = ops.PRIMITIVE_PARAMS.get(feat.type)
    params = feat.params if known is None else {k: v for k, v in feat.params.items() if k in known}
    return ops.make_primitive(feat.type, params, stored=True)


def _apply_transform(shape, transform: dict):
    if not transform:
        return shape
    return ops.transform_shape(
        shape,
        translate=transform.get("pos"),
        rotate=transform.get("rot"),
        scale=transform.get("scale"),
        mirror=transform.get("mirror"),
    )


def _source_shape_for_ref(features: list[Feature], current_index: int, origin: str, cache: dict | None = None):
    """Rebuild the feature that owns a topology role.

    Primitive roles are resolved against that primitive alone, so reordering an
    unrelated feature cannot change its coordinate frame. A role generated by a
    modifier uses the prefix through that modifier. The origin must precede the
    consumer, which makes a broken reorder fail explicitly.
    """
    for index, candidate in enumerate(features[:current_index]):
        if candidate.id != origin:
            continue
        if candidate.type in PRIMITIVES:
            return _piece_solid(candidate)
        if candidate.type in MODIFIERS:
            return _evaluate_impl(features[:index + 1], cache)
        break
    raise geometry.TopologyReferenceError(
        "not-found", f"stable topology origin {origin!r} is missing or follows its modifier"
    )


def _resolve_modifier_face(shape, feat: Feature, features: list[Feature], current_index: int, cache: dict | None):
    tgt = feat.target or {}
    topology_ref = tgt.get("topologyRef")
    source_shape = None
    if topology_ref:
        source_shape = _source_shape_for_ref(
            features, current_index, str(topology_ref.get("origin", "")), cache
        )
    return geometry.resolve_face(
        shape,
        selector=tgt.get("selector"),
        fingerprint=tgt.get("fingerprint"),
        topology_ref=topology_ref,
        source_shape=source_shape,
    )


def _resolve_modifier_edges(shape, feat: Feature, features: list[Feature], current_index: int, cache: dict | None):
    target = feat.target or {}
    edge_targets = target.get("edges")
    if not isinstance(edge_targets, list):
        edge_targets = [target]
    resolved = []
    for edge_target in edge_targets:
        if not isinstance(edge_target, dict):
            raise ops.OpError("edge feature contains an invalid target")
        topology_ref = edge_target.get("topologyRef")
        source_shape = None
        if topology_ref:
            source_shape = _source_shape_for_ref(
                features, current_index, str(topology_ref.get("origin", "")), cache
            )
        resolved.append(geometry.resolve_edge(
            shape,
            selector=edge_target.get("selector"),
            fingerprint=edge_target.get("fingerprint"),
            topology_ref=topology_ref,
            source_shape=source_shape,
        ))
    if not resolved:
        raise ops.OpError("edge feature has no targets")
    return resolved


def _pushed(shape, faces: list, params: dict):
    distance = float(params.get("distance", 0.0))
    if params.get("how") == "follow":
        return ops.pull_faces(shape, faces, distance)
    for face in faces:          # as every pull was made before there was a choice
        shape = ops.push_pull_planar_face(shape, face, distance)
    return shape


def _reshaped(shape, feat: Feature):
    from .reshape import ends
    at, there = [one["at"] for one in catalogue.aims(feat.target)], ends(shape)
    to = feat.params.get("to") or [[a + b for a, b in zip(one, feat.params["by"])] for one in at]
    if len(to) != len(at):
        raise InputError(f"reshape has {len(at)} corners and {len(to)} places for them", hint="Give one place for each corner.")
    if any(np.linalg.norm(there - one, axis=1).min(initial=1) > 1e-3 for one in at):
        raise geometry.TopologyReferenceError("not-found", "the corner that was moved is not there any more")
    return ops.move_corners(shape, at, to)


def _apply_modifier(shape, feat: Feature, features: list[Feature], current_index: int, cache: dict | None):
    if shape is None:
        raise ops.OpError(f"modifier {feat.type!r} has no body to act on")
    tgt = feat.target or {}
    if feat.type == "pushpull":
        return _pushed(shape, [_resolve_modifier_face(shape, replace(feat, target=one), features, current_index, cache) for one in catalogue.aims(feat.target)], feat.params)
    if feat.type == "reshape":
        return _reshaped(shape, feat)
    if feat.type in ("fillet", "chamfer"):
        try:
            edges = _resolve_modifier_edges(shape, feat, features, current_index, cache)
        except geometry.TopologyReferenceError as exc:
            label = feat.name or feat.id
            raise geometry.TopologyReferenceError(
                exc.reason,
                f"{feat.type} feature {label!r} cannot rebuild: {exc}",
                candidates=exc.candidates,
            ) from exc
        size = float(feat.params.get("size", 1.0))
        only = bool(feat.params.get("only"))
        if feat.type == "fillet":
            return ops.fillet_edges(shape, edges, size, shrink=feat.shrink, only=only)
        return ops.chamfer_edges(shape, edges, size, shrink=feat.shrink, only=only, size2=feat.params.get("size2"),
                                 angle=feat.params.get("angle"), side=feat.params.get("side") or (0, 0, 1))
    if feat.type == "without":
        return ops.without(shape, [_resolve_modifier_face(shape, replace(feat, target=one), features, current_index, cache) for one in catalogue.aims(feat.target)],
                           bool(feat.params.get("whole")))
    if feat.type == "shell":
        fi = _resolve_modifier_face(shape, feat, features, current_index, cache)
        return ops.shell(shape, [fi], float(feat.params.get("thickness", 2.0)))
    if feat.type == "linear_pattern":
        direction = feat.params.get("direction", [1.0, 0.0, 0.0])
        count = int(feat.params.get("count", 2))
        spacing = float(feat.params.get("spacing", 20.0))
        return ops.linear_pattern(shape, direction, count, spacing)
    if feat.type == "circular_pattern":
        return ops.circular_pattern(shape, feat.params.get("origin", [0.0, 0.0, 0.0]), feat.params.get("axis", [0.0, 0.0, 1.0]),
                                    int(feat.params.get("count", 6)), float(feat.params.get("angle", 360)))
    if feat.type == "mirror":
        origin = feat.params.get("origin", [0.0, 0.0, 0.0])
        normal = feat.params.get("normal", [1.0, 0.0, 0.0])
        combine = bool(feat.params.get("combine", True))
        return ops.mirror_shape(shape, origin, normal, combine)
    if feat.type == "trim":
        return ops.trim(shape, feat.params.get("origin", [0.0, 0.0, 0.0]), feat.params.get("normal", [0.0, 0.0, 1.0]))
    if feat.type == "draft":
        faces = [_resolve_modifier_face(shape, replace(feat, target=one), features, current_index, cache) for one in catalogue.aims(feat.target)]
        pull_dir = feat.params.get("pull_dir", [0.0, 0.0, 1.0])
        angle = float(feat.params.get("angle", 3.0))
        neutral_origin = feat.params.get("neutral_origin", [0.0, 0.0, 0.0])
        neutral_normal = feat.params.get("neutral_normal", [0.0, 0.0, 1.0])
        return ops.draft_faces(shape, faces, pull_dir, angle, neutral_origin, neutral_normal)
    raise ops.OpError(f"unknown modifier {feat.type!r}")


def _group_children(feat: Feature) -> list[Feature]:
    """The feature list stored inside a group. `params["_children"]` is the source of truth
    (it carries the full feature data); `children` holds their ids for bookkeeping."""
    return [feature_from_dict(cd) for cd in feat.params.get("_children", [])]


def _group_solid(feat: Feature):
    """A group is a SUB-SCENE, not a list of primitives (WO-66).

    Evaluating the children with the same evaluator that runs the top level is what lets a group
    hold anything a body can hold — a push/pull, a fillet, another group. The old code walked the
    children with a primitives-only loop, so grouping a body silently threw away every modifier on
    it. That is why combining two shapes used to be a one-way door: the cylinder you cut with went
    in as an editable cylinder and came out as nothing you could reach again.
    """
    children = _group_children(feat)
    if not children:
        return None
    child_result = _evaluate_impl(children)
    if child_result is None:
        return None
    return _apply_transform(child_result, feat.transform)


def _piece_solid(feat: Feature):
    """The standalone solid for one piece feature (primitive / import / group),
    with its transform applied. None for non-solid features."""
    if feat.type == "group":
        return _group_solid(feat)
    if feat.type in PRIMITIVES:
        return _apply_transform(_make_primitive_shape(feat), feat.transform)
    return None


def _evaluate_with_joints(features: list[Feature]):
    """Evaluate a scene that contains linked joints. Joints reach back and modify
    two specific earlier pieces, which breaks the linear prefix-fuse assumption of
    the cached path — so joint scenes take this uncached, piece-addressed route:
    build every piece's solid, let each joint mutate its two target pieces, then
    fuse the (modified) pieces in feature order. Editing a joint re-runs this and
    both pieces update together (WO-25)."""
    from . import joints as joints_mod
    solids: dict[str, object] = {}
    order: list[Feature] = []
    for feat in features:
        if feat.type in JOINTS or feat.type in MODIFIERS:
            continue  # joints applied below; stray legacy modifiers ignored here
        solid = _piece_solid(feat)
        if solid is not None:
            solids[feat.id] = solid
            order.append(feat)
    for j in [f for f in features if f.type in JOINTS]:
        a, b = j.params.get("a"), j.params.get("b")
        if a in solids and b in solids:
            solids[a], solids[b] = joints_mod.apply(solids[a], solids[b], j.params)
    result = None
    for feat in order:
        solid = solids.get(feat.id)
        if solid is None:
            continue
        if result is None:
            if feat.mode in ("cut", "intersect"):
                raise ops.OpError(f"{feat.mode!r} needs a solid to act on — this is the first body")
            result = solid
        else:
            bmode = _BOOL_MODE.get(feat.mode, "fuse")
            result = ops.boolean(result, solid, bmode)
    return result


def begin_with(cache, features: list[Feature], shape) -> None:
    """Let `shape` be what these steps make, so that a replay of them and more goes on from it."""
    running_key = hashlib.sha256()
    for i, digest in enumerate(_compute_digests(features)):
        running_key.update(digest.encode())
        running_key.update(f"\0{i}\0".encode())
    cache[running_key.hexdigest()] = shape


def _keep(cache: dict, key: str, shape) -> None:
    """Keep a shape for the steps that come after, and with it that it is made of facets."""
    cache[key] = shape
    if ops.LAST_BOOLEAN_DEGRADED:
        cache[f"{key} faceted"] = ops.LAST_BOOLEAN_DEGRADED


def _run_alike(features: list[Feature], first: int, skipped: set) -> list[Feature]:
    """The shapes from this step on that are all cut away, or all added, one after the other. Letters have a quicker way
    of their own."""
    run, mode = [], features[first].mode
    if _BOOL_MODE.get(mode, "fuse") not in ("cut", "fuse"):
        return run
    for feat in features[first:]:
        if feat.type not in PRIMITIVES or feat.type in ("group", "text") or feat.mode != mode or feat.id in skipped:
            break
        run.append(feat)
    return run


def _all_at_once(body, run: list[Feature], digests: list[str], before: str, cache: dict | None):
    """Cut a run of shapes away, or add them, at once; None when the kernel cannot. Where only some of them are other than
    the last time, as with a hole that is dragged, what the others leave is kept, so the next time only those few are cut."""
    mode = _BOOL_MODE.get(run[0].mode, "fuse")

    def cut(body, steps, draft=False):
        return ops.boolean_all(body, [_apply_transform(_make_primitive_shape(one), one.transform) for one in steps], mode, draft)

    if cache is None:
        return cut(body, run)
    draft = isinstance(cache, ChainMap)
    kept = cache.maps[-1] if draft else cache                            # a preview's own cache goes with it
    last, kept[f"{before} run"] = kept.get(f"{before} run", []), digests
    others, left = kept.get(f"{before} others", ([], None))
    if not others or Counter(others) - Counter(digests):
        others = list((Counter(last) & Counter(digests)).elements())
        if not 2 < len(others) < len(digests):
            return cut(body, run, draft)
        left = cut(body, _picked(run, digests, others))
        kept[f"{before} others"] = others, left
    new = list((Counter(digests) - Counter(others)).elements())
    if left is None or not new:
        return cut(body, run, draft)
    return cut(left, _picked(run, digests, new), draft)


def _picked(run: list[Feature], digests: list[str], wanted: list[str]) -> list[Feature]:
    left = Counter(wanted)
    picked = []
    for step, digest in zip(run, digests):
        if left[digest] > 0:
            left[digest] -= 1
            picked.append(step)
    return picked


def _evaluate_impl(features: list[Feature], cache: dict | None = None):
    """Replay features into a single TopoDS_Shape (or None if empty).
    Uses an optional prefix cache to skip re-evaluating unchanged early features.
    `cache` maps stack_key -> TopoDS_Shape (or None for empty) at that prefix; a
    preview comes with a ChainMap, whose first map is thrown away with it."""
    for feat in features:
        catalogue.check_mode(feat.mode)
    if any(f.type in JOINTS for f in features):
        return _evaluate_with_joints(features)
    result = None
    # Collect group children up front (not incrementally): when evaluation
    # resumes from a cached prefix, groups before the resume point must still
    # suppress any of their children that appear later in the list.
    skip_ids = set()
    for feat in features:
        if feat.type == "group" and feat.children:
            skip_ids.update(feat.children)
    start, notice, draft = 0, None, isinstance(cache, ChainMap)

    # Pre-compute digests once for O(n) cumulative cost
    digests = _compute_digests(features)
    running_key = hashlib.sha256()

    # Walk features to find the longest cached prefix
    if cache is not None:
        for i in range(len(features) + 1):
            if i > 0:
                running_key.update(digests[i - 1].encode())
                running_key.update(f"\0{i - 1}\0".encode())
            key = running_key.hexdigest()
            if key in cache:
                cached = cache[key]
                if cached is None and i == 0:
                    continue
                result = cached
                start = i
                notice = cache.get(f"{key} faceted")

    if notice:
        ops.LAST_BOOLEAN_DEGRADED = notice
    if start == len(features):
        return result

    # Reset running_key to the cached prefix (replay digests 0..start)
    running_key = hashlib.sha256()
    for i in range(start):
        running_key.update(digests[i].encode())
        running_key.update(f"\0{i}\0".encode())

    if any(feat.type == "import" for feat in features[start:]):
        from . import mesh_import
        from .paths import DATA_ROOT
        mesh_import.read_ahead(DATA_ROOT, features[start:])

    done = alone = start          # built already up to `done`; up to `alone` the kernel wants them one at a time
    for i in range(start, len(features)):
        feat = features[i]
        # Advance the running key for every index — including skipped ones —
        # so written keys stay aligned with the prefix-scan keys above.
        before = running_key.hexdigest()
        if cache is not None:
            running_key.update(digests[i].encode())
            running_key.update(f"\0{i}\0".encode())
        if i < done or feat.id in skip_ids:
            if i == done - 1 and cache is not None:
                _keep(cache, running_key.hexdigest(), result)
            continue
        run = _run_alike(features, i, skip_ids) if result is not None and i >= alone else []
        stop.say(f"step {i + 1} of {len(features)}" if len(run) < 2 else f"steps {i + 1} to {i + len(run)} of {len(features)}")
        if len(run) > 1:
            # Holes and pockets in a row take the same material away in any order, and shapes in a row add the same, so
            # the kernel gets them at once: 18 parts of a tray in one go, where each took it five seconds.
            together = _all_at_once(result, run, digests[i:i + len(run)], before, cache)
            if together is not None:
                result, done = together, i + len(run)
                continue
            alone = i + len(run)
        if feat.type == "group":
            solid = _group_solid(feat)   # a sub-scene: primitives, modifiers, nested groups
            if solid is not None:
                if result is None:
                    # A group in cut/intersect mode with nothing to act on would silently become
                    # the whole body — a subtraction that ADDS material. Refuse instead.
                    if feat.mode in ("cut", "intersect"):
                        raise ops.OpError(
                            f"{feat.mode!r} needs a solid to act on — this group is the first body "
                            "in the part"
                        )
                    result = solid
                else:
                    bmode = _BOOL_MODE.get(feat.mode, "fuse")
                    result = ops.boolean(result, solid, bmode, draft)
            if cache is not None:
                _keep(cache, running_key.hexdigest(), result)
            continue
        if feat.type == "text" and result is not None:
            from . import lettering
            result = lettering.on_body(result, feat.params, feat.transform, _BOOL_MODE.get(feat.mode, "fuse"), draft)
        elif feat.type in PRIMITIVES:
            solid = _apply_transform(_make_primitive_shape(feat), feat.transform)
            if result is None:
                if feat.mode in ("cut", "intersect"):
                    raise ops.OpError(f"{feat.mode!r} needs a solid to act on — this is the first body")
                result = solid
            else:
                bmode = _BOOL_MODE.get(feat.mode, "fuse")
                result = ops.boolean(result, solid, bmode, draft)
        elif feat.type in MODIFIERS:
            result = _apply_modifier(result, feat, features, i, cache)
        else:
            raise ops.OpError(f"unknown feature type {feat.type!r}")

        # Cache intermediate result after each feature (incremental key)
        if cache is not None:
            _keep(cache, running_key.hexdigest(), result)

    return result


def evaluate(features: list[Feature], cache: dict | None = None):
    """Replay features into a single TopoDS_Shape (or None if empty). A big part takes the time it takes: inside a
    stop.Work it says which step it is at and can be stopped between two. The steps that can hang have a process and
    a limit of their own (ops._apart).
    `cache` is an optional dict for memoizing intermediate results by stack key."""
    return _evaluate_impl(features, cache)


def _slice_into_n(solid, normal, n: int):
    """Slice `solid` into `n` equal slabs along the dominant axis of `normal`,
    cutting at n-1 planes evenly spaced across its bounding box. Returns the
    slabs front-to-back (WO-26 split-into-N)."""
    import numpy as np
    nrm = np.asarray(normal, dtype=float)
    if float(np.linalg.norm(nrm)) < 1e-9:
        nrm = np.array([0.0, 0.0, 1.0])
    ai = int(np.argmax(np.abs(nrm)))
    axis_normal = [0.0, 0.0, 0.0]
    axis_normal[ai] = 1.0
    mn, mx = geometry.bbox(solid)
    lo, hi = mn[ai], mx[ai]
    pieces = []
    rest = solid
    for k in range(1, n):
        off = lo + (hi - lo) * k / n
        origin = [0.0, 0.0, 0.0]
        origin[ai] = off
        pos, neg = ops.split_by_plane(rest, origin, axis_normal)
        if neg is not None:
            pieces.append(neg)  # the slab below this plane
        if pos is None:
            rest = None
            break
        rest = pos               # keep slicing the remainder
    if rest is not None:
        pieces.append(rest)
    return [p for p in pieces if p is not None]


def _persist_face_target(features: list[Feature], target: dict | None, cache: dict | None = None) -> dict:
    """Promote a clicked legacy target to a persisted semantic face reference."""
    normalized = copy.deepcopy(target or {})
    if isinstance(normalized.get("faces"), list):
        return {"faces": [_persist_face_target(features, one, cache) for one in normalized["faces"]]}
    if normalized.get("topologyRef"):
        return normalized
    shape = _evaluate_impl(features, cache)
    if shape is None:
        raise ops.OpError("face modifier has no body to target")
    selected = geometry.resolve_face(
        shape,
        selector=normalized.get("selector"),
        fingerprint=normalized.get("fingerprint"),
    )
    requested = normalized.get("sourceFeatureId")
    candidates = []
    if requested:
        candidates.append(str(requested))
    candidates.extend(f.id for f in reversed(features) if f.id not in candidates)
    last_error: Exception | None = None
    for origin in candidates:
        index = next((i for i, f in enumerate(features) if f.id == origin), None)
        if index is None:
            continue
        source_feature = features[index]
        try:
            source_shape = (
                _piece_solid(source_feature)
                if source_feature.type in PRIMITIVES
                else _evaluate_impl(features[:index + 1], cache)
            )
            if source_shape is None:
                continue
            normalized["topologyRef"] = geometry.capture_face_ref(
                shape,
                selected,
                source_feature_id=origin,
                source_shape=source_shape,
                # An import (and a bake, which becomes one) carries no parameters that could
                # move its geometry, so an interior plane of it is a stable name and does not
                # need to be one of the six extremes. See geometry._axis_role.
                frozen_source=source_feature.type == "import",
            )
            normalized["sourceFeatureId"] = origin
            return normalized
        except geometry.TopologyReferenceError as exc:
            last_error = exc
    if last_error:
        raise last_error
    raise geometry.TopologyReferenceError(
        "not-found", "no preceding feature can own the selected face"
    )


def _persist_edge_target(features: list[Feature], target: dict | None, cache: dict | None = None) -> dict:
    """Promote one clicked legacy edge fingerprint to a semantic reference."""
    normalized = copy.deepcopy(target or {})
    if normalized.get("topologyRef"):
        return normalized
    shape = _evaluate_impl(features, cache)
    if shape is None:
        raise ops.OpError("edge modifier has no body to target")
    selected = geometry.resolve_edge(
        shape,
        selector=normalized.get("selector"),
        fingerprint=normalized.get("fingerprint"),
    )
    requested = normalized.get("sourceFeatureId")
    candidates = []
    if requested:
        candidates.append(str(requested))
    candidates.extend(f.id for f in reversed(features) if f.id not in candidates)
    last_error: Exception | None = None
    for origin in candidates:
        index = next((i for i, f in enumerate(features) if f.id == origin), None)
        if index is None:
            continue
        source_feature = features[index]
        try:
            source_shape = (
                _piece_solid(source_feature)
                if source_feature.type in PRIMITIVES
                else _evaluate_impl(features[:index + 1], cache)
            )
            if source_shape is None:
                continue
            normalized["topologyRef"] = geometry.capture_edge_ref(
                shape,
                selected,
                source_feature_id=origin,
                source_shape=source_shape,
            )
            normalized["sourceFeatureId"] = origin
            return normalized
        except geometry.TopologyReferenceError as exc:
            last_error = exc
    if last_error:
        raise last_error
    raise geometry.TopologyReferenceError(
        "not-found", "no preceding feature can own the selected edge"
    )


def _persist_edge_targets(features: list[Feature], target: dict | None, cache: dict | None = None) -> dict:
    """Persist every selected edge as one ordered treatment feature."""
    normalized = copy.deepcopy(target or {})
    raw_edges = normalized.get("edges")
    if not isinstance(raw_edges, list):
        raw_edges = [normalized]
    if not raw_edges:
        raise ops.OpError("edge modifier has no targets")
    common_source = normalized.get("sourceFeatureId")
    edges = []
    seen_roles = set()
    for raw in raw_edges:
        if not isinstance(raw, dict):
            raise ops.OpError("edge modifier contains an invalid target")
        candidate = {**raw}
        if common_source and not candidate.get("sourceFeatureId"):
            candidate["sourceFeatureId"] = common_source
        persisted = _persist_edge_target(features, candidate, cache)
        topology_ref = persisted.get("topologyRef") or {}
        identity = (topology_ref.get("origin"), topology_ref.get("role"))
        if identity in seen_roles:
            raise geometry.TopologyReferenceError(
                "ambiguous", "edge modifier contains the same stable edge more than once"
            )
        seen_roles.add(identity)
        edges.append(persisted)
    return {"edges": edges}


# ---------------------------------------------------------------------------
# project (persisted feature list + derived artifacts)
# ---------------------------------------------------------------------------
@dataclass
class Project:
    forma_root: str
    name: str
    features: list[Feature] = field(default_factory=list)
    _next: int = 1

    def __deepcopy__(self, memo):
        """TopoDS_Shape objects in _cache cannot be deep-copied (C++ wrappers).
        Return a copy of the project sharing the registry cache (safe: keys are
        content-addressed, so entries never match wrong geometry)."""
        cls = type(self)
        result = cls.__new__(cls)
        result.forma_root = self.forma_root
        result.name = self.name
        result.features = copy.deepcopy(self.features, memo)
        result._next = self._next
        result._cache = self._cache
        result.warnings = list(self.warnings)
        result.is_document = self.is_document
        return result

    def __copy__(self):
        return self.__deepcopy__({})

    def __post_init__(self):
        """Init non-dataclass attributes. _cache holds intermediate TopoDS_Shape
        objects keyed by stack prefix hash, shared across Project instances via
        _CACHE_REGISTRY (the service builds a fresh Project per request)."""
        self._cache: dict = _CACHE_REGISTRY.setdefault((self.forma_root, self.name), {})
        self.warnings: list[str] = []   # what load() had to ignore
        self.is_document = False        # a version 2 project (document.py): read here, changed there

    @property
    def dir(self) -> str:
        return os.path.join(self.forma_root, "projects", self.name)

    @property
    def step_dir(self) -> str:
        return os.path.join(self.dir, "STEP")

    @property
    def step_path(self) -> str:
        return os.path.join(self.step_dir, f"{self.name}.step")

    @property
    def glb_path(self) -> str:
        # See forma_cad/regen.py. The picture's GLB once it exists, otherwise a path beside it that
        # cannot exist yet.
        glb = regen.topology_glb_path(self.step_path)
        return str(glb) if glb else os.path.join(str(regen.render_package(self.step_path)), "components", "pending.glb")

    @property
    def scene_json(self) -> str:
        return os.path.join(self.dir, "scene.json")

    @property
    def history_json(self) -> str:
        return os.path.join(self.dir, ".scene_history.json")

    # -- persistence ------------------------------------------------------
    def load(self) -> "Project":
        if os.path.exists(self.scene_json):
            with open(self.scene_json) as f:
                data = json.load(f)
            self.warnings = []
            self.is_document = data.get("version", 1) == 2
            if self.is_document:
                from . import document
                opened = document.open_document(self.name)
                data = {"features": opened.as_features()}
                opened.step_file()
            self.features = [feature_from_dict(d, self.warnings) for d in data.get("features", [])]
            self._next = data.get("next", len(self.features) + 1)
            for warning in self.warnings:
                print(f"[garycad] {self.name}: {warning}", file=sys.stderr)
        return self

    def _only_older(self) -> None:
        if self.is_document:
            raise InputError(f"{self.name} is a document of several bodies, which this older operation cannot change",
                             hint="Use /forma/document/op.")

    def save(self) -> None:
        self._only_older()
        os.makedirs(self.dir, exist_ok=True)
        with open(self.scene_json, "w") as f:
            json.dump({"name": self.name, "next": self._next,
                       "features": [asdict(ft) for ft in self.features]}, f, indent=2)

    def _new_id(self, kind: str) -> str:
        fid = f"{kind}_{self._next:03d}"
        self._next += 1
        return fid

    # -- undo / redo (persisted snapshots of the feature list) -------------
    UNDO_CAP = 50

    def _load_history(self) -> dict:
        if os.path.exists(self.history_json):
            with open(self.history_json) as f:
                return json.load(f)
        return {"undo": [], "redo": []}

    def _save_history(self, hist: dict) -> None:
        with open(self.history_json, "w") as f:
            json.dump(hist, f)

    def _snapshot(self) -> dict:
        return {"features": [asdict(ft) for ft in self.features], "next": self._next}

    def _push_undo(self, prior_snapshot: dict) -> None:
        """Append an immutable pre-operation snapshot after a successful edit.

        Callers deliberately invoke this only after `_commit()` has rebuilt and
        saved the new scene.  Copying here protects history from any later
        in-memory mutation and, importantly, keeps the redo branch intact when
        an operation fails before it reaches this point.
        """
        snapshot = {
            "features": copy.deepcopy(prior_snapshot.get("features", [])),
            "next": int(prior_snapshot.get("next", len(prior_snapshot.get("features", [])) + 1)),
        }
        hist = self._load_history()
        hist["undo"] = (hist.get("undo", []) + [snapshot])[-self.UNDO_CAP:]
        hist["redo"] = []  # a new edit clears the redo branch
        self._save_history(hist)

    def _restore(self, snap: dict) -> None:
        prior = self._snapshot()
        try:
            self.features = [feature_from_dict(d) for d in snap.get("features", [])]
            self._next = snap.get("next", len(self.features) + 1)
            self._invalidate_cache()
            self._rebuild()
            self.save()
        except Exception:
            self.features = [feature_from_dict(d) for d in prior["features"]]
            self._next = prior["next"]
            self._invalidate_cache()
            raise

    def undo(self) -> bool:
        self._only_older()
        hist = self._load_history()
        if not hist.get("undo"):
            return False
        current = self._snapshot()
        snap = hist["undo"].pop()
        self._restore(snap)
        hist["redo"] = (hist.get("redo", []) + [current])[-self.UNDO_CAP:]
        self._save_history(hist)
        return True

    def redo(self) -> bool:
        self._only_older()
        hist = self._load_history()
        if not hist.get("redo"):
            return False
        current = self._snapshot()
        snap = hist["redo"].pop()
        self._restore(snap)
        hist["undo"] = (hist.get("undo", []) + [current])[-self.UNDO_CAP:]
        self._save_history(hist)
        return True

    def can_undo(self) -> bool:
        return bool(self._load_history().get("undo"))

    def can_redo(self) -> bool:
        return bool(self._load_history().get("redo"))

    # -- editing ----------------------------------------------------------
    def _rebuild(self) -> None:
        """Evaluate features, write STEP + regenerate the GLB/topology artifact.
        Uses the project's replay cache to skip unchanged prefix features.
        Raises ops.OpError (caller decides whether to roll back)."""
        self._only_older()
        if len(self._cache) > _CACHE_MAX_ENTRIES:
            self._cache.clear()
        shape = evaluate(self.features, self._cache)
        if shape is None:
            if os.path.exists(self.step_path):
                os.remove(self.step_path)
            shutil.rmtree(regen.render_package(self.step_path), ignore_errors=True)
            return
        os.makedirs(self.step_dir, exist_ok=True)
        with regen.preserve_artifacts(self.step_path):
            geometry.write_shape(shape, self.step_path)
            regen.regenerate_topology(self.step_path)

    def _commit(self, prior: list[Feature]) -> None:
        """Try to rebuild; on failure restore `prior` and re-raise."""
        try:
            self._rebuild()
        except Exception:
            self.features = prior
            raise
        self.save()

    def add_feature(self, type: str, *, params=None, transform=None, mode="add", target=None) -> Feature:
        given = catalogue.feature_input(type, params=params, transform=transform, mode=mode, target=target)
        if type in ("group", "joint"):
            raise InputError(f"a {type} is made from features that already exist",
                             hint=f"Use the {type} operation with their ids.")
        target = given["target"]
        prior = copy.deepcopy(self.features)
        prior_snap = self._snapshot()
        if type in {"pushpull", "shell", "without"}:
            target = _persist_face_target(self.features, target, self._cache)
        elif type in {"fillet", "chamfer"}:
            target = _persist_edge_targets(self.features, target, self._cache)
        feat = Feature(id=self._new_id(type), type=type, params=given["params"],
                       transform=given["transform"], mode=given["mode"], target=target)
        self.features.append(feat)
        self._commit(prior)
        self._push_undo(prior_snap)
        return feat

    def _change(self, feat: Feature, *, params=None, transform=None, mode=None, name=_UNSET) -> None:
        """Put checked changes on one feature. Every update, single or batched, comes through here."""
        given = catalogue.feature_input(feat.type, params=params, transform=transform, mode=mode,
                                        current=feat.params)
        if name is not _UNSET:
            if name is not None and not isinstance(name, str):
                raise InputError(f"a feature name must be text, not {name!r}")
            value = (name or "").strip()
            if len(value) > 80:
                raise InputError("feature name is longer than 80 characters")
            feat.name = value or None
        if params is not None:
            feat.params = {**feat.params, **given["params"]}
            if "size" in given["params"]:
                feat.shrink = False
        if transform is not None:
            feat.transform = {**feat.transform, **given["transform"]}
        if mode is not None:
            feat.mode = mode

    def update_feature(self, fid: str, **changes) -> None:
        """Change one feature: params, transform, mode, name."""
        self.batch_update_features([{"id": fid, **{k: v for k, v in changes.items() if v is not None or k == "name"}}])

    def batch_update_features(self, updates: list[dict]) -> None:
        """Apply multiple feature updates in a single history step.
        Each update: {id, params?, transform?, mode?, name?}"""
        if not isinstance(updates, list) or not updates or not all(isinstance(u, dict) for u in updates):
            raise InputError("updates must be a list with at least one {id, ...} object in it")
        prior = copy.deepcopy(self.features)
        prior_snap = self._snapshot()
        try:
            for upd in updates:
                catalogue.check_keys(upd, ("id", "params", "transform", "mode", "name"), "a feature update")
                self._change(self._find(upd.get("id")), **{k: v for k, v in upd.items() if k != "id"})
        except Exception:
            self.features = prior
            raise
        self._commit(prior)
        self._push_undo(prior_snap)

    def _invalidate_cache(self) -> None:
        """Clear the replay cache. Called when features are reordered, deleted,
        or inserted — any structural change that shifts indices such that prefix
        keys are no longer valid."""
        self._cache.clear()

    def delete_feature(self, fid: str) -> list[Feature]:
        """Delete a feature. If later modifiers (pushpull/fillet/chamfer/shell)
        depend on it, a plain delete leaves evaluate() replaying a modifier
        with no body to act on — it fails outright and _commit rolls the
        whole delete back, which from the UI looks exactly like "delete does
        nothing". Cascade instead: drop downstream modifiers one at a time,
        in order, until the scene rebuilds cleanly again. Returns the list of
        any extra features removed this way, so the caller can tell the user.
        """
        prior = copy.deepcopy(self.features)
        prior_snap = self._snapshot()
        remaining = [f for f in self.features if f.id != fid]
        cascaded: list[Feature] = []
        self._invalidate_cache()
        while True:
            self.features = remaining
            try:
                self._rebuild()
                break
            except Exception:
                idx = next((i for i, f in enumerate(remaining) if f.type in MODIFIERS), None)
                if idx is None:
                    self.features = prior
                    raise
                cascaded.append(remaining[idx])
                remaining = remaining[:idx] + remaining[idx + 1:]
        self.save()
        self._push_undo(prior_snap)
        return cascaded

    def duplicate_feature(self, fid: str) -> Feature:
        prior = copy.deepcopy(self.features)
        prior_snap = self._snapshot()
        src = self._find(fid)
        clone = Feature(
            id=self._new_id(src.type), type=src.type,
            params=copy.deepcopy(src.params),
            transform=copy.deepcopy(src.transform), mode=src.mode,
            target=copy.deepcopy(src.target) if src.target else None,
            children=copy.deepcopy(src.children) if src.children else None,
        )
        # nudge the copy so it's visible (primitives only; modifiers act on the body)
        if src.type in PRIMITIVES:
            pos = list(clone.transform.get("pos", [0, 0, 0]))
            clone.transform = {**clone.transform, "pos": [pos[0] + 2, pos[1] + 2, pos[2] + 2]}
        # insert right after the source so combine order is preserved
        idx = next((i for i, f in enumerate(self.features) if f.id == fid), len(self.features) - 1)
        self.features.insert(idx + 1, clone)
        self._invalidate_cache()
        self._commit(prior)
        self._push_undo(prior_snap)
        return clone

    def group_features(self, fids: list[str]) -> Feature:
        """Group selected features into a single group feature.

        A group is a sub-scene (see _group_solid), so it can hold anything the top level can:
        primitives, the push/pulls and fillets sitting on top of them, even other groups. The old
        rule here was `primitives only`, which meant grouping a body you had shaped threw the
        shaping away.
        """
        if not isinstance(fids, list) or not fids:
            raise InputError("choose at least one feature to group: ids is empty")
        prior = copy.deepcopy(self.features)
        prior_snap = self._snapshot()
        child_features = []
        for fid in fids:
            f = self._find(fid)
            if f.type in JOINTS:
                raise ops.OpError("a joint links two bodies — it cannot go inside a group")
            child_features.append(copy.deepcopy(f))
        # Create the group feature with serialized children
        group_id = self._new_id("group")
        group_feat = Feature(id=group_id, type="group", children=list(fids), transform={"pos": [0, 0, 0]})
        # Store full child feature data in params for ungroup
        group_feat.params["_children"] = [asdict(cf) for cf in child_features]
        # Remove grouped features from the list; add group at first grouped index
        indices = [i for i, f in enumerate(self.features) if f.id in fids]
        min_idx = min(indices)
        self.features = [f for f in self.features if f.id not in fids]
        self.features.insert(min_idx, group_feat)
        self._invalidate_cache()
        self._commit(prior)
        self._push_undo(prior_snap)
        return group_feat

    def combine_from(self, features: list[Feature], mode: str, transform: dict | None = None) -> Feature:
        """Bring another body's ENTIRE feature tree into this one as a single group, combined by
        `mode` (add / cut / intersect). This is the boolean the app never had (WO-66).

        The incoming tree is nested, not flattened and not baked: the cylinder you cut a hole with
        is still a cylinder, sitting inside the group, with its radius still editable. Change it and
        the hole changes. Tinkercad's Group bakes the result and the operands are gone forever —
        this is the same gesture without the one-way door.

        `transform` places the incoming body relative to THIS body's origin; the caller computes it,
        because only the viewport knows where the two bodies were sitting on the workplane.
        """
        catalogue.check_mode(mode)
        transform = catalogue.check_transform(transform)
        if not features:
            raise ops.OpError("nothing to combine")
        if not self.features:
            raise ops.OpError("this body is empty — there is nothing to combine into")

        prior = copy.deepcopy(self.features)
        prior_snap = self._snapshot()
        # Re-id the incoming features into this project's namespace: two bodies built independently
        # both start at box_001, and a duplicate id would make _find() ambiguous the moment the user
        # opened the tree.
        incoming = [copy.deepcopy(f) for f in features]
        for f in incoming:
            f.id = self._new_id(f.type)
        group = Feature(
            id=self._new_id("group"),
            type="group",
            params={"_children": [asdict(f) for f in incoming]},
            transform=transform or {},
            mode=mode,
            children=[f.id for f in incoming],
        )
        self.features.append(group)
        self._invalidate_cache()
        self._commit(prior)   # rolls the whole combine back if the boolean fails
        self._push_undo(prior_snap)
        return group

    def extract_feature(self, fid: str) -> list[Feature]:
        """Remove a feature from this body and hand its contents back to the caller, so it can
        become a body of its own again (WO-66 — the other half of Combine).

        For a group this is its children; for a plain piece it is the piece itself. The caller seeds
        a new project with what comes back — which is why this returns the features instead of
        re-inserting them here: putting them back at the top level of THIS project would fuse them
        into this body, which is the opposite of what "separate them again" means.
        """
        prior = copy.deepcopy(self.features)
        prior_snap = self._snapshot()
        src = self._find(fid)
        taken = _group_children(src) if src.type == "group" else [copy.deepcopy(src)]
        if not taken:
            raise ops.OpError(f"feature {fid!r} has nothing to extract")
        remaining = [f for f in self.features if f.id != fid]
        if not remaining:
            raise ops.OpError("a body must keep at least one feature")
        self.features = remaining
        self._invalidate_cache()
        self._commit(prior)
        self._push_undo(prior_snap)
        return taken

    def seed_features(self, features: list[Feature]) -> None:
        """Fill an empty project with a feature list lifted out of another body (WO-66)."""
        if self.features:
            raise ops.OpError(f"project {self.name!r} already has features")
        prior: list[Feature] = []
        self.features = [copy.deepcopy(f) for f in features]
        # The first piece of a standalone body cannot be a hole or an intersection — there is
        # nothing under it to cut. It becomes plain material again the moment it stands alone.
        if self.features[0].mode in ("cut", "intersect"):
            self.features[0].mode = "add"
        self._next = max(self._next, len(self.features) + 1)
        self._invalidate_cache()
        self._commit(prior)

    def ungroup_feature(self, fid: str) -> list[Feature]:
        """Ungroup a group feature, returning its children back to the feature list."""
        prior = copy.deepcopy(self.features)
        prior_snap = self._snapshot()
        src = self._find(fid)
        if src.type != "group" or not src.children:
            raise ops.OpError(f"feature {fid!r} is not a group")
        # Restore children from stored data in params
        child_data = src.params.get("_children", [])
        children = [feature_from_dict(cd) for cd in child_data]
        idx = next((i for i, f in enumerate(self.features) if f.id == fid), -1)
        self.features = [f for f in self.features if f.id != fid]
        for i, c in enumerate(children):
            self.features.insert(idx + i, c)
        self._invalidate_cache()
        self._commit(prior)
        self._push_undo(prior_snap)
        return children

    def array_features(self, fid: str, *, linear: dict | None = None, circular: dict | None = None) -> list[Feature]:
        """Create an array of copies of the source feature in one history step.
        linear: {count, dx, dy, dz} — linear array along X/Y/Z axes.
        circular: {count, angle_deg, axis} — circular array about Z axis (default).
        Returns the list of newly created feature clones.
        """
        for given, allowed, what in ((linear, ("count", "dx", "dy", "dz"), "linear array"),
                                     (circular, ("count", "angle_deg", "axis", "center"), "circular array")):
            if given:
                catalogue.check_keys(given, allowed, what)
                for key, value in given.items():
                    if key == "center":
                        catalogue.vector(value, f"{what} center")
                    elif key == "axis":
                        if value not in ("X", "Y", "Z"):
                            raise InputError(f"{what} axis must be X, Y or Z, not {value!r}")
                    elif not catalogue.is_number(value):
                        raise InputError(f"{what} {key} must be a number, not {value!r}")
        prior = copy.deepcopy(self.features)
        prior_snap = self._snapshot()
        src = self._find(fid)
        clones = []
        if linear:
            n = max(1, int(linear.get("count", 2)))
            dx = float(linear.get("dx", 0))
            dy = float(linear.get("dy", 0))
            dz = float(linear.get("dz", 0))
            for i in range(1, n):
                clone = copy.deepcopy(src)
                clone.id = self._new_id(src.type)
                pos = list(clone.transform.get("pos", [0, 0, 0]))
                clone.transform = {**clone.transform, "pos": [pos[0] + dx * i, pos[1] + dy * i, pos[2] + dz * i]}
                clones.append(clone)
        if circular:
            import math
            n = max(2, int(circular.get("count", 6)))
            angle_deg = float(circular.get("angle_deg", 360))
            axis = circular.get("axis", "Z")
            ax_idx = {"X": 0, "Y": 1, "Z": 2}.get(axis, 2)
            center = circular.get("center", [0, 0, 0])
            src_pos = list(src.transform.get("pos", [0, 0, 0]))
            radius = math.sqrt((src_pos[0] - center[0])**2 + (src_pos[1] - center[1])**2)
            base_angle = math.atan2(src_pos[1] - center[1], src_pos[0] - center[0])
            for i in range(1, n):
                clone = copy.deepcopy(src)
                clone.id = self._new_id(src.type)
                angle = base_angle + math.radians(angle_deg * i / n)
                new_pos = list(src_pos)
                if ax_idx == 2:  # Z-axis rotation
                    new_pos[0] = center[0] + radius * math.cos(angle)
                    new_pos[1] = center[1] + radius * math.sin(angle)
                    new_pos[2] = src_pos[2]
                elif ax_idx == 0:  # X-axis
                    new_pos[1] = center[1] + radius * math.cos(angle)
                    new_pos[2] = center[2] + radius * math.sin(angle)
                else:  # Y-axis
                    new_pos[0] = center[0] + radius * math.cos(angle)
                    new_pos[2] = center[2] + radius * math.sin(angle)
                clone.transform = {**clone.transform, "pos": new_pos}
                clones.append(clone)
        if not clones:
            raise ops.OpError("array would produce no clones")
        # Insert clones right after source
        idx = next((i for i, f in enumerate(self.features) if f.id == fid), len(self.features) - 1)
        for j, c in enumerate(clones):
            self.features.insert(idx + 1 + j, c)
        self._invalidate_cache()
        self._commit(prior)
        self._push_undo(prior_snap)
        return clones

    def split_feature(self, fid: str, plane: dict, *, sections: int = 2) -> list[str]:
        """Cut a primitive/import feature into independent pieces and drop each in
        as its own `import` feature (mode 'add', identity transform) in place of the
        original — so each piece is separately selectable and draggable (the "click
        apart" / "split into N sections and pull them out").

        Default (`sections<=2`) is a single cut along the world-space plane
        {origin,normal}. `sections>2` slices the piece into N equal slabs along the
        plane normal's dominant axis (evenly across its bounding box). Returns the
        new feature ids. Modifiers can't be split (no standalone body)."""
        prior = copy.deepcopy(self.features)
        prior_snap = self._snapshot()
        feat = self._find(fid)
        if feat.type in MODIFIERS or feat.type == "group":
            raise ops.OpError("split works on a single shape, not a modifier or group")
        solid = _apply_transform(_make_primitive_shape(feat), feat.transform)
        catalogue.check_keys(plane, ("origin", "normal"), "split plane")
        origin = catalogue.vector(plane.get("origin", [0.0, 0.0, 0.0]), "split plane origin")
        normal = catalogue.vector(plane.get("normal", [0.0, 0.0, 1.0]), "split plane normal")
        n = max(2, int(sections))
        if n > 2:
            pieces = _slice_into_n(solid, normal, n)
        else:
            a, b = ops.split_by_plane(solid, origin, normal)
            pieces = [p for p in (a, b) if p is not None]
        if len(pieces) < 2:
            raise ops.OpError("the cutting plane must pass through the shape to split it")

        imports_dir = os.path.join(self.dir, "imports")
        os.makedirs(imports_dir, exist_ok=True)
        idx = next((i for i, f in enumerate(self.features) if f.id == fid), len(self.features))
        new_feats: list[Feature] = []
        for piece in pieces:
            pid = self._new_id("import")
            rel = self._imports_rel(piece, "piece")  # content-addressed (undo-safe)
            geometry.write_shape(piece, os.path.join(self.forma_root, rel))
            new_feats.append(Feature(id=pid, type="import",
                                     params={"source": rel, "split_from": fid},
                                     transform={}, mode="add"))
        self.features = (self.features[:idx] + new_feats
                         + [f for f in self.features[idx + 1:] if f.id != fid])
        self._invalidate_cache()
        self._commit(prior)
        self._push_undo(prior_snap)
        return [f.id for f in new_feats]

    def _imports_rel(self, solid, prefix: str) -> str:
        """A CONTENT-ADDRESSED path for a baked piece: the filename is a hash of the
        geometry itself. This is the fix for the undo bug — the old scheme reused
        filenames (`_new_id` restores its counter on undo), and mesh_import caches
        shapes by path, so a fresh edit that reused a path served the STALE prior
        geometry and undo never stuck. Hashing the geometry means different edits
        always get different files (never stale) while an identical state maps back
        to the same file (a correct cache hit)."""
        import hashlib

        from . import mesh_fallback
        verts, tris = mesh_fallback.shape_to_mesh(solid)
        digest = hashlib.sha256(verts.tobytes() + tris.tobytes()).hexdigest()[:16]
        return os.path.join("projects", self.name, "imports", f"{prefix}_{digest}.step")

    def add_joint(self, a: str, b: str, *, params=None) -> Feature:
        """Add a LINKED JOINT between pieces `a` and `b` (WO-25). Stored as one
        editable feature; evaluate() applies its mating geometry to both pieces, so
        editing this one card (diameter / type / count / clearance) updates both.
        Pin sockets carry the clearance (socket-side only); dowel/magnet holes carry
        it on both sides since both mate to the rod/magnet."""
        from . import joints as joints_mod
        joints_mod.check_params(params or {})
        if a == b:
            raise InputError("a joint needs two different pieces")
        prior = copy.deepcopy(self.features)
        prior_snap = self._snapshot()
        self._find(a)
        self._find(b)  # both must exist
        p = {**joints_mod.default_params(), **(params or {}), "a": a, "b": b}
        feat = Feature(id=self._new_id("joint"), type="joint", params=p, mode="add")
        self.features.append(feat)
        self._invalidate_cache()
        self._commit(prior)
        self._push_undo(prior_snap)
        return feat

    def bake_edit(self, op: str, target: dict | None = None, params: dict | None = None) -> list[str]:
        """Direct-modeling face/edge edit — bake the result in place, do NOT append
        a replayed modifier feature (the #1 fix, WO-23). This is what a person means by
        "push a face and it stays — set in stone."

        Because evaluate() fuses the scene into a single shape, a logical object is
        a connected solid of that shape. So: evaluate the whole part, apply the op
        (the same face/edge resolution the modifier path used), split the result
        into connected solids, and write each to its own STEP under imports/ as a
        baked `import` body. The feature list becomes those baked bodies — the edit
        is baked in, the list does not grow per nudge, and disjoint pieces (a body
        dragged apart from its ring) survive as separate bodies.

        Undo works through the existing snapshot stack: every bake writes a NEW
        versioned STEP (never overwrites — mesh_import caches by source path), so
        restoring the prior feature snapshot restores the prior geometry too.
        """
        if op not in ("pushpull", "fillet", "chamfer", "shell"):
            raise InputError(f"unknown edit op {op!r}: use pushpull, fillet, chamfer or shell")
        given = catalogue.feature_input(op, params=params, target=target)
        params, tgt = given["params"], given["target"]
        prior = copy.deepcopy(self.features)
        prior_snap = self._snapshot()
        try:
            shape = evaluate(self.features, self._cache)
            if shape is None:
                raise ops.OpError("no body to edit")
            if op == "pushpull":
                new_shape = _pushed(shape, [geometry.resolve_face(shape, selector=one.get("selector"), fingerprint=one.get("fingerprint")) for one in catalogue.aims(tgt)], params)
            elif op in ("fillet", "chamfer"):
                # One target or a whole selection. The parametric door takes a list of edges, so
                # the direct door has to as well, or falling back from it would quietly treat a
                # 12-edge chamfer as a 1-edge one.
                raw_edges = tgt.get("edges") if isinstance(tgt.get("edges"), list) else [tgt]
                eis = [
                    geometry.resolve_edge(shape, selector=e.get("selector"), fingerprint=e.get("fingerprint"))
                    for e in raw_edges if isinstance(e, dict)
                ]
                if not eis:
                    raise ops.OpError("edge modifier has no targets")
                # Two clicked edges can land on the same kernel edge; the kernel refuses a repeat,
                # and direct modeling has no reason to care which duplicate came first.
                unique = list({ei.ordinal: ei for ei in eis}.values())
                size = float(params.get("size", 1.0))
                new_shape = (ops.fillet_edges if op == "fillet" else ops.chamfer_edges)(shape, unique, size)
            else:
                fi = geometry.resolve_face(shape, selector=tgt.get("selector"), fingerprint=tgt.get("fingerprint"))
                new_shape = ops.shell(shape, [fi], float(params.get("thickness", 2.0)))

            imports_dir = os.path.join(self.dir, "imports")
            os.makedirs(imports_dir, exist_ok=True)
            new_feats: list[Feature] = []
            for piece in geometry.connected_solids(new_shape):
                bid = self._new_id("body")
                rel = self._imports_rel(piece, "body")  # content-addressed (undo-safe)
                geometry.write_shape(piece, os.path.join(self.forma_root, rel))
                new_feats.append(Feature(id=bid, type="import",
                                         params={"source": rel, "baked": True},
                                         transform={}, mode="add"))
            self.features = new_feats
            self._invalidate_cache()
            self._commit(prior)
        except Exception:
            # A failed bake must be indistinguishable from no edit: neither the
            # source feature tree nor the next id may leak into future history.
            self.features = [feature_from_dict(data) for data in prior_snap["features"]]
            self._next = prior_snap["next"]
            self._invalidate_cache()
            raise
        self._push_undo(prior_snap)
        return [f.id for f in new_feats]

    def _find(self, fid: str) -> Feature:
        for f in self.features:
            if f.id == fid:
                return f
        raise InputError(f"there is no feature {fid!r} in this part",
                         hint=f"Its features are {', '.join(f.id for f in self.features) or 'none yet'}.")

    def state(self) -> dict:
        return {"name": self.name,
                "features": [asdict(f) for f in self.features],
                "featureCount": len(self.features),
                "canUndo": self.can_undo(),
                "canRedo": self.can_redo(),
                **({"warnings": self.warnings} if self.warnings else {})}
