"""Explicit, hash-bound seam construction for two equal boundary loops."""
from __future__ import annotations
import json, math
from collections import Counter
from pathlib import Path
from typing import Any
from modularcharacter.core.body_prior_candidate import _read_ascii_ply
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.jsonfile import write_json

class BodyPriorSeamError(ValueError):
    """A seam cannot be constructed safely."""

def _edges(faces):
    result = {}
    for face in faces:
        for a,b in ((face[0],face[1]),(face[1],face[2]),(face[2],face[0])):
            result.setdefault(tuple(sorted((a,b))), []).append((a,b))
    return result

def _loop(value: Any, name: str, count: int, edges) -> list[int]:
    if not isinstance(value,list) or len(value)<3:
        raise BodyPriorSeamError(f"{name} must contain at least three indices")
    if any(type(i) is not int or i<0 or i>=count for i in value) or len(set(value))!=len(value):
        raise BodyPriorSeamError(f"{name} contains invalid or repeated indices")
    directions=[]
    for a,b in zip(value,value[1:]+value[:1],strict=True):
        uses=edges.get(tuple(sorted((a,b))),[])
        if len(uses)!=1: raise BodyPriorSeamError(f"{name} contains an edge that is not a boundary edge")
        directions.append(uses[0]==(a,b))
    if all(directions): return value
    if not any(directions): return list(reversed(value))
    raise BodyPriorSeamError(f"{name} does not follow a consistent boundary direction")

def stitch_body_prior_boundary_loops(*, mesh_path: Path, seam_spec_path: Path, output_path: Path) -> dict[str,Any]:
    mesh=Path(mesh_path).expanduser().resolve(); spec_path=Path(seam_spec_path).expanduser().resolve()
    output=Path(output_path).expanduser().resolve(); manifest=output.with_suffix(output.suffix+".seam.json")
    if not mesh.is_file() or not spec_path.is_file(): raise BodyPriorSeamError("mesh and seam specification must exist")
    if output in {mesh,spec_path} or manifest in {mesh,spec_path} or output.exists() or manifest.exists():
        raise BodyPriorSeamError("output mesh and manifest must be new paths")
    try: spec=json.loads(spec_path.read_text(encoding="utf-8"))
    except (OSError,UnicodeError,json.JSONDecodeError) as error: raise BodyPriorSeamError(f"cannot read seam specification: {error}") from error
    if not isinstance(spec,dict) or spec.get("schema_version")!="1.0": raise BodyPriorSeamError("unsupported seam specification schema")
    if spec.get("mesh_sha256")!=sha256_file(mesh): raise BodyPriorSeamError("seam specification is not bound to this exact mesh")
    gap=spec.get("max_gap")
    if isinstance(gap,bool) or not isinstance(gap,(int,float)) or not math.isfinite(gap) or gap<=0:
        raise BodyPriorSeamError("max_gap must be a finite positive number")
    vertices,faces=_read_ascii_ply(mesh); loops=spec.get("boundary_loops")
    if not isinstance(loops,dict): raise BodyPriorSeamError("boundary_loops must contain loop_a and loop_b")
    edges=_edges(faces); a=_loop(loops.get("loop_a"),"loop_a",len(vertices),edges); b=_loop(loops.get("loop_b"),"loop_b",len(vertices),edges)
    if len(a)!=len(b): raise BodyPriorSeamError("boundary loops must have equal vertex counts")
    if set(a)&set(b): raise BodyPriorSeamError("boundary loops must not share vertices")
    rb=list(reversed(b)); best=None
    for offset in range(len(a)):
        paired=rb[offset:]+rb[:offset]
        gaps=[math.dist(vertices[x],vertices[y]) for x,y in zip(a,paired,strict=True)]
        score=sum(x*x for x in gaps)
        if best is None or score<best[0]: best=(score,offset,paired,gaps)
    assert best is not None
    _,offset,paired,gaps=best
    if any(not math.isfinite(x) or x>gap for x in gaps): raise BodyPriorSeamError("a paired boundary vertex exceeds max_gap")
    seam=[]
    for i in range(len(a)):
        j=(i+1)%len(a); seam.extend(((a[j],a[i],paired[i]),(a[j],paired[i],paired[j])))
    combined=[*faces,*seam]
    incidence=Counter(tuple(sorted((x,y))) for f in combined for x,y in ((f[0],f[1]),(f[1],f[2]),(f[2],f[0])))
    if any(n>2 for n in incidence.values()): raise BodyPriorSeamError("seam would introduce a non-manifold edge")
    if any(incidence[tuple(sorted((x,y)))]!=2 for loop in (a,paired) for x,y in zip(loop,loop[1:]+loop[:1],strict=True)):
        raise BodyPriorSeamError("seam failed to close a requested boundary edge")
    if len({tuple(sorted(f)) for f in combined})!=len(combined): raise BodyPriorSeamError("seam would introduce a duplicate triangle")
    for f in seam:
        p,q,r=(vertices[i] for i in f); u=[q[k]-p[k] for k in range(3)]; v=[r[k]-p[k] for k in range(3)]
        cross=(u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0])
        if math.sqrt(sum(x*x for x in cross))<=1e-12: raise BodyPriorSeamError("seam would introduce a zero-area triangle")
    with output.open("x",encoding="ascii",newline="\n") as stream:
        stream.write("ply\nformat ascii 1.0\n"); stream.write(f"element vertex {len(vertices)}\n")
        stream.write("property float x\nproperty float y\nproperty float z\n")
        stream.write(f"element face {len(combined)}\nproperty list uchar int vertex_indices\nend_header\n")
        for p in vertices: stream.write(f"{p[0]:.9g} {p[1]:.9g} {p[2]:.9g}\n")
        for f in combined: stream.write(f"3 {f[0]} {f[1]} {f[2]}\n")
    report={"schema_version":"1.0","status":"needs_review","approval_ready":False,
      "method":"explicit_equal_loop_cyclic_seam_v1","source_mesh_sha256":sha256_file(mesh),
      "output_mesh_sha256":sha256_file(output),"output":output.name,"boundary_loop_vertex_count":len(a),
      "seam_triangle_count":len(seam),"cyclic_offset":offset,"max_gap":gap,
      "max_observed_gap":max(gaps),"mean_observed_gap":sum(gaps)/len(gaps),
      "review_reasons":["bridge is not surface fairing or anatomical reconstruction",
      "self-intersections, normals, UVs, materials and skin weights are not checked",
      "human review remains mandatory; no approval is granted"]}
    write_json(manifest,report); return report
