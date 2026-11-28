"""Search the reviewed local corpus and admit operator-supplied source extracts."""
import argparse
from collections import Counter
from datetime import date
from functools import lru_cache
import hashlib
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
from urllib.parse import urlsplit

from .config import ROOT

DATA = Path(__file__).with_name("knowledge_data")
CONCEPTS = (
    {"pcb", "board", "gerber", "drill", "footprint", "trace", "copper"},
    {"fastener", "screw", "mount", "mounting", "boss", "thread"},
    {"milling", "machining", "cnc", "endmill"},
    {"fdm", "filament", "fused", "extrusion"},
    {"mjf", "nylon", "fusion", "pa12", "powder", "sls"},
    {"pico", "rp2040", "micropython", "gpio", "adc", "sdk"},
    {"flash", "firmware", "swd", "programming", "uf2", "hex"},
    {"budget", "cost", "price", "usd"},
    {"clearance", "interference", "fit", "collision", "tolerance"},
    {"metal", "slm", "316l", "steel", "titanium"},
)


def words(text):
    return set(re.findall(r"[\w.-]{2,}", text.casefold()))


@lru_cache(maxsize=1)
def embedding_basis():
    """Fit a small latent-semantic space to reviewed engineering summaries."""
    import numpy as np

    corpus = [words(row["title"] + " " + row["text"])
              for row in json.loads((DATA / "documents.json").read_text(encoding="utf-8"))]
    corpus.extend(CONCEPTS)
    terms = sorted(set().union(*corpus))
    index = {word: column for column, word in enumerate(terms)}
    matrix = np.zeros((len(corpus), len(terms)))
    for row, vocabulary in enumerate(corpus):
        for word in vocabulary:
            matrix[row, index[word]] = 1 / math.sqrt(len(vocabulary))
    _, _, vectors = np.linalg.svd(matrix, full_matrices=False)
    return {word: vectors[:16, offset] for word, offset in index.items()}


def embedding(terms):
    import numpy as np
    basis = embedding_basis()
    coordinates = [basis[word] for word in terms if word in basis]
    if not coordinates:
        return np.zeros(16)
    vector = np.mean(coordinates, axis=0)
    return vector / max(np.linalg.norm(vector), 1e-12)


def ranked(query, candidates, limit=8):
    terms = words(query)
    if not terms:
        return candidates[:limit]
    vocabulary = [words(row["text"] + " " + row.get("title", "")) for row in candidates]
    document_frequency = Counter(word for vocab in vocabulary for word in vocab)
    query_embedding = embedding(terms)
    weighted = []
    for row, vocab in zip(candidates, vocabulary):
        lexical = sum(math.log1p(len(candidates) / document_frequency[word]) for word in terms & vocab)
        concepts = sum(bool(terms & concept) and bool(vocab & concept) for concept in CONCEPTS)
        semantic = float(query_embedding @ embedding(vocab))
        score = lexical + concepts * .45 + max(0, semantic - .35)
        if score:
            weighted.append((score, row))
    return [row for _, row in sorted(weighted, key=lambda item: -item[0])[:limit]]


def load_records(filename):
    content = json.loads((DATA / filename).read_text(encoding="utf-8"))
    external = ROOT / "engineering-knowledge" / filename
    if external.is_file():
        additions = json.loads(external.read_text(encoding="utf-8"))
        content = [*content, *additions]
    return list({record["id"]: record for record in content}.values())


def profiles():
    return load_records("profiles.json")


def search(query, limit=8):
    rows = load_records("documents.json")
    for profile in profiles():
        for rule in profile["rules"]:
            metadata = {field: profile[field] for field in ("manufacturer", "process", "material", "tier")}
            section = rule.get("section") or rule["parameter"]
            rows.append({"id": rule["id"], "title": f'{profile["manufacturer"]} {profile["process"]} {section}',
                         **{field: rule.get(field) for field in ("source_url", "section", "retrieved")},
                         "version": profile["version"], "verification": rule.get("verification") or "unverified",
                         "text": json.dumps({**metadata, **rule}, ensure_ascii=False)})
    return ranked(query, rows, limit)


class HTMLText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.fragments = []
        self.ignored = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript"}:
            self.ignored += 1
        if tag in {"td", "th"}:
            self.fragments.append(" | ")
        elif tag in {"tr", "p", "li", "br", "h1", "h2", "h3", "h4"}:
            self.fragments.append("\n" + ("# " if tag.startswith("h") else ""))

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript"}:
            self.ignored = max(0, self.ignored - 1)

    def handle_data(self, data):
        if not self.ignored and data.strip():
            self.fragments.append(data.strip() + " ")


def extract(path):
    if path.suffix.lower() == ".pdf":
        tool = shutil.which("pdftotext")
        if not tool:
            raise ValueError("Install pdftotext or supply a pre-extracted text file.")
        result = subprocess.run([tool, "-layout", str(path), "-"], capture_output=True, timeout=20, check=True)
        return result.stdout.decode("utf-8")
    raw = path.read_text(encoding="utf-8")
    if path.suffix.lower() in {".html", ".htm"}:
        parser = HTMLText()
        parser.feed(raw)
        return "".join(parser.fragments)
    return raw


def ingest(path, source, title, version):
    parsed = urlsplit(source)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username:
        raise ValueError("Supply an official HTTPS source URL.")
    if path.stat().st_size > 2_000_000:
        raise ValueError("Use a text extract under 2 MB.")
    raw = extract(path)
    if not raw.strip():
        raise ValueError("The source extract is empty.")
    destination = ROOT / "engineering-knowledge" / "documents.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    document_id = hashlib.sha256((source + "\n" + version + "\n" + raw).encode()).hexdigest()[:24]
    records = json.loads(destination.read_text(encoding="utf-8")) if destination.exists() else []
    records = [record for record in records if not record["id"].startswith(document_id + "-")]
    section = "Document"
    lines = []
    def flush():
        if lines:
            records.append({"id": f"{document_id}-{len(records)}", "title": title, "section": section,
                            "source_url": source, "version": version, "retrieved": date.today().isoformat(),
                            "verification": "unverified", "text": "\n".join(lines)})
            lines.clear()
    for line in raw.splitlines():
        if line.lstrip().startswith("#"):
            flush()
            section = line.lstrip("# ").strip()
        if len(line) > 4000:
            raise ValueError("Keep individual source lines under 4,000 characters.")
        if lines and sum(map(len, lines)) + len(line) > 2400:
            flush()
        lines.append(line)
    flush()
    temporary = destination.with_suffix(".tmp")
    temporary.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("text_file", type=Path)
    parser.add_argument("--source", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    ingest(args.text_file, args.source, args.title, args.version)

