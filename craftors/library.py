"""Design library: retrieval over published designs so the AI can adapt a verified design instead of starting over.

Each published revision is parsed into a clean, versioned JSON document (no free-form CAD, no executable
content). Retrieval is hybrid:
  - BM25 (Okapi, k1=1.2, b=0.75) over field-labeled tokens of the clean document, scored in Python over the
    caller's accessible documents.
  - Dense embeddings stored in PostgreSQL with pgvector (cosine distance, HNSW index). Other databases keep the
    vector as JSON and score it in Python, for development and tests only.
The two rankings are fused with reciprocal rank fusion. Verified designs rank ahead of unverified ones on ties.

Embeddings come from OpenAI text-embedding-3-small at 256 dimensions when an OpenAI key is configured. Without
one, a deterministic signed feature-hashing vector is used. It is lexical, not semantic, and is labeled as such.
Document text is untrusted data whenever it reaches a model.
"""
from collections import Counter
import hashlib
import logging
import math
import os
import re

import httpx
from sqlalchemy import or_, select, text as sql

from .catalog import CATALOG
from .db import EMBEDDING_DIMENSIONS, DesignDocument, Project, Revision
from .devices import DEVICES

log = logging.getLogger("craftors.library")
SCHEMA = "craftors.design-document/1"
HASH_MODEL = f"hash-{EMBEDDING_DIMENSIONS}-v1"
OPENAI_MODEL = "text-embedding-3-small"
K1, B = 1.2, 0.75
RRF_K = 60
MAX_CANDIDATES = 5000
# Nominal material prices for a relative production-cost estimate, USD per gram of printed material.
PRICE_PER_G = {"PLA": 0.025, "PETG": 0.028, "ABS": 0.027, "TPU": 0.045, "PA12": 0.12, "Resin": 0.09,
               "Aluminum": 0.30, "Stainless Steel": 0.50,
               "Carbon Fiber": 0.20}
STOP = {"a", "an", "and", "the", "of", "for", "to", "with", "in", "on", "by", "is", "it", "my", "me", "make",
        "please", "can", "you", "that", "this", "design", "create", "build", "new", "i", "want", "need", "like"}


def tokens(value):
    """Lowercase alphanumeric tokens. Hyphenated identifiers also contribute their parts. Plurals fold to singular."""
    words = []
    for raw in re.findall(r"[a-z0-9][a-z0-9.-]*", str(value).casefold()):
        raw = raw.strip(".-")
        parts = [raw] + ([part for part in re.split(r"[-.]", raw) if part] if re.search(r"[-.]", raw) else [])
        for word in parts:
            if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
                word = word[:-1]
            if word and word not in STOP and (len(word) > 1 or word.isdigit()):
                words.append(word)
    return words


def document_for(project, revision):
    """The clean JSON record of a revision. Every field is derived from validated design data."""
    design, manifest = revision.design, revision.manifest or {}
    graph = design.get("graph", {})
    components = graph.get("components", [])
    report = manifest.get("engineering_report", {})
    verification = report.get("verification") or {}
    stats = {row["id"]: row.get("stats", {}) for row in manifest.get("components", [])}
    hardware = [CATALOG.get(part.get("catalog_id"), {}).get("name", part.get("catalog_id")) for part in components
                if part.get("shape") == "hardware" and part.get("catalog_id") != "m3-screw"]
    device = next((part["case"]["device_id"] for part in components if part.get("shape") == "device_case"), None)
    printed = [part for part in components if part.get("printable", True)]
    grams = sum(stats.get(part["id"], {}).get("material_g") or 0 for part in printed)
    cost = sum((stats.get(part["id"], {}).get("material_g") or 0) * PRICE_PER_G.get(part.get("material"), 0.05)
               for part in printed)
    environment = design.get("environment") or {}
    from .reference import provenance, reference_for
    reference = reference_for(project.example_key)
    return {
        "schema": SCHEMA,
        "revision_id": revision.id,
        "project_id": project.id,
        "title": design.get("name") or project.name,
        "family": design.get("family", "custom"),
        "description": (design.get("description") or "")[:600],
        "instruction": (revision.instruction or "")[:600],
        "requirements": [row[:260] for row in design.get("requirements", [])][:16],
        "parameters": {row["key"]: row["value"] for row in design.get("parameters", [])},
        "components": [{"id": part["id"], "name": part.get("name"), "shape": part.get("shape"),
                        "material": part.get("material"), "catalog_id": part.get("catalog_id"),
                        "dimensions": [round(value, 2) for value in part.get("dimensions", [])],
                        **({"case": part["case"]} if part.get("case") and part.get("shape") == "device_case" else {})}
                       for part in components],
        "hardware": hardware,
        "device": {"id": device, "name": DEVICES[device]["name"]} if device in DEVICES else None,
        "materials": sorted({part.get("material") for part in printed if part.get("material")}),
        "environment": {key: environment.get(key) for key in ("setting", "ip_target", "ambient_min_c", "ambient_max_c",
                                                                "uv_exposure", "vibration_hz")} if environment else None,
        "options": {key: design.get(key) for key in ("ventilation", "mounts", "gasket", "sealed_ports", "connector_side")},
        "verification": {key: verification.get(key) for key in ("tests", "passed", "failed", "ai_generated",
                                                                 "computational_checks_passed")},
        "manufacturing": {"printed_material_g": round(grams, 1), "estimated_material_cost_usd": round(cost, 2),
                          "cost_basis": "Printed grams times nominal material price. Excludes labor and hardware."},
        "status": report.get("status"),
        # Third-party designs keep their attribution and license with every copy of the record.
        "source": provenance(reference) if reference else None,
        "keywords": (reference.get("keywords", [])[:24] if reference else []) + blueprint_keywords(design),
        "blueprint": design.get("blueprint"),
        "modules": [use["module_id"] for use in design.get("module_uses", [])][:32],
        "physical_tests_required": (verification.get("physical_tests_required") or [])[:12],
        "evidence": {"tests": [{key: row.get(key) for key in ("id", "kind", "title", "status", "actual", "expected", "unit")}
                               for row in manifest.get("verification", [])][:24],
                     "collisions": len((manifest.get("geometry_evidence") or {}).get("collisions", [])),
                     "solids": (manifest.get("geometry_evidence") or {}).get("solid_count"),
                     "basis": "Computed by the CAD compiler and verifier. Physical tests are listed separately."},
    }


def blueprint_keywords(design):
    """Search words for a library product: its family title and the modules it is built from."""
    from .blueprints import FAMILIES
    from .modules import KINDS, catalog as modules
    words = []
    blueprint = design.get("blueprint") or {}
    if blueprint.get("key") in FAMILIES:
        from .blueprints import SYNONYMS
        words += [FAMILIES[blueprint["key"]][1], *SYNONYMS.get(blueprint["key"], [])]
    for use in design.get("module_uses", []):
        entry = modules().get(use.get("module_id"))
        if entry:
            words += [entry["title"].split(" · ")[0], *KINDS[entry["kind"]][2][:4]]
    return list(dict.fromkeys(words))[:24]


def searchable(document):
    """Field-labeled text for BM25 and embeddings. Repeating the title weights it like a heading."""
    parts = [document["title"], document["title"], document["family"], document["description"],
             document["instruction"], *document["requirements"], *document["hardware"], *document["materials"]]
    for part in document["components"]:
        parts += [part["name"] or "", part["shape"] or "", part["catalog_id"] or ""]
    if document["device"]:
        parts += [document["device"]["name"], document["device"]["id"], "case"]
    if document["environment"]:
        parts += [str(document["environment"].get("setting") or ""), str(document["environment"].get("ip_target") or "")]
        if document["environment"].get("ip_target") not in {None, "none", "IP20"}:
            parts.append("waterproof sealed")
    parts += [key for key, value in document["options"].items() if value is True]
    parts += document.get("keywords") or []
    if document.get("source"):
        parts += [document["source"]["title"], "open source", document["source"]["license"]]
    if document["verification"].get("computational_checks_passed"):
        parts.append("verified")
    return " ".join(str(part) for part in parts if part)


def embedding_model():
    if os.getenv("CRAFTORS_EMBEDDINGS", "auto") != "hash" and os.getenv("OPENAI_API_KEY"):
        return f"openai:{OPENAI_MODEL}@{EMBEDDING_DIMENSIONS}"
    return HASH_MODEL


def hashed_embedding(text):
    """Signed feature hashing of unigrams and bigrams, L2-normalized. Deterministic and lexical."""
    vector = [0.0] * EMBEDDING_DIMENSIONS
    words = tokens(text)
    for feature in [*words, *(f"{a} {b}" for a, b in zip(words, words[1:]))]:
        digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
        index = int.from_bytes(digest[:4], "little") % EMBEDDING_DIMENSIONS
        vector[index] += 1.0 if digest[4] & 1 else -1.0
    norm = math.sqrt(sum(x * x for x in vector)) or 1.0
    return [x / norm for x in vector]


def embed(text, model=None):
    """Returns (vector, model). Remote failures fall back to the hashed embedding with its own model label."""
    model = model or embedding_model()
    if model.startswith("openai:"):
        base = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        try:
            response = httpx.post(f"{base}/embeddings", timeout=15, headers={
                "Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
                json={"model": OPENAI_MODEL, "input": text[:8000], "dimensions": EMBEDDING_DIMENSIONS})
            response.raise_for_status()
            return [float(x) for x in response.json()["data"][0]["embedding"]], model
        except (httpx.HTTPError, KeyError, ValueError, IndexError) as error:
            log.warning("Embedding request failed, using hashed embedding: %s", str(error)[:160])
    return hashed_embedding(text), HASH_MODEL


def index_revision(db, revision, project=None):
    """Parse and store one revision. Re-indexing replaces the row for that revision."""
    project = project or db.get(Project, revision.project_id)
    document = document_for(project, revision)
    body = searchable(document)
    terms = Counter(tokens(body))
    vector, model = embed(body)
    row = db.scalar(select(DesignDocument).where(DesignDocument.revision_id == revision.id)) or DesignDocument(
        revision_id=revision.id)
    row.project_id, row.owner_id, row.public = project.id, project.owner_id, project.example_key is not None
    row.title, row.family = document["title"][:200], document["family"]
    row.verified = bool(document["verification"].get("computational_checks_passed")) or (
        document["status"] == "COMPLETE")
    row.document, row.text, row.terms, row.length = document, body, dict(terms), sum(terms.values())
    row.unit_cost = document["manufacturing"]["estimated_material_cost_usd"] or None
    row.embedding, row.embedding_model = vector, model
    db.add(row)
    db.flush()
    return row


def index_heads(db, limit=500):
    """Index each project's head revision that has no document yet. Used by the seed and a backfill command."""
    indexed = set(db.scalars(select(DesignDocument.revision_id)))
    count = 0
    for project in db.scalars(select(Project).where(Project.head_id.is_not(None)).limit(limit)):
        if project.head_id in indexed:
            continue
        revision = db.get(Revision, project.head_id)
        if revision:
            index_revision(db, revision, project)
            count += 1
    return count


def accessible(user_id):
    clause = DesignDocument.public.is_(True)
    return or_(clause, DesignDocument.owner_id == user_id) if user_id else clause


def bm25(query_terms, rows):
    """Okapi BM25 over the candidate rows. Returns {row id: score} for rows with a positive score."""
    if not rows or not query_terms:
        return {}
    count = len(rows)
    average = sum(row.length for row in rows) / count or 1.0
    frequency = Counter(term for row in rows for term in set(row.terms) & set(query_terms))
    scores = {}
    for row in rows:
        score = 0.0
        for term in query_terms:
            tf = row.terms.get(term, 0)
            if not tf:
                continue
            idf = math.log(1 + (count - frequency[term] + 0.5) / (frequency[term] + 0.5))
            score += idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * row.length / average))
        if score > 0:
            scores[row.id] = score
    return scores


def cosine(a, b):
    return sum(x * y for x, y in zip(a, b))


def dense(db, vector, model, user_id, exclude_project=None, limit=50):
    """Nearest documents by cosine similarity. PostgreSQL ranks in the database with pgvector."""
    if db.bind.dialect.name == "postgresql":
        literal = "[" + ",".join(f"{x:.7g}" for x in vector) + "]"
        filters = "embedding_model = :model AND (public OR owner_id = :user)"
        if exclude_project:
            filters += " AND project_id <> :project"
        rows = db.execute(sql(f"SELECT id, 1 - (embedding <=> CAST(:vector AS vector)) AS similarity "
                              f"FROM design_documents WHERE {filters} "
                              "ORDER BY embedding <=> CAST(:vector AS vector) LIMIT :limit"),
                          {"vector": literal, "model": model, "user": user_id or "", "project": exclude_project,
                           "limit": limit}).all()
        return {row.id: float(row.similarity) for row in rows}
    query = select(DesignDocument).where(accessible(user_id), DesignDocument.embedding_model == model)
    if exclude_project:
        query = query.where(DesignDocument.project_id != exclude_project)
    scored = [(row.id, cosine(vector, row.embedding)) for row in db.scalars(query.limit(MAX_CANDIDATES))
              if row.embedding]
    return dict(sorted(scored, key=lambda item: -item[1])[:limit])


def search(db, query, user_id=None, limit=5, exclude_project=None, verified_only=False):
    """Hybrid BM25 + vector search over designs the user may open. Returns ranked, explained hits."""
    query = (query or "").strip()[:1000]
    if not query:
        return []
    candidates = select(DesignDocument).where(accessible(user_id))
    if exclude_project:
        candidates = candidates.where(DesignDocument.project_id != exclude_project)
    if verified_only:
        candidates = candidates.where(DesignDocument.verified.is_(True))
    rows = {row.id: row for row in db.scalars(candidates.limit(MAX_CANDIDATES))}
    lexical = bm25(tokens(query), list(rows.values()))
    vector, model = embed(query)
    semantic = {key: value for key, value in dense(db, vector, model, user_id, exclude_project).items() if key in rows}
    fused = Counter()
    for ranking in (lexical, semantic):
        for rank, key in enumerate(sorted(ranking, key=lambda k: -ranking[k])):
            fused[key] += 1 / (RRF_K + rank + 1)
    hits = []
    for key, score in sorted(fused.items(), key=lambda item: (-item[1], not rows[item[0]].verified))[:limit]:
        row = rows[key]
        if key not in lexical and semantic.get(key, 0) < 0.2:
            continue  # A weak vector match alone is noise.
        hits.append({"document_id": row.id, "revision_id": row.revision_id, "project_id": row.project_id,
                     "title": row.title, "family": row.family, "verified": row.verified,
                     "unit_cost_usd": row.unit_cost, "score": round(score, 5),
                     "bm25": round(lexical.get(key, 0.0), 4), "cosine": round(semantic.get(key, 0.0), 4),
                     "embedding_model": model, "document": row.document})
    return hits


def summary(hit):
    """A compact, model-facing view of a hit. The whole document stays server-side."""
    document = hit["document"]
    return {"revision_id": hit["revision_id"], "title": hit["title"], "family": hit["family"],
            "verified": hit["verified"], "score": hit["score"], "device": document.get("device"),
            "hardware": document.get("hardware"), "materials": document.get("materials"),
            "parameters": document.get("parameters"), "environment": document.get("environment"),
            "verification": document.get("verification"), "manufacturing": document.get("manufacturing"),
            "source": document.get("source")}


def library_design(db, revision_id, user_id):
    """The design of an accessible library revision, or None. Access follows the document's project."""
    row = db.scalar(select(DesignDocument).where(DesignDocument.revision_id == revision_id, accessible(user_id)))
    if not row:
        return None
    revision = db.get(Revision, revision_id)
    return revision.design if revision else None
