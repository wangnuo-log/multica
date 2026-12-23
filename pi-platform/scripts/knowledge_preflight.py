"""Count scoped records in an immutable, operator-supplied offline snapshot."""
import hashlib
import json
import re
import stat
from collections import Counter, defaultdict
from pathlib import Path
from uuid import UUID

import knowledge_store as store


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Ambiguous snapshot")
    return result


def _access(get, workspace, project, viewer):
    if get("/api/me").get("id") != viewer:
        raise PermissionError
    roles = [m.get("role") for m in get(f"/api/workspaces/{workspace}/members")
             if m.get("user_id") == viewer and m.get("workspace_id") == workspace]
    if len(roles) != 1 or roles[0] not in ("owner", "admin", "member"):
        raise PermissionError
    path = f"/api/projects/{project}"
    row = get(path)
    visibility = row.get("visibility")
    if (row.get("workspace_id") != workspace or row.get("id") != project
            or row.get("archived_at") or visibility not in ("private", "workspace")):
        raise PermissionError
    if visibility == "private" and not any(
            m.get("project_id") == project and m.get("user_id") == viewer
            for m in get(path + "/members")["members"]):
        raise PermissionError
    return roles[0], visibility


def _attachment(root, aid, record):
    name, size = record.get("name"), record.get("size")
    try:
        if (not isinstance(name, str) or store._safe_filename(name) != name
                or type(size) is not int or size <= 0):
            return "unsafe"
        directory = root / "files" / aid
        if not all(stat.S_ISDIR(d.lstat().st_mode) for d in (directory.parent, directory)):
            return "unsafe"
        info = (directory / name).lstat()
        if not stat.S_ISREG(info.st_mode):
            return "unsafe"
        return "matched" if info.st_size == size else "changed"
    except FileNotFoundError:
        return "missing"
    except (OSError, store.StoreError):
        return "unsafe"


def _duplicate_pairs(rows):
    """Each earlier paper contributes at most once, without enumerating pairs."""
    by_doi, by_title_year, without_doi = Counter(), Counter(), Counter()
    exact = fallback = 0
    for row in rows:
        raw = row.get("doi")
        if raw is not None and not isinstance(raw, str):
            continue
        doi = store._doi_key(raw)
        if doi:
            exact += by_doi[doi]
            by_doi[doi] += 1
        elif raw and raw.strip():
            continue

        title = row.get("title")
        year = str(row.get("year") or "").strip()
        if not isinstance(title, str) or not re.fullmatch(r"[1-9][0-9]{3}", year):
            continue
        key = store._key_of(title)
        if not key:
            continue
        match = (key, year)
        # Two supplied DOIs either matched above or conflict.
        fallback += without_doi[match] if doi else by_title_year[match]
        by_title_year[match] += 1
        if not doi:
            without_doi[match] += 1
    return {"doi_pairs": exact, "title_year_pairs": fallback}


def search_terms(raw):
    if not isinstance(raw, dict) or set(raw) - {"title", "doi", "year"}:
        raise ValueError
    terms = {}
    for field in ("title", "doi", "year"):
        value = raw.get(field, "")
        if not isinstance(value, str) or len(value) > (4 if field == "year" else 160):
            raise ValueError
        value = value.strip()
        if not value:
            continue
        if field == "title":
            value = store._key_of(value)
        elif field == "doi":
            value = store._doi_key(value)
        elif not re.fullmatch(r"[1-9][0-9]{3}", value):
            raise ValueError
        if not value:
            raise ValueError
        terms[field] = value
    if not terms:
        raise ValueError
    return terms


def _search(rows, terms, source):
    items = []
    total = 0
    for row in sorted(rows, key=lambda r: r["id"]):
        title = row.get("title") if isinstance(row.get("title"), str) else ""
        doi = store._doi_key(row.get("doi")) if isinstance(row.get("doi"), str) else ""
        year = str(row.get("year") or "").strip()
        if not re.fullmatch(r"[1-9][0-9]{3}", year):
            year = ""
        if (("title" in terms and terms["title"] not in store._key_of(title))
                or ("doi" in terms and terms["doi"] != doi)
                or ("year" in terms and terms["year"] != year)):
            continue
        total += 1
        if len(items) < 50:
            items.append(dict(title=title, doi=doi, year=year))
    return dict(items=items, total=total, matched=list(terms), source=source)


def review_snapshot(root, workspace, project, viewer, bindings, get, *, evidence=None, terms=None):
    """Bindings map stable IDs to trusted (workspace, project) pairs. GET as viewer."""
    workspace, project, viewer = (str(UUID(v)) for v in (workspace, project, viewer))
    access = _access(get, workspace, project, viewer)
    root = Path(root)
    if not stat.S_ISDIR(root.lstat().st_mode):
        raise ValueError("Invalid snapshot")
    indexes = {}
    if evidence is not None:
        if (not isinstance(evidence, dict) or evidence.get("synthetic") is not True
                or not re.fullmatch(r"SYN-[0-9a-f]{12}", evidence["source"])
                or evidence["workspace"] != workspace or evidence["project"] != project):
            raise ValueError("Invalid evidence")
        indexes = evidence["indexes"]
    counts, nodes, papers, wiki = {}, {}, set(), set()
    titles = defaultdict(set)
    attachments = dict.fromkeys(("matched", "changed", "missing", "unsafe"), 0)
    citations = []
    visible_papers = []
    for kind, prefix in (("achievements", "a"), ("papers", "p"), ("entries", "e")):
        if terms is not None and kind != "papers":
            continue
        path = root / (kind + ".json")
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError("Invalid snapshot index")
        if evidence is None:
            data = store.load(root, kind)
        else:
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != indexes[kind]:
                raise ValueError("Index changed")
            data = json.loads(raw, object_pairs_hook=_unique_fields)
            if not isinstance(data.get("items"), list):
                raise ValueError("Invalid snapshot items")
        if kind == "papers":
            citations = data.get("citations", [])
        seen = set()
        for row in data["items"]:
            key = row.get("id")
            if not isinstance(key, str) or bindings.get(key) != (workspace, project):
                continue
            if not re.fullmatch(prefix + "-[0-9a-f]{8}", key) or key in seen:
                raise ValueError("Invalid or duplicate bound ID")
            seen.add(key)
            if kind == "achievements":
                for record in row.get("files", []):
                    attachments[_attachment(root, key, record)] += 1
            else:
                if kind == "papers":
                    papers.add(key)
                    visible_papers.append(row)
                    if terms is not None:
                        continue
                titles[store._key_of(row.get("title"))].add(key)
                nodes[key] = row.get("notes" if kind == "papers" else "content")
        counts[kind] = len(seen)
    if terms is not None:
        result = _search(visible_papers, terms, evidence["source"])
        if access != _access(get, workspace, project, viewer):
            raise PermissionError
        return result
    for src, body in nodes.items():
        for title in store.extract_wiki_links(body):
            targets = titles.get(store._key_of(title))
            if targets and len(targets) == 1 and src not in targets:
                wiki.add((src, next(iter(targets))))
    edges = {(c["from"], c["to"]) for c in citations
             if c.get("from") in papers and c.get("to") in papers
             and c["from"] != c["to"]}
    if evidence is not None:
        def allowed(kind):
            pairs = evidence[kind]
            if not isinstance(pairs, list) or any(
                    not isinstance(pair, list) or len(pair) != 2
                    or not all(isinstance(v, str) for v in pair) for pair in pairs):
                raise ValueError("Invalid edge list")
            return {tuple(pair) for pair in pairs}

        edges &= allowed("citations")
        wiki &= allowed("wiki_links")
        counts.update(source=evidence["source"], project=project,
                      missing_records=len(bindings) - sum(counts.values()))
    counts.update(_duplicate_pairs(visible_papers))
    counts["wiki_links"] = len(wiki)
    counts["citations"] = len(edges)
    counts["attachments"] = attachments
    if access != _access(get, workspace, project, viewer):
        raise PermissionError
    return counts


def review_manifest(directory, digest, workspace, viewer, get, *, terms=None):
    """The read-only mount and digest belong to the service, never to the request."""
    root = Path(directory)
    manifest = root / "manifest.json"
    if (not root.is_absolute() or not stat.S_ISDIR(root.lstat().st_mode)
            or not stat.S_ISREG(manifest.lstat().st_mode)):
        raise ValueError("Invalid snapshot")
    raw = manifest.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Manifest changed")
    evidence = json.loads(raw, object_pairs_hook=_unique_fields)
    if evidence["workspace"] != workspace:
        raise PermissionError
    project = evidence["project"]
    records = evidence["records"]
    if (not isinstance(records, list) or any(not re.fullmatch(r"[ape]-[0-9a-f]{8}", k)
                                             for k in records) or len(records) != len(set(records))):
        raise ValueError("Invalid binding list")
    bindings = dict.fromkeys(records, (workspace, project))
    return review_snapshot(root, workspace, project, viewer, bindings, get, evidence=evidence, terms=terms)
