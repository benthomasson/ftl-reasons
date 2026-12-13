"""A network a store loaded is saved by its differences from what was
loaded, and leaves the same rows a whole rewrite leaves.

Each check loads a store, edits the network in memory, then saves it
twice from the same state: through the store that loaded it (the
differences) and, on a copy of the file taken before the save, through a
store that did not load it (the whole rewrite). Every table is compared,
in the order a load or a reader sees it.
"""

import random
import shutil
import sqlite3

import pytest

from reasons import Justification, api
from reasons.storage import Storage


def dump(path):
    """Every table as a load or a reader sees it: nodes and the log in
    rowid order, justifications and sources per node in rowid order, the
    other tables as sets; the save time of network_meta left out."""
    conn = sqlite3.connect(path)
    try:
        def per_node(sql):
            out = {}
            for row in conn.execute(sql):
                out.setdefault(row[0], []).append(row[1:])
            return out
        return {
            "nodes": conn.execute("SELECT * FROM nodes ORDER BY rowid").fetchall(),
            "justifications": per_node(
                "SELECT node_id, type, antecedents_json, outlist_json, label, content_hash "
                "FROM justifications ORDER BY rowid"),
            "fts": sorted(conn.execute("SELECT id, text FROM nodes_fts").fetchall()),
            "fts_match": sorted(conn.execute(
                "SELECT id FROM nodes_fts WHERE nodes_fts MATCH 'edited OR premise'").fetchall()),
            "tags": sorted(conn.execute("SELECT node_id, tag FROM node_tags").fetchall()),
            "sources": per_node(
                "SELECT node_id, source_type, source_ref, source_url, source_hash, "
                "pinned_sha, pinned_lines, label, added_at FROM node_sources ORDER BY rowid"),
            "log": conn.execute(
                "SELECT timestamp, action, target, value FROM propagation_log ORDER BY rowid").fetchall(),
            "nogoods": sorted(conn.execute("SELECT * FROM nogoods").fetchall()),
            "repos": sorted(conn.execute("SELECT * FROM repos").fetchall()),
            "meta": sorted(conn.execute(
                "SELECT key, value FROM network_meta WHERE key != 'updated_at'").fetchall()),
        }
    finally:
        conn.close()


@pytest.fixture
def store_path(tmp_path):
    """A store with premises and derived nodes, tags in the metadata and
    written by add_tags, sources from the node and by add_source, a
    nogood, a repo and a propagation log."""
    path = str(tmp_path / "s.db")
    api.init_db(db_path=path)
    for i in range(12):
        api.add_node(f"p{i}", f"premise {i}", source=f"doc{i}.md", db_path=path)
    for i in range(12):
        sl = ",".join(f"p{k}" for k in sorted({i, (i * 5) % 12}))
        api.add_node(f"d{i}", f"derived {i}", sl=sl, db_path=path)
    api.add_node("e", "rests on derived", sl="d1,d2", unless="p11", db_path=path)
    api.add_tags("p1", ["alpha", "beta"], db_path=path)
    api.add_tags("d3", ["gamma"], db_path=path)
    api.add_source("p2", "other.md", label="second", db_path=path)
    api.add_source("p3", "doc3.md", label="same ref", db_path=path)
    api.add_nogood(["p4", "p5"], db_path=path)
    api.retract_node("p6", db_path=path)
    store = Storage(path)
    net = store.load()
    net.repos["r"] = "/tmp/r"
    net.nodes["d4"].metadata["tags"] = ["meta-tag"]
    net.nodes["d5"].metadata["access_tags"] = ["team"]
    store.save(net)
    store.close()
    return path


EDITS = {
    "retract": lambda net, rng: net.retract(rng.choice(sorted(n for n in net.nodes if n.startswith("p")))),
    "assert": lambda net, rng: net.assert_node(rng.choice(sorted(net.nodes))),
    "add_node": lambda net, rng: net.add_node(
        f"n{rng.randrange(10**9)}", "new node", [Justification("SL", [rng.choice(sorted(net.nodes))])],
        source="new.md", metadata={"tags": ["fresh"]}),
    "add_justification": lambda net, rng: net.add_justification(
        rng.choice(sorted(n for n in net.nodes if n.startswith("d"))),
        Justification("SL", [rng.choice(sorted(n for n in net.nodes if n.startswith("p")))])),
    "remove_justification": lambda net, rng: [
        net.remove_justification(n, 0) for n in sorted(net.nodes)
        if len(net.nodes[n].justifications) > 1][:1],
    "text": lambda net, rng: setattr(net.nodes[rng.choice(sorted(net.nodes))], "text", "edited text"),
    "source": lambda net, rng: setattr(net.nodes[rng.choice(sorted(net.nodes))], "source", "moved.md"),
    "metadata": lambda net, rng: net.nodes[rng.choice(sorted(net.nodes))].metadata.update(
        tags=["changed"], pinned_sha="abc"),
    "remove_node": lambda net, rng: (net.nodes.pop(rng.choice(sorted(n for n in net.nodes if n.startswith("d")))),
                                     net._rebuild_dependents()),
    "truncate_log": lambda net, rng: setattr(net, "log", net.log[-2:]),
    "nogood": lambda net, rng: net.add_nogood(sorted(rng.sample(sorted(net.nodes), 2))),
    "nothing": lambda net, rng: None,
}


def save_both(path, tmp_path, edit, seed):
    """Edit a loaded network, save it by its differences into path and
    whole into a copy; return both dumps and whether the differences
    were written."""
    rng = random.Random(seed)
    whole = str(tmp_path / f"whole-{edit}-{seed}.db")
    store = Storage(path)
    net = store.load()
    EDITS[edit](net, rng)
    shutil.copyfile(path, whole)
    used = []
    original = Storage._save_changes

    def spy(self, network, loaded):
        used.append(True)
        return original(self, network, loaded)
    try:
        Storage._save_changes = spy
        store.save(net)
    finally:
        Storage._save_changes = original
    store.close()
    other = Storage(whole)
    other.save(net)
    other.close()
    return dump(path), dump(whole), bool(used)


@pytest.mark.parametrize("edit", sorted(EDITS))
def test_differences_leave_the_rows_a_whole_rewrite_leaves(store_path, tmp_path, edit):
    for seed in range(3):
        mine, whole, used = save_both(store_path, tmp_path, edit, seed)
        assert used
        assert mine == whole, edit


def test_a_sequence_of_edits_leaves_the_rows_a_whole_rewrite_leaves(store_path, tmp_path):
    rng = random.Random(5)
    for step in range(40):
        edit = rng.choice(sorted(EDITS))
        mine, whole, used = save_both(store_path, tmp_path, edit, step)
        assert used and mine == whole, (step, edit)


def test_saving_one_retraction_writes_only_the_rows_it_changed(store_path):
    store = Storage(store_path)
    net = store.load()
    nodes = len(net.nodes)
    net.retract("p0")
    before = store.conn.total_changes
    store.save(net)
    written = store.conn.total_changes - before
    store.close()
    # p0 and what rests on it, the new log entries and the small tables;
    # a whole rewrite writes every row of every node again.
    assert written < nodes


def test_a_commit_by_another_connection_falls_back_to_the_whole_rewrite(store_path, tmp_path):
    store = Storage(store_path)
    net = store.load()
    net.retract("p0")
    api.add_tags("p7", ["late"], db_path=store_path)  # another connection commits
    used = []
    original = Storage._save_changes
    try:
        Storage._save_changes = lambda self, n, l: used.append(True) or original(self, n, l)
        store.save(net)
    finally:
        Storage._save_changes = original
    store.close()
    assert not used
    loaded = Storage(store_path).load()
    assert loaded.nodes["p0"].truth_value == "OUT"
    conn = sqlite3.connect(store_path)
    assert ("p7", "late") in conn.execute("SELECT node_id, tag FROM node_tags").fetchall()
    conn.close()


def test_api_round_trip_through_the_differences(store_path):
    """Retract and assert through the api, which loads and saves the store
    each time; what is loaded back is what was saved."""
    api.retract_node("p0", db_path=store_path)
    api.clear_network_cache(store_path)
    net = Storage(store_path).load()
    assert net.nodes["p0"].truth_value == "OUT"
    assert net.nodes["d0"].truth_value == "OUT"
    api.assert_node("p0", db_path=store_path)
    api.clear_network_cache(store_path)
    net = Storage(store_path).load()
    assert net.nodes["p0"].truth_value == "IN" and net.nodes["d0"].truth_value == "IN"


def test_a_store_without_the_search_index_is_indexed_whole(tmp_path):
    """Stores created before 2026-03-21 have no nodes_fts. After one write
    through the api every node is indexed and found, as a whole rewrite
    leaves it."""
    path = str(tmp_path / "old.db")
    api.init_db(db_path=path)
    for i in range(5):
        api.add_node(f"p{i}", f"premise about caching {i}", db_path=path)
    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE nodes_fts")
    conn.commit()
    conn.close()
    api.clear_network_cache(path)
    api.add_node("n", "a new note on caching", db_path=path)
    conn = sqlite3.connect(path)
    indexed = sorted(r[0] for r in conn.execute(
        "SELECT id FROM nodes_fts WHERE nodes_fts MATCH 'caching'"))
    conn.close()
    assert indexed == ["n", "p0", "p1", "p2", "p3", "p4"]


def test_an_index_out_of_step_with_the_nodes_is_written_whole(store_path, tmp_path):
    conn = sqlite3.connect(store_path)
    conn.execute("DELETE FROM nodes_fts WHERE id IN ('p1', 'd2')")
    conn.commit()
    conn.close()
    mine, whole, used = save_both(store_path, tmp_path, "retract", 0)
    assert mine == whole and not used


def test_a_commit_through_the_loading_connection_falls_back_to_the_whole_rewrite(store_path, tmp_path):
    """A commit through store.conn itself does not change PRAGMA
    data_version; the row it changed must not survive the save."""
    store = Storage(store_path)
    net = store.load()
    store.conn.execute("UPDATE nodes SET text = 'changed behind the network' WHERE id = 'p0'")
    store.conn.commit()
    net.retract("p1")
    whole = str(tmp_path / "whole.db")
    shutil.copyfile(store_path, whole)
    store.save(net)
    store.close()
    other = Storage(whole)
    other.save(net)
    other.close()
    assert dump(store_path) == dump(whole)
    assert Storage(store_path).load().nodes["p0"].text == "premise 0"


def test_an_id_removed_and_added_again_is_written_where_a_whole_rewrite_writes_it(store_path, tmp_path):
    """Removing a node and adding one with the same id moves it last in
    the network; the load order after the save is the network's, as a
    whole rewrite leaves it."""
    EDITS["readd"] = lambda net, rng: (net.nodes.pop("d3"), net._rebuild_dependents(),
                                       net.add_node("d3", "derived 3 again", [Justification("SL", ["p3"])]))
    try:
        mine, whole, _ = save_both(store_path, tmp_path, "readd", 0)
    finally:
        del EDITS["readd"]
    assert mine == whole
    assert [r[0] for r in mine["nodes"]][-1] == "d3"
