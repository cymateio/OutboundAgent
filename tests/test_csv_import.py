from pathlib import Path

import pytest

from outbound.data.csv_source import import_csv
from outbound.db import connect
from outbound.icp.from_brief import seed_icps_from_brief


@pytest.fixture
def seeded_icp() -> int:
    seed_icps_from_brief()
    with connect() as conn:
        row = conn.execute("SELECT id FROM icps ORDER BY id LIMIT 1").fetchone()
    return int(row["id"])


def test_import_csv_inserts_unique(tmp_path: Path, seeded_icp: int) -> None:
    csv_path = tmp_path / "leads.csv"
    csv_path.write_text(
        "email,first_name,last_name,company,title\n"
        "alice@example.com,Alice,Anderson,Acme,Founder\n"
        "bob@example.com,Bob,Brown,Beta,CEO\n"
        "alice@example.com,Alice,Anderson,Acme,Founder\n"  # duplicate
    )
    res = import_csv(csv_path, seeded_icp)
    assert res["count_total"] == 3
    assert res["count_inserted"] == 2
    assert res["count_deduped"] == 1


def test_import_csv_skips_invalid_emails(tmp_path: Path, seeded_icp: int) -> None:
    csv_path = tmp_path / "leads.csv"
    csv_path.write_text(
        "email,first_name\n"
        "not-an-email,Bad\n"
        "valid@example.com,Good\n"
        ",NoEmail\n"
    )
    res = import_csv(csv_path, seeded_icp)
    assert res["count_inserted"] == 1


def test_import_csv_dedupes_across_imports(tmp_path: Path, seeded_icp: int) -> None:
    csv_a = tmp_path / "a.csv"
    csv_a.write_text("email,first_name\nshared@example.com,A\n")
    csv_b = tmp_path / "b.csv"
    csv_b.write_text("email,first_name\nshared@example.com,B\nnew@example.com,C\n")

    r1 = import_csv(csv_a, seeded_icp)
    r2 = import_csv(csv_b, seeded_icp)
    assert r1["count_inserted"] == 1
    assert r2["count_inserted"] == 1  # only "new@example.com"
    assert r2["count_deduped"] == 1


def test_missing_email_column_raises(tmp_path: Path, seeded_icp: int) -> None:
    csv_path = tmp_path / "no_email.csv"
    csv_path.write_text("first_name,company\nAlice,Acme\n")
    with pytest.raises(ValueError, match="email column"):
        import_csv(csv_path, seeded_icp)


def test_alternate_column_names(tmp_path: Path, seeded_icp: int) -> None:
    csv_path = tmp_path / "alt.csv"
    csv_path.write_text("Email,First Name,Last Name,Company\nx@y.com,Xena,Yates,YCo\n")
    res = import_csv(csv_path, seeded_icp)
    assert res["count_inserted"] == 1
