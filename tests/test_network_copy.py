"""Network.copy, the copy the what-if commands work on, is what
copy.deepcopy gives.

On random networks, after every step of a random sequence of operations:
the pickle of the copy equals that of copy.deepcopy (a pickle keeps every
value and any object reached twice), a retraction on each gives the same
changed list and the same pickle, and the network copied is unchanged.
"""

import copy
import datetime
import pickle
import random
from unittest.mock import patch

from reasons import Justification, api, network
from reasons.network import Network

POOL = [f"n{i}" for i in range(9)]


def step(rng, net):
    """One random operation; those the network refuses are skipped."""
    ids = sorted(net.nodes)
    kind = rng.choice(["premise", "derived", "justify", "retract", "assert",
                       "supersede", "nogood", "unjustify"] if ids else ["premise"])
    try:
        if kind == "premise":
            nid = rng.choice(POOL)
            if nid not in net.nodes:
                net.add_node(nid, f"text of {nid}", metadata={"tags": [nid], "n": {"k": [1]}})
        elif kind == "derived":
            nid = rng.choice(POOL)
            if nid not in net.nodes:
                ants = rng.sample(POOL, rng.randint(1, 2))
                outs = [o for o in rng.sample(POOL, rng.randint(0, 1)) if o != nid]
                net.add_node(nid, f"text of {nid}",
                             justifications=[Justification("SL", ants, outs)])
        elif kind == "justify":
            nid = rng.choice(ids)
            outs = [o for o in rng.sample(POOL, rng.randint(0, 1)) if o != nid]
            net.add_justification(nid, Justification("SL", rng.sample(POOL, 1), outs))
        elif kind == "retract":
            net.retract(rng.choice(ids))
        elif kind == "assert":
            net.assert_node(rng.choice(ids))
        elif kind == "supersede":
            old, new = rng.sample(POOL, 2)
            if old in net.nodes and new not in net.nodes:
                net.add_node(new, f"replaces {old}")
                net.supersede(old, new)
        elif kind == "nogood":
            net.add_nogood(rng.sample(ids, min(2, len(ids))))
        elif kind == "unjustify":
            nid = rng.choice(ids)
            if len(net.nodes[nid].justifications) > 1:
                net.remove_justification(nid, 0)
    except (ValueError, KeyError, IndexError):
        pass


class FixedClock(datetime.datetime):
    """A datetime whose now() is always one instant."""

    @classmethod
    def now(cls, tz=None):
        instant = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)
        return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)


def copy_problem(net, nid):
    held = pickle.dumps(net)
    trial, deep = net.copy(), copy.deepcopy(net)
    if pickle.dumps(trial) != pickle.dumps(deep):
        return "the copy differs from copy.deepcopy"
    with patch.object(network, "datetime", FixedClock):  # both write one time
        changed = trial.retract(nid)
        if changed != deep.retract(nid) or pickle.dumps(trial) != pickle.dumps(deep):
            return "a retraction on the copy differs from one on copy.deepcopy"
    if pickle.dumps(net) != held:
        return "retracting on the copy changed the network"
    return None


def test_the_copy_is_what_deepcopy_gives_after_every_step():
    for seed in range(300):
        rng = random.Random(seed)
        net = Network()
        for k in range(40):
            step(rng, net)
            if net.nodes:
                problem = copy_problem(net, rng.choice(sorted(net.nodes)))
                assert problem is None, f"seed {seed}, step {k}: {problem}"


def test_what_if_answers_as_on_a_deep_copy_and_leaves_the_store(tmp_path, monkeypatch):
    """The what-if commands give what they gave on copy.deepcopy, and the
    network they were asked about, cached between calls, is unchanged."""
    db = str(tmp_path / "s.db")
    api.init_db(db_path=db)
    for i in range(6):
        api.add_node(f"p{i}", f"premise {i}", db_path=db)
    for i in range(8):
        api.add_node(f"d{i}", f"derived {i}", sl=f"p{i % 6},p{(i * 5) % 6}",
                     unless=f"p{(i + 1) % 6}" if i % 3 == 0 else "", db_path=db)
    api.retract_node("p2", db_path=db)
    ids = [f"p{i}" for i in range(6)] + [f"d{i}" for i in range(8)]

    def answers():
        return [(api.what_if_retract(n, db_path=db), api.what_if_assert(n, db_path=db),
                 api.what_if_supersede(n, "a replacing text", db_path=db)) for n in ids]

    with api._with_network(db) as net:
        held = pickle.dumps(net)
    mine = answers()
    with api._with_network(db) as net:
        assert pickle.dumps(net) == held
    monkeypatch.setattr(Network, "copy", lambda self: copy.deepcopy(self))
    assert answers() == mine


def test_a_superseded_nodes_access_tags_are_not_shared_with_its_successor(tmp_path):
    """supersede with a text gives the new node the old one's access tags;
    a list shared by both would be split by Network.copy, which
    copy_problem reports."""
    db = str(tmp_path / "s.db")
    api.init_db(db_path=db)
    api.add_node("old", "old text", access_tags=["team"], db_path=db)
    api.add_node("uses", "rests on old", sl="old", db_path=db)
    api.supersede_with_text("old", "new text", new_id="new", db_path=db)
    _, net = api._network_cache[db]
    assert net.nodes["new"].metadata["access_tags"] == ["team"]
    assert copy_problem(net, "uses") is None
