"""record_hash must be stable and NULL-safe (data_dictionary.md §0)."""

from examiner.ingest.hashing import NULL_TOKEN, record_hash_py


def test_hash_is_sha256_hex():
    h = record_hash_py(["TXN-50012", "25000.00"])
    assert len(h) == 64 and all(c in "0123456789abcdef" for c in h)


def test_hash_is_deterministic():
    assert record_hash_py(["a", "b", None]) == record_hash_py(["a", "b", None])


def test_null_and_empty_string_differ():
    assert record_hash_py(["a", None]) != record_hash_py(["a", ""])


def test_null_position_matters():
    # concat_ws alone would drop NULLs and make these two equal.
    assert record_hash_py(["a", None, "b"]) != record_hash_py(["a", "b", None])


def test_all_null_row_has_a_hash():
    assert record_hash_py([None, None]) == record_hash_py([NULL_TOKEN, NULL_TOKEN])


def test_value_change_changes_hash():
    # TXN-50090 PENDING (drop 1) and COMPLETED (drop 2) must be two different Bronze rows.
    assert record_hash_py(["TXN-50090", "PENDING"]) != record_hash_py(["TXN-50090", "COMPLETED"])
