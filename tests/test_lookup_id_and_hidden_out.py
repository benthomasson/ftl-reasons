"""lookup ranks nodes whose id the query names first."""

import pytest

from reasons import api


@pytest.fixture
def db(tmp_path):
    db = str(tmp_path / "test.db")
    api.init_db(db_path=db)
    # Twenty-five nodes whose text mentions the code, sorted before the target.
    for i in range(25):
        api.add_node(f"aaa-note-{i:02d}", f"Note {i} refers to d4 in passing", db_path=db)
    api.add_node("reg-d4", "The fourth register entry", db_path=db)
    api.add_node("reg-d40", "The fortieth register entry", db_path=db)
    api.add_node("Reg-D4-Detail", "Detail of the fourth entry", db_path=db)
    return db


class TestLookupIdFirst:

    def test_part_of_id_comes_first(self, db):
        out = api.lookup("D4", db_path=db, format="names-only")
        ids = out.splitlines()
        assert ids[:2] == ["Reg-D4-Detail", "reg-d4"]
        assert "reg-d40" not in ids[:2]

    def test_exact_id_comes_before_part_matches(self, db):
        out = api.lookup("reg-d4", db_path=db, format="names-only")
        ids = out.splitlines()
        assert ids[0] == "reg-d4"
        assert ids[1] == "Reg-D4-Detail"

    def test_case_insensitive_id(self, db):
        out = api.lookup("REG-D4", db_path=db)
        assert out.splitlines()[2] == "### reg-d4 [IN]"

    def test_exact_case_wins_over_case_insensitive(self, tmp_path):
        db = str(tmp_path / "t.db")
        api.init_db(db_path=db)
        api.add_node("Alpha", "first", db_path=db)
        api.add_node("alpha", "second", db_path=db)
        out = api.lookup("alpha", db_path=db, format="names-only")
        assert out.splitlines() == ["alpha", "Alpha"]

    def test_text_matches_follow_in_their_old_order(self, db):
        out = api.lookup("D4", db_path=db, format="names-only")
        ids = out.splitlines()
        rest = ids[2:]
        assert rest == sorted(rest)
        assert len(ids) == 20

    def test_out_id_match_stays_hidden(self, db):
        api.retract_node("reg-d4", db_path=db)
        out = api.lookup("reg-d4", db_path=db, format="names-only")
        assert "reg-d4" not in out.splitlines()
