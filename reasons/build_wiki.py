"""Build a static wiki from the belief network.

Exports beliefs as interlinked markdown pages grouped by topic
(word-frequency) or semantic cluster. Optionally uses an LLM to
synthesize each topic page into a coherent narrative.
"""

import hashlib
import json
import os
import re
import sys
import tempfile


_TOPIC_STOP_WORDS = {
    "the", "is", "in", "to", "of", "and", "or", "not", "as", "by",
    "via", "can", "with", "from", "than", "that", "this", "be", "has",
    "have", "it", "its", "no", "do", "if", "so", "up", "out", "all",
    "but", "get", "set", "only", "per", "use", "may", "one", "two",
    "new", "any", "each", "must", "when", "how", "also", "into",
    "over", "more", "both", "same", "own", "used", "using", "based",
    "does", "then", "for",
}


def _assign_topics(node_ids, topics):
    """Assign each node to its best-matching topic based on ID segments.

    Returns {topic_label: [node_id, ...], ...} with "Other" for unmatched.
    """
    topic_set = {t["topic"] for t in topics}
    groups = {t["topic"]: [] for t in topics}
    groups["Other"] = []

    for nid in node_ids:
        words = [w for w in re.split(r'[-._:]', nid) if w and len(w) > 2]
        matched = False
        for word in words:
            if word in topic_set:
                groups[word].append(nid)
                matched = True
                break
        if not matched:
            groups["Other"].append(nid)

    return {k: v for k, v in groups.items() if v}


def _page_name(label):
    """Sanitize a topic/cluster label to a valid markdown filename."""
    safe = re.sub(r'[^a-z0-9]+', '-', label.lower()).strip('-')
    return safe or "other"


def _format_node(node_id, node_detail, node_to_page, all_details=None):
    """Render one node as markdown with cross-reference links."""
    lines = []
    lines.append(f"### {node_id}")
    lines.append(f"**Status:** {node_detail['truth_value']}")
    lines.append("")

    # Render duplicate-of or superseded-by relationships
    metadata = node_detail.get("metadata") or {}
    if "duplicate_of" in metadata:
        canonical_id = metadata["duplicate_of"]
        page = node_to_page.get(canonical_id)
        if page:
            link = f"[{canonical_id}]({page}#{canonical_id})"
        else:
            link = canonical_id
        lines.append(f"**Duplicate of:** {link}")
        lines.append("")

    if "superseded_by" in metadata:
        new_id = metadata["superseded_by"]
        page = node_to_page.get(new_id)
        if page:
            link = f"[{new_id}]({page}#{new_id})"
        else:
            link = new_id
        lines.append(f"**Superseded by:** {link}")
        lines.append("")

    # Render defeaters from outlist
    if all_details:
        defeaters = []
        for j in node_detail.get("justifications", []):
            for o in j.get("outlist", []):
                o_detail = all_details.get(o)
                if o_detail:
                    o_meta = o_detail.get("metadata") or {}
                    if o_meta.get("defeats_node") == node_id:
                        defeaters.append((o, o_meta, o_detail.get("text", "")))
        if defeaters:
            for d_id, d_meta, d_text in defeaters:
                d_type = d_meta.get("defeater_type", "defeater")
                r_type = d_meta.get("defeat_reason_type", "")
                label = f"{d_type}, {r_type}" if r_type else d_type
                page = node_to_page.get(d_id)
                if page:
                    link = f"[{d_id}]({page}#{d_id})"
                else:
                    link = d_id
                lines.append(f"**Defeated by:** {link} ({label})")
            lines.append("")

    lines.append(node_detail["text"])
    lines.append("")

    justifications = node_detail.get("justifications", [])
    si = node_detail.get("supporting_justification")
    if si is not None and 0 <= si < len(justifications):
        designated = justifications[si]
        antecedents = set(designated.get("antecedents", []))
        other_antecedents = set()
        for idx, j in enumerate(justifications):
            if idx != si:
                for a in j.get("antecedents", []):
                    if a not in antecedents:
                        other_antecedents.add(a)
    else:
        antecedents = set()
        other_antecedents = set()
        for j in justifications:
            for a in j.get("antecedents", []):
                antecedents.add(a)

    if antecedents:
        links = []
        for a in sorted(antecedents):
            page = node_to_page.get(a)
            if page:
                links.append(f"[{a}]({page}#{a})")
            else:
                links.append(a)
        label = "**Depends on (active):**" if other_antecedents else "**Depends on:**"
        lines.append(f"{label} {', '.join(links)}")
    if other_antecedents:
        links = []
        for a in sorted(other_antecedents):
            page = node_to_page.get(a)
            if page:
                links.append(f"[{a}]({page}#{a})")
            else:
                links.append(a)
        lines.append(f"**Depends on (other):** {', '.join(links)}")

    dependents = node_detail.get("dependents", [])
    if dependents:
        links = []
        for d in sorted(dependents):
            page = node_to_page.get(d)
            if page:
                links.append(f"[{d}]({page}#{d})")
            else:
                links.append(d)
        lines.append(f"**Supports:** {', '.join(links)}")

    lines.append("")
    return "\n".join(lines)


WIKI_PAGE_PROMPT = """\
You are writing a wiki page about "{topic}" for a knowledge base built from \
a belief network (Truth Maintenance System). The page should be a coherent, \
readable narrative that synthesizes the beliefs below into an informative article.

## Guidelines

- Write in clear, encyclopedic prose — not a list of beliefs
- Use markdown headers (##, ###) to organize sections
- Start with a brief overview paragraph
- Group related beliefs into thematic sections
- Mention the status (IN = currently held, OUT = retracted) only when relevant
- Include belief IDs in parentheses after key claims so readers can trace sources, \
  e.g. "The system uses SL justifications (sl-justification-mechanism)."
- Note important dependency relationships between beliefs
- If some beliefs contradict or qualify others, explain the nuance
- Do NOT include a title — the page already has one
- Keep the page concise but comprehensive

## Beliefs

{beliefs}

Write the wiki page content now.
"""


def _format_beliefs_for_prompt(node_ids, node_details):
    """Format beliefs into a structured text block for the LLM prompt."""
    lines = []
    for nid in sorted(node_ids):
        detail = node_details.get(nid)
        if not detail:
            continue
        lines.append(f"### {nid}")
        lines.append(f"Status: {detail['truth_value']}")
        lines.append(f"Text: {detail['text']}")

        justifications = detail.get("justifications", [])
        si = detail.get("supporting_justification")
        if si is not None and 0 <= si < len(justifications):
            antecedents = set(justifications[si].get("antecedents", []))
        else:
            antecedents = set()
            for j in justifications:
                for a in j.get("antecedents", []):
                    antecedents.add(a)
        if antecedents:
            lines.append(f"Depends on: {', '.join(sorted(antecedents))}")

        dependents = detail.get("dependents", [])
        if dependents:
            lines.append(f"Supports: {', '.join(sorted(dependents))}")
        lines.append("")
    return "\n".join(lines)


def generate_wiki_page(topic, node_ids, node_details, model, timeout):
    """Generate a wiki page for a topic group using an LLM."""
    from .llm import invoke_model

    beliefs_text = _format_beliefs_for_prompt(node_ids, node_details)
    prompt = WIKI_PAGE_PROMPT.format(topic=topic, beliefs=beliefs_text)
    return invoke_model(prompt, model=model, timeout=timeout)


def _linkify(content, current_page, node_to_page, all_ids):
    """Replace cross-page belief IDs with markdown links."""
    for nid in sorted(all_ids, key=len, reverse=True):
        target = node_to_page.get(nid)
        if not target or target == current_page:
            continue
        if nid not in content:
            continue
        if "[" + nid + "](" in content:
            continue
        link = "[" + nid + "](" + target + "#" + nid + ")"
        pattern = r'(?<![a-z0-9\-])' + re.escape(nid) + r'(?![a-z0-9\-])'
        content = re.sub(pattern, link, content)
    return content


_RESERVED_SLUGS = {"index"}

MANIFEST_NAME = ".build-wiki-manifest"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_manifest(output_dir):
    """The {file name: set of sha256} an earlier build recorded; {} if none is readable.

    A name normally has one hash; while a build runs it may have two
    (the content before and after this build), see write_pages.
    """
    try:
        with open(os.path.join(output_dir, MANIFEST_NAME)) as f:
            files = json.load(f).get("files", {})
    except (OSError, ValueError, AttributeError):
        return {}
    if not isinstance(files, dict):
        return {}
    result = {}
    for name, value in files.items():
        hashes = [value] if isinstance(value, str) else value
        if isinstance(name, str) and isinstance(hashes, list):
            kept = {h for h in hashes if isinstance(h, str)}
            if kept:
                result[name] = kept
    return result


def _write_manifest(output_dir, files):
    """Replace the manifest atomically with {file name: set of sha256}.

    The temporary file is created anew (O_EXCL), so a file or symlink a
    user left under a similar name is never written through.
    """
    manifest = {
        "about": "Files written by 'reasons build-wiki'; the next build "
                 "removes those it no longer writes.",
        "files": {name: (next(iter(h)) if len(h) == 1 else sorted(h))
                  for name, h in sorted(files.items())},
    }
    fd, tmp = tempfile.mkstemp(dir=output_dir, prefix=MANIFEST_NAME + ".",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(manifest, f, indent=2)
            f.write("\n")
        os.replace(tmp, os.path.join(output_dir, MANIFEST_NAME))
    except BaseException:
        if os.path.lexists(tmp):
            os.unlink(tmp)
        raise


def _write_file(path, data):
    with open(path, "wb") as f:
        f.write(data)


def _file_hash(path):
    with open(path, "rb") as f:
        return _sha256(f.read())


def _is_plain_file(path):
    return not os.path.islink(path) and os.path.isfile(path)


def _removable_path(output_dir, name, entries):
    """Path of a manifest entry the build may remove, or None.

    The name must be an entry of output_dir exactly as listed (so a bare
    name, in the case the file system holds; no path, "..", or case
    variant of another file), a regular file and not a symlink, and a
    .md name other than the manifest.
    """
    if not name.endswith(".md") or name == MANIFEST_NAME:
        return None
    if name not in entries:
        return None
    path = os.path.join(output_dir, name)
    if not _is_plain_file(path):
        return None
    return path


def write_pages(output_dir, pages, remove_stale=True):
    """Write pages to output_dir and remove the pages of an earlier build.

    pages: {file name: text}. The manifest records a file as the tool's
    only when it did not exist before this build wrote it, when its
    bytes just before this build equal what this build writes to it
    (the tool's own earlier output, so a directory built without a
    manifest is taken over in one build), or when the previous manifest
    named it with the hash of those bytes. Any other file at a page's
    name is overwritten (as before) but not recorded, and is listed
    under "overwritten".

    A file is removed only when the previous manifest names it, this
    build does not write it, it is a plain .md file listed in output_dir
    under exactly that name, and its content still has a recorded hash
    (a page edited by hand is kept, listed under "kept", and no longer
    recorded). With remove_stale=False (a build that writes no topic
    page) nothing is removed; the earlier pages stay recorded and are
    listed under "left".

    The manifest is written before any page, naming every page this
    build will write beside the earlier ones, so an interrupted build
    leaves no written page unrecorded; it is rewritten at the end.

    Returns {"removed", "kept", "overwritten", "left"}: lists of names.
    """
    os.makedirs(output_dir, exist_ok=True)
    previous = _read_manifest(output_dir)

    plan = {}
    overwritten = []
    for name, text in pages.items():
        data = text.encode("utf-8")
        path = os.path.join(output_dir, name)
        owned = not os.path.lexists(path)
        if not owned and _is_plain_file(path):
            with open(path, "rb") as f:
                current = f.read()
            owned = current == data or (
                name in previous and _sha256(current) in previous[name])
        plan[name] = (data, _sha256(data), owned)
        if not owned:
            overwritten.append(name)

    interim = {name: set(hashes) for name, hashes in previous.items()}
    for name, (_, digest, owned) in plan.items():
        if owned:
            interim.setdefault(name, set()).add(digest)
        else:
            interim.pop(name, None)
    _write_manifest(output_dir, interim)

    for name, (data, _, _) in plan.items():
        _write_file(os.path.join(output_dir, name), data)

    recorded = {name: {digest} for name, (_, digest, owned) in plan.items() if owned}
    entries = set(os.listdir(output_dir))
    written_lower = {name.lower() for name in plan}
    removed, kept, left = [], [], []
    for name in sorted(previous):
        if name in plan or name.lower() in written_lower:
            continue
        path = _removable_path(output_dir, name, entries)
        if path is None:
            continue
        digest = _file_hash(path)
        if digest not in previous[name]:
            kept.append(name)
            continue
        if not remove_stale:
            left.append(name)
            recorded[name] = {digest}
            continue
        os.remove(path)
        removed.append(name)

    _write_manifest(output_dir, recorded)
    return {"removed": removed, "kept": kept,
            "overwritten": sorted(overwritten), "left": left}


def build_wiki(node_details, groups, output_dir, model="", timeout=300,
               parallel=0):
    """Write index.md and per-group pages to output_dir.

    Pages an earlier build wrote and this one does not are removed (see
    write_pages); the result lists them under "removed".

    Args:
        node_details: {node_id: show_node dict}
        groups: {group_label: [node_id, ...]}
        output_dir: directory to write markdown files into
        model: LLM model for page generation (empty = no LLM)
        timeout: LLM timeout in seconds
        parallel: number of concurrent LLM workers (0 = sequential)
    """
    os.makedirs(output_dir, exist_ok=True)
    pages: dict[str, str] = {}

    used_slugs: dict[str, str] = {}
    label_to_file: dict[str, str] = {}
    for label in groups:
        slug = _page_name(label)
        if slug in _RESERVED_SLUGS:
            slug = f"{slug}-topic"
        while slug in used_slugs:
            slug = f"{slug}-2"
        used_slugs[slug] = label
        label_to_file[label] = slug + ".md"

    node_to_page = {}
    for label, nids in groups.items():
        page_file = label_to_file[label]
        for nid in nids:
            node_to_page[nid] = page_file

    index_lines = ["# Belief Wiki", ""]
    index_lines.append("| Topic | Beliefs |")
    index_lines.append("|-------|---------|")
    for label in sorted(groups, key=lambda l: (-len(groups[l]), l)):
        page_file = label_to_file[label]
        count = len(groups[label])
        index_lines.append(f"| [{label}]({page_file}) | {count} |")
    index_lines.append("")

    total = sum(len(nids) for nids in groups.values())
    index_lines.append(f"*{total} beliefs across {len(groups)} pages*")
    index_lines.append("")

    pages["index.md"] = "\n".join(index_lines)

    total_groups = len(groups)
    generated_content: dict[str, str] = {}

    if model and parallel > 0:
        from concurrent.futures import ThreadPoolExecutor, as_completed

        def _gen(label, nids):
            return label, generate_wiki_page(label, nids, node_details,
                                             model, timeout)

        with ThreadPoolExecutor(max_workers=parallel) as executor:
            futures = {
                executor.submit(_gen, label, nids): label
                for label, nids in groups.items()
            }
            done = 0
            for future in as_completed(futures):
                label = futures[future]
                done += 1
                try:
                    _, content = future.result()
                    generated_content[label] = content
                    print(f"  Generated {label} ({done}/{total_groups})",
                          file=sys.stderr)
                except Exception as e:
                    print(f"  WARN: {label} failed: {e} ({done}/{total_groups})",
                          file=sys.stderr)
    elif model:
        for i, (label, nids) in enumerate(groups.items(), 1):
            print(f"  Generating {label} ({i}/{total_groups})...",
                  file=sys.stderr)
            try:
                generated_content[label] = generate_wiki_page(
                    label, nids, node_details, model, timeout)
            except Exception as e:
                print(f"  WARN: {label} failed: {e}", file=sys.stderr)

    for label, nids in groups.items():
        page_file = label_to_file[label]
        page_lines = [f"# {label}", ""]
        page_lines.append(f"[Back to index](index.md)")
        page_lines.append("")
        if label in generated_content:
            page_lines.append(generated_content[label])
            page_lines.append("")
        else:
            for nid in sorted(nids):
                detail = node_details.get(nid)
                if detail:
                    page_lines.append(_format_node(nid, detail, node_to_page, all_details=node_details))
        page_text = "\n".join(page_lines)
        page_text = _linkify(page_text, page_file, node_to_page,
                             node_details.keys())
        pages[page_file] = page_text

    cleanup = write_pages(output_dir, pages, remove_stale=bool(groups))
    return {"output_dir": output_dir, "pages": len(groups), "total_nodes": total,
            **cleanup}
