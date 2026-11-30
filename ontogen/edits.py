"""Apply typed edits. Pure functions: the input model is never mutated."""
from __future__ import annotations

from .naming import fold, local_name
from .schema import KIND_FR, ROLE_FR, Attribute, Edit, EditResult, OntClass, OntologyModel, Rejected, Relation

LLM = "llm"


class EditError(ValueError):
    pass


def apply_edits(
    model: OntologyModel, edits: list[Edit], actor: str, origin: str | None = None
) -> tuple[OntologyModel, list[EditResult]]:
    """Apply edits one by one; a refused edit is reported and changes nothing."""
    current, results = model, []
    for e in edits:
        candidate = current.model_copy(deep=True)
        try:
            message = _apply(candidate, e, actor, origin or ("llm" if actor == LLM else "expert"))
        except EditError as err:
            results.append(EditResult(edit=e, applied=False, message=str(err)))
        else:
            before = {x.name for _, x in current.elements()}
            new = [x.name for _, x in candidate.elements() if x.name not in before]
            current = candidate
            results.append(EditResult(edit=e, applied=True, message=message, name=new[0] if new else e.name or ""))
    return current, results


def _collection(m: OntologyModel, kind: str) -> list:
    return {"class": m.classes, "relation": m.relations, "attribute": m.attributes}[kind]


def _need_class(m: OntologyModel, name: str | None, role: str) -> str:
    if not name:
        raise EditError(f"{ROLE_FR.get(role, role)} est obligatoire")
    if m.cls(name) is None:
        # accept a label where a name is expected: models and humans both do it
        match = [c.name for c in m.classes if fold(c.label) == fold(name)]
        if len(match) != 1:
            raise EditError(f"{ROLE_FR.get(role, role)} « {name} » n'est pas une classe du modèle")
        return match[0]
    return name


def _find(m: OntologyModel, kind: str, name: str | None):
    found = m.get(name or "")
    if not found or found[0] != kind:
        raise EditError(f"aucun(e) {KIND_FR[kind]} nommé(e) « {name} »")
    return found[1]


def _guard(e, actor: str) -> None:
    if actor == LLM and e.locked:
        raise EditError(f"« {e.name} » a été validé par l'expert : un modèle ne peut pas le modifier")


def _unique_name(m: OntologyModel, label: str, owner: str | None) -> str:
    base = local_name(label)
    if not m.get(base):
        return base
    if owner and not m.get(f"{owner}_{base}"):
        return f"{owner}_{base}"
    i = 2
    while m.get(f"{base}_{i}"):
        i += 1
    return f"{base}_{i}"


def _set_parent(m: OntologyModel, c: OntClass, parent: str | None) -> None:
    if parent == "":
        c.parent = None
    elif parent is not None:
        p = _need_class(m, parent, "parent")
        if c.name in m.ancestors(p):
            raise EditError(f"placer « {c.name} » sous « {p} » créerait un cycle")
        c.parent = p


def _union(a: list, b: list) -> list:
    return a + [x for x in b if x not in a]


def _apply(m: OntologyModel, e: Edit, actor: str, origin: str) -> str:
    return {"add": _add, "update": _update, "remove": _remove, "merge": _merge}[e.op](m, e, actor, origin)


def _add(m: OntologyModel, e: Edit, actor: str, origin: str) -> str:
    if not e.label or not fold(e.label):
        raise EditError("un libellé est obligatoire")
    key = fold(e.label)
    if actor == LLM and any(r.kind == e.kind and fold(r.label) == key for r in m.rejected):
        raise EditError(f"« {e.label} » a été écarté par l'expert")
    if actor != LLM:  # an expert may change their mind
        m.rejected = [r for r in m.rejected if not (r.kind == e.kind and fold(r.label) == key)]
    common = dict(
        label=e.label.strip(), definition=e.definition or "", synonyms=e.synonyms or [],
        translation=(e.translation or "").strip(), translation_synonyms=e.translation_synonyms or [],
        origin=origin, rationale=e.rationale, locked=actor != LLM,
    )
    if e.kind == "class":
        if any(fold(c.label) == key for c in m.classes):
            raise EditError(f"la classe « {e.label} » existe déjà")
        c = OntClass(name=_unique_name(m, e.label, None), **common)
        m.classes.append(c)
        _set_parent(m, c, e.parent)
        return f"classe {c.name} ajoutée"
    domain = _need_class(m, e.domain, "domain")
    if e.kind == "relation":
        rng = _need_class(m, e.range, "range")
        if any(fold(r.label) == key and (r.domain, r.range) == (domain, rng) for r in m.relations):
            raise EditError(f"la relation « {e.label} » existe déjà entre ces classes")
        r = Relation(name=_unique_name(m, e.label, domain), domain=domain, range=rng, **common)
        m.relations.append(r)
        return f"relation {r.name} ajoutée"
    if any(fold(a.label) == key and a.domain in m.ancestors(domain) for a in m.attributes):
        raise EditError(f"l'attribut « {e.label} » existe déjà sur « {domain} » ou une classe parente")
    a = Attribute(
        name=_unique_name(m, e.label, domain), domain=domain, datatype=e.datatype or "string",
        allowed_values=e.allowed_values or [], **common,
    )
    m.attributes.append(a)
    return f"attribut {a.name} ajouté"


def _update(m: OntologyModel, e: Edit, actor: str, origin: str) -> str:
    x = _find(m, e.kind, e.name)
    _guard(x, actor)
    if e.label is not None:  # the local name stays stable when a label is reworded
        if not fold(e.label):
            raise EditError("le libellé ne peut pas être vide")
        if e.kind == "class" and any(
            c.name != x.name and fold(c.label) == fold(e.label) for c in m.classes
        ):
            raise EditError(f"la classe « {e.label} » existe déjà : fusionnez plutôt")
        x.label = e.label.strip()
    if e.definition is not None:
        x.definition = e.definition
    if e.synonyms is not None:
        x.synonyms = e.synonyms
    if e.translation is not None:
        x.translation = e.translation.strip()
    if e.translation_synonyms is not None:
        x.translation_synonyms = e.translation_synonyms
    if e.kind == "class":
        _set_parent(m, x, e.parent)
    else:
        if e.domain is not None:
            x.domain = _need_class(m, e.domain, "domain")
        if e.kind == "relation" and e.range is not None:
            x.range = _need_class(m, e.range, "range")
        if e.kind == "attribute":
            if e.datatype is not None:
                x.datatype = e.datatype
            if e.allowed_values is not None:
                x.allowed_values = e.allowed_values
    if e.rationale:
        x.rationale = e.rationale
    if actor != LLM:
        x.locked = True
    return f"{KIND_FR[e.kind]} {x.name} modifié(e)"


def _remove(m: OntologyModel, e: Edit, actor: str, origin: str) -> str:
    x = _find(m, e.kind, e.name)
    _guard(x, actor)
    dependents: list = []
    if e.kind == "class":
        children = [c for c in m.classes if c.parent == x.name]
        dependents = [r for r in m.relations if x.name in (r.domain, r.range)]
        dependents += [a for a in m.attributes if a.domain == x.name]
        for d in dependents + children:
            _guard(d, actor)
        for c in children:
            c.parent = x.parent
        gone = {d.name for d in dependents}
        m.relations = [r for r in m.relations if r.name not in gone]
        m.attributes = [a for a in m.attributes if a.name not in gone]
    _collection(m, e.kind).remove(x)
    if actor != LLM:
        m.rejected.append(Rejected(kind=e.kind, label=x.label, reason=e.rationale))
    extra = f", ainsi que {len(dependents)} relation(s) ou attribut(s) qui l'utilisaient" if dependents else ""
    return f"{KIND_FR[e.kind]} {x.name} supprimé(e){extra}"


def _merge(m: OntologyModel, e: Edit, actor: str, origin: str) -> str:
    src, dst = _find(m, e.kind, e.name), _find(m, e.kind, e.merge_into)
    if src is dst:
        raise EditError("impossible de fusionner un élément avec lui-même")
    _guard(src, actor)
    _guard(dst, actor)
    if e.kind == "class":
        for x in [*m.relations, *m.attributes, *m.classes]:
            if src.name in (getattr(x, f, None) for f in ("domain", "range", "parent")) and x is not dst:
                _guard(x, actor)
        # dst may sit below src; detach it first so no cycle can appear
        if src.name in m.ancestors(dst.name):
            dst.parent = src.parent if src.parent != dst.name else None
        for c in m.classes:
            if c.parent == src.name and c is not dst:
                c.parent = dst.name if c.name not in m.ancestors(dst.name) else dst.parent
        for r in m.relations:
            r.domain = dst.name if r.domain == src.name else r.domain
            r.range = dst.name if r.range == src.name else r.range
        for a in m.attributes:
            a.domain = dst.name if a.domain == src.name else a.domain
        for q in m.cqs:
            q.anchor = dst.name if q.anchor == src.name else q.anchor
    names = [fold(s) for s in dst.synonyms] + [fold(dst.label)]
    dst.synonyms += [s for s in [src.label, *src.synonyms] if fold(s) not in names]
    seen = {fold(s) for s in [dst.translation, *dst.translation_synonyms] if s}
    if not dst.translation:
        dst.translation = src.translation
    dst.translation_synonyms += [s for s in [src.translation, *src.translation_synonyms]
                                 if s and fold(s) not in seen | {fold(dst.translation)}]
    dst.evidence = _union(dst.evidence, src.evidence)
    dst.definition = dst.definition or src.definition
    if e.kind == "attribute":
        dst.allowed_values = _union(dst.allowed_values, src.allowed_values)
    _collection(m, e.kind).remove(src)
    _rename_in_cqs(m, src.name, dst.name)
    if e.kind == "class":
        _drop_duplicates(m)
    if actor != LLM:
        dst.locked = True
    return f"{src.name} fusionné dans {dst.name}"


def _rename_in_cqs(m: OntologyModel, old: str, new: str) -> None:
    for q in m.cqs:
        for s in q.steps:
            s.relation = new if s.relation == old else s.relation
        q.attributes = list(dict.fromkeys(new if a == old else a for a in q.attributes))


def _drop_duplicates(m: OntologyModel) -> None:
    """After a class merge, collapse relations/attributes that became identical."""
    for coll, key in (
        (m.relations, lambda r: (fold(r.label), r.domain, r.range)),
        (m.attributes, lambda a: (fold(a.label), a.domain)),
    ):
        seen: dict = {}
        for x in list(coll):
            first = seen.setdefault(key(x), x)
            if first is not x:
                first.evidence = _union(first.evidence, x.evidence)
                first.locked = first.locked or x.locked
                coll.remove(x)
                _rename_in_cqs(m, x.name, first.name)
