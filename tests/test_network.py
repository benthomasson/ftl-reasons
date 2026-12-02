"""Tests for the dependency network and propagation algorithm."""

import pytest

from reasons import Node, Justification, Nogood
from reasons.network import Network


class TestAddNode:
    """Adding nodes to the network."""

    def test_add_premise(self):
        net = Network()
        node = net.add_node("a", "Premise A")
        assert node.truth_value == "IN"
        assert node.justifications == []

    def test_add_derived_node(self):
        net = Network()
        net.add_node("a", "Premise A")
        node = net.add_node(
            "b", "Derived B",
            justifications=[Justification(type="SL", antecedents=["a"])],
        )
        assert node.truth_value == "IN"

    def test_add_derived_node_antecedent_out(self):
        net = Network()
        net.add_node("a", "Premise A")
        net.retract("a")
        node = net.add_node(
            "b", "Derived B",
            justifications=[Justification(type="SL", antecedents=["a"])],
        )
        assert node.truth_value == "OUT"

    def test_add_duplicate_raises(self):
        net = Network()
        net.add_node("a", "Premise A")
        with pytest.raises(ValueError, match="already exists"):
            net.add_node("a", "Duplicate")

    def test_dependents_registered(self):
        net = Network()
        net.add_node("a", "Premise A")
        net.add_node(
            "b", "Derived B",
            justifications=[Justification(type="SL", antecedents=["a"])],
        )
        assert "b" in net.nodes["a"].dependents


class TestRetraction:
    """Retraction cascades — Doyle's core mechanism."""

    def test_retract_premise(self):
        net = Network()
        net.add_node("a", "Premise A")
        changed = net.retract("a")
        assert net.nodes["a"].truth_value == "OUT"
        assert "a" in changed

    def test_retract_cascades_to_dependent(self):
        """A → B: retract A → B goes OUT."""
        net = Network()
        net.add_node("a", "Premise A")
        net.add_node(
            "b", "Derived B",
            justifications=[Justification(type="SL", antecedents=["a"])],
        )
        changed = net.retract("a")
        assert net.nodes["b"].truth_value == "OUT"
        assert "b" in changed

    def test_retract_cascades_through_chain(self):
        """A → B → C: retract A → both B and C go OUT."""
        net = Network()
        net.add_node("a", "Premise A")
        net.add_node(
            "b", "Derived B",
            justifications=[Justification(type="SL", antecedents=["a"])],
        )
        net.add_node(
            "c", "Derived C",
            justifications=[Justification(type="SL", antecedents=["b"])],
        )
        changed = net.retract("a")
        assert net.nodes["b"].truth_value == "OUT"
        assert net.nodes["c"].truth_value == "OUT"
        assert set(changed) == {"a", "b", "c"}

    def test_retract_already_out_is_noop(self):
        net = Network()
        net.add_node("a", "Premise A")
        net.retract("a")
        changed = net.retract("a")
        assert changed == []

    def test_retract_nonexistent_raises(self):
        net = Network()
        with pytest.raises(KeyError, match="not found"):
            net.retract("missing")

    def test_retract_does_not_cascade_with_alternate_justification(self):
        """B has two justifications: SL(A) and SL(C). Retracting A leaves B IN via C."""
        net = Network()
        net.add_node("a", "Premise A")
        net.add_node("c", "Premise C")
        net.add_node(
            "b", "Derived B",
            justifications=[
                Justification(type="SL", antecedents=["a"]),
                Justification(type="SL", antecedents=["c"]),
            ],
        )
        changed = net.retract("a")
        assert net.nodes["b"].truth_value == "IN"
        assert "b" not in changed


    def test_retract_already_out_pins_retracted(self):
        """Retracting an already-OUT node should still set _retracted.

        If B is OUT because its antecedent A is OUT, explicitly retracting B
        should pin it so it doesn't resurrect when A comes back.
        """
        net = Network()
        net.add_node("a", "Premise A")
        net.add_node(
            "b", "Derived B",
            justifications=[Justification(type="SL", antecedents=["a"])],
        )

        net.retract("a")
        assert net.nodes["b"].truth_value == "OUT"

        # B is already OUT — retract it explicitly to pin it
        result = net.retract("b")
        assert result == []  # no state change
        assert net.nodes["b"].metadata.get("_retracted") is True

        # Restore A — C would come back but B should stay pinned
        net.assert_node("a")
        assert net.nodes["a"].truth_value == "IN"
        assert net.nodes["b"].truth_value == "OUT", "pinned node resurrected"

        # recompute_all should also respect the pin
        net.recompute_all()
        assert net.nodes["b"].truth_value == "OUT", "recompute resurrected pinned node"


class TestRestoration:
    """Restoration — re-asserting a node restores dependents."""

    def test_assert_restores_dependent(self):
        """A → B: retract A → assert A → B is IN again."""
        net = Network()
        net.add_node("a", "Premise A")
        net.add_node(
            "b", "Derived B",
            justifications=[Justification(type="SL", antecedents=["a"])],
        )
        net.retract("a")
        assert net.nodes["b"].truth_value == "OUT"

        changed = net.assert_node("a")
        assert net.nodes["a"].truth_value == "IN"
        assert net.nodes["b"].truth_value == "IN"
        assert set(changed) == {"a", "b"}

    def test_assert_restores_chain(self):
        """A → B → C: retract A → assert A → all restored."""
        net = Network()
        net.add_node("a", "Premise A")
        net.add_node(
            "b", "Derived B",
            justifications=[Justification(type="SL", antecedents=["a"])],
        )
        net.add_node(
            "c", "Derived C",
            justifications=[Justification(type="SL", antecedents=["b"])],
        )
        net.retract("a")
        assert net.nodes["c"].truth_value == "OUT"

        changed = net.assert_node("a")
        assert net.nodes["b"].truth_value == "IN"
        assert net.nodes["c"].truth_value == "IN"

    def test_assert_already_in_is_noop(self):
        net = Network()
        net.add_node("a", "Premise A")
        changed = net.assert_node("a")
        assert changed == []

    def test_assert_nonexistent_raises(self):
        net = Network()
        with pytest.raises(KeyError, match="not found"):
            net.assert_node("missing")


class TestMultipleAntecedents:
    """Nodes depending on multiple antecedents (conjunction)."""

    def test_sl_requires_all_antecedents(self):
        """D depends on SL(A, B, C) — all must be IN."""
        net = Network()
        net.add_node("a", "Premise A")
        net.add_node("b", "Premise B")
        net.add_node("c", "Premise C")
        net.add_node(
            "d", "Derived D",
            justifications=[Justification(type="SL", antecedents=["a", "b", "c"])],
        )
        assert net.nodes["d"].truth_value == "IN"

        net.retract("b")
        assert net.nodes["d"].truth_value == "OUT"

        net.assert_node("b")
        assert net.nodes["d"].truth_value == "IN"


class TestNogood:
    """Contradiction detection and resolution."""

    def test_nogood_retracts_one(self):
        net = Network()
        net.add_node("a", "Premise A")
        net.add_node("d", "Premise D")
        changed = net.add_nogood(["a", "d"])
        # One of them should be OUT
        values = {net.nodes["a"].truth_value, net.nodes["d"].truth_value}
        assert "OUT" in values
        assert len(net.nogoods) == 1

    def test_nogood_recorded(self):
        net = Network()
        net.add_node("a", "Premise A")
        net.add_node("d", "Premise D")
        net.add_nogood(["a", "d"])
        assert net.nogoods[0].nodes == ["a", "d"]
        assert net.nogoods[0].id == "nogood-a-d"

    def test_nogood_inactive_when_one_already_out(self):
        net = Network()
        net.add_node("a", "Premise A")
        net.add_node("d", "Premise D")
        net.retract("d")
        changed = net.add_nogood(["a", "d"])
        assert changed == []  # no retraction needed
        assert net.nodes["a"].truth_value == "IN"

    def test_nogood_nonexistent_raises(self):
        net = Network()
        net.add_node("a", "Premise A")
        with pytest.raises(KeyError, match="not found"):
            net.add_nogood(["a", "missing"])


class TestExplain:
    """Explain traces — why is a node IN or OUT."""

    def test_explain_premise_in(self):
        net = Network()
        net.add_node("a", "Premise A")
        steps = net.explain("a")
        assert len(steps) == 1
        assert steps[0]["reason"] == "premise"
        assert steps[0]["truth_value"] == "IN"

    def test_explain_premise_retracted(self):
        net = Network()
        net.add_node("a", "Premise A")
        net.retract("a")
        steps = net.explain("a")
        assert steps[0]["reason"] == "retracted premise"

    def test_explain_derived_in(self):
        """B depends on A — explain B should trace back to A."""
        net = Network()
        net.add_node("a", "Premise A")
        net.add_node(
            "b", "Derived B",
            justifications=[Justification(type="SL", antecedents=["a"], label="A supports B")],
        )
        steps = net.explain("b")
        assert steps[0]["node"] == "b"
        assert steps[0]["truth_value"] == "IN"
        assert steps[0]["label"] == "A supports B"
        # Should include A in the trace
        assert any(s["node"] == "a" for s in steps)

    def test_explain_chain(self):
        """A → B → C: explain C traces through B to A."""
        net = Network()
        net.add_node("a", "Premise A")
        net.add_node(
            "b", "Derived B",
            justifications=[Justification(type="SL", antecedents=["a"])],
        )
        net.add_node(
            "c", "Derived C",
            justifications=[Justification(type="SL", antecedents=["b"])],
        )
        steps = net.explain("c")
        nodes_in_trace = [s["node"] for s in steps]
        assert "c" in nodes_in_trace
        assert "b" in nodes_in_trace
        assert "a" in nodes_in_trace

    def test_explain_derived_out(self):
        """B depends on A, A retracted — explain B shows failed antecedent."""
        net = Network()
        net.add_node("a", "Premise A")
        net.add_node(
            "b", "Derived B",
            justifications=[Justification(type="SL", antecedents=["a"])],
        )
        net.retract("a")
        steps = net.explain("b")
        assert steps[0]["truth_value"] == "OUT"
        assert "a" in steps[0]["failed_antecedents"]

    def test_explain_nonexistent_raises(self):
        net = Network()
        with pytest.raises(KeyError, match="not found"):
            net.explain("missing")


class TestBeliefSet:
    """get_belief_set returns all IN nodes."""

    def test_belief_set(self):
        net = Network()
        net.add_node("a", "Premise A")
        net.add_node("b", "Premise B")
        net.add_node(
            "c", "Derived C",
            justifications=[Justification(type="SL", antecedents=["a"])],
        )
        assert set(net.get_belief_set()) == {"a", "b", "c"}

        net.retract("a")
        assert set(net.get_belief_set()) == {"b"}


class TestLog:
    """Propagation audit trail."""

    def test_log_records_add(self):
        net = Network()
        net.add_node("a", "Premise A")
        assert any(e["action"] == "add" and e["target"] == "a" for e in net.log)

    def test_log_records_retract_and_propagate(self):
        net = Network()
        net.add_node("a", "Premise A")
        net.add_node(
            "b", "Derived B",
            justifications=[Justification(type="SL", antecedents=["a"])],
        )
        net.retract("a")
        actions = [(e["action"], e["target"]) for e in net.log]
        assert ("retract", "a") in actions
        assert ("propagate", "b") in actions


class TestDiamondDependency:
    """Diamond pattern: A → B, A → C, B+C → D."""

    def test_diamond_retract_and_restore(self):
        net = Network()
        net.add_node("a", "Premise A")
        net.add_node(
            "b", "Derived B",
            justifications=[Justification(type="SL", antecedents=["a"])],
        )
        net.add_node(
            "c", "Derived C",
            justifications=[Justification(type="SL", antecedents=["a"])],
        )
        net.add_node(
            "d", "Derived D",
            justifications=[Justification(type="SL", antecedents=["b", "c"])],
        )
        assert net.nodes["d"].truth_value == "IN"

        net.retract("a")
        assert net.nodes["b"].truth_value == "OUT"
        assert net.nodes["c"].truth_value == "OUT"
        assert net.nodes["d"].truth_value == "OUT"

        net.assert_node("a")
        assert net.nodes["b"].truth_value == "IN"
        assert net.nodes["c"].truth_value == "IN"
        assert net.nodes["d"].truth_value == "IN"

    def test_diamond_with_retracted_intermediate(self):
        """A → B, A → C, B+C → D. Retract B explicitly, then change A.

        B is retracted (sticky) so propagation skips it. D should stay OUT
        because B remains OUT. C should still respond to A's changes.
        """
        net = Network()
        net.add_node("a", "Premise A")
        net.add_node(
            "b", "Derived B",
            justifications=[Justification(type="SL", antecedents=["a"])],
        )
        net.add_node(
            "c", "Derived C",
            justifications=[Justification(type="SL", antecedents=["a"])],
        )
        net.add_node(
            "d", "Derived D",
            justifications=[Justification(type="SL", antecedents=["b", "c"])],
        )

        # Explicitly retract B — sticky
        net.retract("b")
        assert net.nodes["b"].truth_value == "OUT"
        assert net.nodes["d"].truth_value == "OUT"  # B is OUT → D invalid

        # Retract and restore A — C follows, B stays retracted, D stays OUT
        net.retract("a")
        assert net.nodes["c"].truth_value == "OUT"

        net.assert_node("a")
        assert net.nodes["c"].truth_value == "IN"
        assert net.nodes["b"].truth_value == "OUT", "retracted B should not resurrect"
        assert net.nodes["d"].truth_value == "OUT", "D needs B which is retracted"

        # recompute_all should not resurrect B either
        net.recompute_all()
        assert net.nodes["b"].truth_value == "OUT", "recompute resurrected retracted B"
        assert net.nodes["d"].truth_value == "OUT", "recompute resurrected D via B"

        # Explicitly asserting B clears _retracted — D should come back
        net.assert_node("b")
        assert net.nodes["b"].truth_value == "IN"
        assert net.nodes["d"].truth_value == "IN"


class TestDanglingDependents:
    """Propagation handles dangling dependent references gracefully."""

    def test_propagate_skips_dangling_dependent(self):
        net = Network()
        net.add_node("a", "premise A")
        net.nodes["a"].dependents.add("nonexistent")
        net.retract("a")  # triggers _propagate — should not crash

    def test_propagate_logs_dangling_warning(self):
        net = Network()
        net.add_node("a", "premise A")
        net.nodes["a"].dependents.add("ghost")
        net.retract("a")
        warnings = [e for e in net.log if e["action"] == "warn"]
        assert len(warnings) == 1
        assert warnings[0]["target"] == "ghost"
        assert "dangling" in warnings[0]["value"]


class TestPropagationReachesAFixedPoint:
    """A node is evaluated again whenever something it rests on changes,
    also later in the same propagation."""

    def test_node_reevaluated_after_a_longer_path_changes(self):
        """p, q premises; b: p; a: b; x: (a) or (q unless p). Retract p,
        then assert p: x is first reached from p directly (OUT, since p is
        IN and a not yet), and must come back IN once a is restored."""
        net = Network()
        net.add_node("p", "P")
        net.add_node("q", "Q")
        net.add_node("b", "B", justifications=[Justification(type="SL", antecedents=["p"])])
        net.add_node("a", "A", justifications=[Justification(type="SL", antecedents=["b"])])
        net.add_node("x", "X", justifications=[
            Justification(type="SL", antecedents=["a"]),
            Justification(type="SL", antecedents=["q"], outlist=["p"]),
        ])
        net.retract("p")
        assert net.nodes["x"].truth_value == "IN"  # by (q unless p)
        changed = net.assert_node("p")
        assert net.nodes["a"].truth_value == "IN"
        assert net.nodes["x"].truth_value == "IN"
        assert "x" not in changed  # IN before and after the pass

    def test_cycle_of_antecedents_settles(self):
        """A cycle through antecedents only (n4 -> n6 -> n7 -> n4) entered
        from several sides at once: propagation that lets a node change in
        both directions in one pass can circulate a stale IN around such a
        cycle; the pass must end at values the definition agrees with."""
        net = Network()
        sl = lambda ants, outs=(): Justification(type="SL", antecedents=list(ants), outlist=list(outs))
        net.add_node("n0", "t")
        net.add_node("n1", "t", justifications=[sl(["n0"])])
        net.add_node("n2", "t")
        net.add_node("n3", "t")
        net.retract("n3")
        net.add_node("n4", "t", justifications=[sl(["n2"], ["n1", "n0"])])
        net.retract("n0")
        net.add_node("n6", "t", justifications=[sl(["n2", "n1", "n3"]), sl(["n4"])])
        net.add_node("n7", "t", justifications=[sl(["n6", "n2", "n1"]), sl(["n3", "n6", "n0"])])
        net.add_node("n8", "t")
        net.add_justification("n4", sl(["n8", "n2", "n7"]))
        net.assert_node("n0")
        for nid, node in net.nodes.items():
            if node.justifications and not node.metadata.get("_retracted"):
                assert node.truth_value == net._compute_truth(node), nid
        assert not [e for e in net.log if e["action"] == "warn"]

    def test_cycle_through_an_outlist_stops_with_a_warning(self):
        """a: (p unless b); b: (a). No value of a satisfies the definition;
        propagation stops after a bounded number of rounds and logs it."""
        net = Network()
        net.add_node("p", "P")
        net.add_node("a", "A", justifications=[Justification(type="SL", antecedents=["p"])])
        net.add_node("b", "B", justifications=[Justification(type="SL", antecedents=["a"])])
        net.add_justification("a", Justification(type="SL", antecedents=["p"], outlist=["b"]))
        net.remove_justification("a", 0)
        warnings = [e for e in net.log if e["action"] == "warn"]
        assert warnings and "do not settle" in warnings[-1]["value"]


class TestRetractedNodeUnderJustificationEdits:
    """A retracted node is OUT until a new reason or an assert ends the
    retraction; editing its justifications never leaves it IN and marked."""

    def test_added_justification_ends_the_retraction(self):
        """d: p. Retract d, add the justification (p) to d, retract p: d
        must follow p (it stayed IN while still marked retracted)."""
        net = Network()
        net.add_node("p", "P")
        net.add_node("d", "D", justifications=[Justification(type="SL", antecedents=["p"])])
        net.retract("d")
        result = net.add_justification("d", Justification(type="SL", antecedents=["p"]))
        assert result["new_truth_value"] == "IN"
        assert "_retracted" not in net.nodes["d"].metadata
        net.retract("p")
        assert net.nodes["d"].truth_value == "OUT"
        net.assert_node("p")
        assert net.nodes["d"].truth_value == "IN"

    def test_removed_justification_keeps_the_retraction(self):
        """d: (p) or (q). Retract d, remove one justification: d stays
        retracted and OUT, and assert brings it back by the other."""
        net = Network()
        net.add_node("p", "P")
        net.add_node("q", "Q")
        net.add_node("d", "D", justifications=[
            Justification(type="SL", antecedents=["p"]),
            Justification(type="SL", antecedents=["q"]),
        ])
        net.retract("d")
        result = net.remove_justification("d", 0)
        assert result["new_truth_value"] == "OUT"
        assert net.nodes["d"].truth_value == "OUT"
        assert net.nodes["d"].metadata.get("_retracted") is True
        net.assert_node("d")
        assert net.nodes["d"].truth_value == "IN"

    def test_supersede_keeps_a_retracted_premise_out(self):
        """A retracted premise superseded by a node that is OUT stays OUT."""
        net = Network()
        net.add_node("old", "Old")
        net.add_node("new", "New")
        net.retract("new")
        net.retract("old")
        net.supersede("old", "new")
        assert net.nodes["old"].truth_value == "OUT"

    def test_propagate_turns_a_retracted_node_out(self):
        """A node stored IN with the retraction mark (left by the defect
        above in older databases) is OUT after recompute_all."""
        net = Network()
        net.add_node("p", "P")
        net.add_node("d", "D", justifications=[Justification(type="SL", antecedents=["p"])])
        net.nodes["d"].metadata["_retracted"] = True
        assert "d" in net.recompute_all()
        assert net.nodes["d"].truth_value == "OUT"

    def test_retracted_node_has_no_stale_supporting_index(self):
        """d: (p) or (q), supported by its newest valid justification
        (index 1). Retract d, remove justification 0: the supporting index
        must not point past the one justification left, or hashing a node
        that rests on d fails."""
        net = Network()
        net.add_node("p", "P")
        net.add_node("q", "Q")
        net.add_node("d", "D", justifications=[
            Justification(type="SL", antecedents=["p"]),
            Justification(type="SL", antecedents=["q"]),
        ])
        net.retract("d")
        net.remove_justification("d", 0)
        assert net.nodes["d"].supporting_justification is None
        net.add_node("e", "E", justifications=[Justification(type="SL", antecedents=["d"])])
        assert net.nodes["e"].truth_value == "OUT"


class TestAssertDerivedNode:
    """assert ends a retraction; a derived node then follows its
    justifications instead of being forced IN."""

    def test_assert_derived_node_with_failing_justification_stays_out(self):
        """d: p. Retract p, assert d: d stays OUT (it was IN until the next
        propagate), and comes IN when p does."""
        net = Network()
        net.add_node("p", "P")
        net.add_node("d", "D", justifications=[Justification(type="SL", antecedents=["p"])])
        net.retract("p")
        assert net.assert_node("d") == []
        assert net.nodes["d"].truth_value == "OUT"
        assert net.recompute_all() == []
        net.assert_node("p")
        assert net.nodes["d"].truth_value == "IN"

    def test_assert_retracted_derived_node_clears_the_retraction(self):
        """d: p. Retract p and d, assert d: d is no longer retracted but
        stays OUT; asserting p brings it IN."""
        net = Network()
        net.add_node("p", "P")
        net.add_node("d", "D", justifications=[Justification(type="SL", antecedents=["p"])])
        net.retract("p")
        net.retract("d")
        net.assert_node("d")
        assert "_retracted" not in net.nodes["d"].metadata
        assert net.nodes["d"].retracted_at == ""
        assert net.nodes["d"].truth_value == "OUT"
        net.assert_node("p")
        assert net.nodes["d"].truth_value == "IN"


class TestOwnOutlist:
    """A node in the outlist of its own justification is refused; a longer
    cycle through an outlist is reported."""

    def test_add_node_refuses_its_own_outlist(self):
        net = Network()
        net.add_node("p", "P")
        with pytest.raises(ValueError, match="own justification"):
            net.add_node("a", "A", justifications=[
                Justification(type="SL", antecedents=["p"], outlist=["a"]),
            ])
        assert "a" not in net.nodes
        assert net.nodes["p"].dependents == set()

    def test_add_justification_refuses_its_own_outlist(self):
        net = Network()
        net.add_node("p", "P")
        net.add_node("a", "A", justifications=[Justification(type="SL", antecedents=["p"])])
        with pytest.raises(ValueError, match="own justification"):
            net.add_justification("a", Justification(type="SL", antecedents=["p"], outlist=["a"]))
        assert len(net.nodes["a"].justifications) == 1
        assert "a" not in net.nodes["a"].dependents

    def test_cycle_through_an_outlist_is_reported(self):
        """b: a; adding (p unless b) to a closes a -> b -> a through b's
        place in a's outlist."""
        net = Network()
        net.add_node("p", "P")
        net.add_node("a", "A", justifications=[Justification(type="SL", antecedents=["p"])])
        net.add_node("b", "B", justifications=[Justification(type="SL", antecedents=["a"])])
        result = net.add_justification(
            "a", Justification(type="SL", antecedents=["p"], outlist=["b"]))
        assert "a -> b -> a" in result["warning"]
        assert any(e["action"] == "warn" and "cycle" in e["value"] for e in net.log)

    def test_cycle_closed_by_an_antecedent_is_reported(self):
        """c: (p unless b); adding (c) to b closes b -> c -> b, where the
        outlist reference is the old one."""
        net = Network()
        net.add_node("p", "P")
        net.add_node("b", "B", justifications=[Justification(type="SL", antecedents=["p"])])
        net.add_node("c", "C", justifications=[
            Justification(type="SL", antecedents=["p"], outlist=["b"]),
        ])
        result = net.add_justification("b", Justification(type="SL", antecedents=["c"]))
        assert "b -> c -> b" in result["warning"]

    def test_cycle_of_antecedents_only_is_not_reported(self):
        net = Network()
        net.add_node("p", "P")
        net.add_node("a", "A", justifications=[Justification(type="SL", antecedents=["p"])])
        net.add_node("b", "B", justifications=[Justification(type="SL", antecedents=["a"])])
        result = net.add_justification("a", Justification(type="SL", antecedents=["b"]))
        assert "warning" not in result
