"""ETL REES46 : nettoyage, rejets et mapping déterministes (aucune donnée réelle versionnée)."""

from datetime import datetime, timezone

import pytest

from data import import_rees46 as etl

GOOD = ["2020-04-24 11:50:39 UTC", "2294359932054536986", "1515966223509089906", "2268105426648170900",
        "electronics.audio.headphone", " Samsung ", "162.019", "1515915625441993984"]


def row(**over):
    names = ["event_time", "order_id", "product_id", "category_id", "category_code", "brand", "price", "user_id"]
    fields = list(GOOD)
    for k, v in over.items():
        fields[names.index(k)] = v
    return fields


def test_valid_row_is_mapped_deterministically_and_drops_the_user():
    r = etl.classify_row(row())
    assert r == etl.PurchaseRow(order_id=2294359932054536986, product_id=1515966223509089906,
                                event_time=datetime(2020, 4, 24, 11, 50, 39, tzinfo=timezone.utc),
                                price="162.02", category_id=2268105426648170900,
                                category_code="electronics.audio.headphone", category_l1="electronics",
                                category_l2="audio", category_l3="headphone", brand="Samsung")
    assert not hasattr(r, "user_id") and "1515915625441993984" not in repr(r)


@pytest.mark.parametrize("fields, reason", [
    (row()[:6], "wrong_field_count"),
    (row(order_id=""), "missing_order_or_product"),
    (row(product_id=""), "missing_order_or_product"),
    (row(order_id="abc"), "unparseable_value"),
    (row(event_time="1970-01-01 00:33:40 UTC"), "invalid_event_time"),
    (row(event_time="2021-01-01 00:00:00 UTC"), "invalid_event_time"),
    (row(event_time="n'importe quoi"), "invalid_event_time"),
    (row(price=""), "missing_price"),
    (row(price="0"), "non_positive_price"),
    (row(price="-3.5"), "non_positive_price"),
    (row(price="12,5"), "unparseable_value"),
    (row(price="0.004"), "non_positive_price"),          # arrondi à 0.00
    (row(price="1e30"), "unparseable_value"),
    (row(price="1_0"), "unparseable_value"),
    (row(price="+5"), "unparseable_value"),
    (row(order_id="1_000"), "unparseable_value"),
    (row(price="99999999999999"), "out_of_range"),        # déborde numeric(12,2)
    (row(product_id="9" * 20), "out_of_range"),           # déborde bigint
    (row() + ["extra"], "wrong_field_count"),
])
def test_each_rejection_reason(fields, reason):
    assert etl.classify_row(fields) == etl.Rejected(reason)


def test_missing_optional_fields_become_null_and_levels_are_split():
    r = etl.classify_row(row(category_code="", brand="  ", category_id=""))
    assert (r.category_id, r.category_code, r.category_l1, r.category_l2, r.brand) == (None, None, None, None, None)
    r = etl.classify_row(row(category_code="computers.peripherals.mouse"))
    assert (r.category_l1, r.category_l2, r.category_l3) == ("computers", "peripherals", "mouse")
    assert etl.classify_row(row(category_code="appliances")).category_l2 is None


# --- intégrité de la source et garde de base -------------------------------------------------------------

import gzip
import hashlib


def make_source(tmp_path, lines, header=",".join(etl.HEADER)):
    path = tmp_path / "purchases.csv.gz"
    path.write_bytes(gzip.compress(("\n".join([header, *lines]) + "\n").encode()))
    data = path.read_bytes()
    return path, etl.Source(url="https://example.test/p.csv.gz", size=len(data),
                            sha256=hashlib.sha256(data).hexdigest())


def test_source_with_matching_size_and_hash_is_accepted(tmp_path):
    path, expected = make_source(tmp_path, [",".join(GOOD)])
    assert etl.check_source(path, expected) == (expected.size, expected.sha256)


def test_source_with_wrong_hash_or_size_is_refused(tmp_path):
    path, expected = make_source(tmp_path, [",".join(GOOD)])
    with pytest.raises(etl.EtlError, match="SHA-256"):
        etl.check_source(path, etl.Source(expected.url, expected.size, "0" * 64))
    with pytest.raises(etl.EtlError, match="taille"):
        etl.check_source(path, etl.Source(expected.url, expected.size + 1, expected.sha256))


def test_unexpected_header_is_refused(tmp_path):
    path, _ = make_source(tmp_path, [",".join(GOOD)], header="a,b,c")
    with pytest.raises(etl.EtlError, match="en-tête"):
        list(etl.read_rows(path))


def test_read_rows_yields_line_numbers_and_split_fields(tmp_path):
    path, _ = make_source(tmp_path, [",".join(GOOD), "2020-05-02 11:12:20 UTC,1,2,,0.02,3"])
    rows = list(etl.read_rows(path))
    assert [n for n, _ in rows] == [2, 3] and len(rows[0][1]) == 8 and len(rows[1][1]) == 6


@pytest.mark.parametrize("url", ["postgresql://lso:lso@localhost:5433/lso",
                                 "postgresql://lso:lso@localhost:5433/lso_dev"])
def test_non_test_database_is_refused(url):
    with pytest.raises(etl.EtlError, match="test"):
        etl.assert_test_database(url)


def test_test_database_is_accepted():
    etl.assert_test_database("postgresql://lso:lso@localhost:5433/lso_rees46_test")


# --- chargement transactionnel (base de test PostgreSQL) -------------------------------------------------

from decimal import Decimal

import psycopg

HDR = ",".join(etl.HEADER)
# Jeu minimal, calculable à la main : 12 lignes lues, 8 retenues (7 groupes distincts), 4 rejetées.
LINES = [
    "2020-01-10 10:00:00 UTC,1,100,500,electronics.audio.headphone,sony,50.00,9001",
    "2020-01-10 10:00:00 UTC,1,100,500,electronics.audio.headphone,sony,50.00,9001",   # doublon ⇒ quantité 2
    "2020-01-20 12:00:00 UTC,2,100,500,electronics.audio.headphone,sony,50.00,",
    "2020-02-05 08:00:00 UTC,3,200,600,computers.peripherals.mouse,,20.50,9002",
    "2020-02-06 08:00:00 UTC,4,200,600,computers.peripherals.mouse,logitech,20.50,",
    "2020-02-07 08:00:00 UTC,5,300,,appliances.kitchen.fridge,bosch,400.00,9003",
    "2020-02-08 08:00:00 UTC,6,300,,,bosch,410.00,9003",
    "2020-05-02 11:12:20 UTC,7,400,,0.02,9004",                                         # 6 champs
    "1970-01-01 00:33:40 UTC,8,100,500,electronics.audio.headphone,sony,50.00,",        # 1970
    "2020-03-01 08:00:00 UTC,9,100,500,electronics.audio.headphone,sony,,",             # sans prix
    "2020-03-02 08:00:00 UTC,10,100,500,electronics.audio.headphone,sony,0,",           # prix nul
    "2020-03-03 08:00:00 UTC,11,100,500,electronics.audio.headphone,sony,12.345,9005",  # arrondi ⇒ 12.35
]


@pytest.fixture
def clean_rees46(db_url):
    def drop():
        with psycopg.connect(db_url, autocommit=True) as c:
            c.execute("DROP SCHEMA IF EXISTS rees46 CASCADE")
    drop()
    yield db_url
    drop()


@pytest.fixture
def sample(tmp_path, clean_rees46):
    path, expected = make_source(tmp_path, LINES)
    return clean_rees46, path, expected


def q(url, sql_text):
    with psycopg.connect(url) as c:
        return c.execute(sql_text).fetchall()


@pytest.mark.db
def test_import_loads_counts_and_rejections_computed_by_hand(sample):
    url, path, expected = sample
    summary = etl.import_file(url, path, expected=expected)
    assert (summary.rows_read, summary.rows_loaded) == (12, 8)
    assert summary.rejections == {"wrong_field_count": 1, "invalid_event_time": 1, "missing_price": 1,
                                  "non_positive_price": 1}
    assert q(url, "SELECT count(*), sum(quantity) FROM rees46.purchase_lines") == [(7, 8)]
    assert q(url, "SELECT count(*) FROM rees46.products") == [(3,)]
    assert q(url, "SELECT reason, row_count, sample_line_numbers FROM rees46.rejections ORDER BY reason") == [
        ("invalid_event_time", 1, [10]), ("missing_price", 1, [11]), ("non_positive_price", 1, [12]),
        ("wrong_field_count", 1, [9])]
    assert q(url, "SELECT rows_read, rows_loaded, sha256, size_bytes FROM rees46.import_runs") == [
        (12, 8, expected.sha256, expected.size)]


@pytest.mark.db
def test_products_use_most_frequent_brand_then_alphabetical(sample):
    url, path, expected = sample
    etl.import_file(url, path, expected=expected)
    assert q(url, "SELECT product_id, brand, category_l1, category_l3 FROM rees46.products ORDER BY 1") == [
        (100, "sony", "electronics", "headphone"), (200, "logitech", "computers", "mouse"),
        (300, "bosch", "appliances", "fridge")]


@pytest.mark.db
def test_views_give_revenue_orders_and_monthly_trend(sample):
    url, path, expected = sample
    etl.import_file(url, path, expected=expected)
    # produit 100 : 50×2 (commande 1) + 50 (commande 2) + 12.35 (commande 11) = 162.35
    assert q(url, "SELECT revenue, units, orders FROM rees46.v_product_sales WHERE product_id = 100") == [
        (Decimal("162.35"), 4, 3)]
    assert q(url, "SELECT month::text, category_l1, revenue FROM rees46.v_monthly_sales "
                  "ORDER BY 1, 2") == [("2020-01-01", "electronics", Decimal("150.00")),
                                       ("2020-02-01", "appliances", Decimal("810.00")),
                                       ("2020-02-01", "computers", Decimal("41.00")),
                                       ("2020-03-01", "electronics", Decimal("12.35"))]


@pytest.mark.db
def test_no_user_or_cost_column_exists_and_user_ids_are_nowhere(sample):
    url, path, expected = sample
    etl.import_file(url, path, expected=expected)
    cols = {c for (c,) in q(url, "SELECT column_name FROM information_schema.columns WHERE table_schema='rees46'")}
    assert not {c for c in cols if "user" in c or "cost" in c or "stock" in c or "supplier" in c or "currency" in c}
    dump = repr(q(url, "SELECT * FROM rees46.purchase_lines")) + repr(q(url, "SELECT * FROM rees46.products"))
    assert not any(uid in dump for uid in ("9001", "9002", "9003", "9004", "9005"))


@pytest.mark.db
def test_reimport_is_refused_without_replace_and_replace_gives_same_fingerprint(sample):
    url, path, expected = sample
    etl.import_file(url, path, expected=expected)
    first = etl.fingerprint(url)
    with pytest.raises(etl.EtlError, match="--replace"):
        etl.import_file(url, path, expected=expected)
    assert etl.fingerprint(url) == first
    etl.import_file(url, path, expected=expected, replace=True)
    assert etl.fingerprint(url) == first
    assert q(url, "SELECT count(*) FROM rees46.import_runs") == [(1,)]


@pytest.mark.db
def test_failure_after_partial_load_rolls_everything_back(tmp_path, clean_rees46, monkeypatch):
    path, expected = make_source(tmp_path, LINES)
    monkeypatch.setattr(etl, "LOAD_LINES", "SELECT 1/0")  # panne après le COPY et le chargement des produits
    with pytest.raises(psycopg.Error):
        etl.import_file(clean_rees46, path, expected=expected)
    assert q(clean_rees46, "SELECT to_regclass('rees46.purchase_lines')") == [(None,)]  # DDL annulée aussi


@pytest.mark.db
def test_wrong_source_is_refused_before_any_write(tmp_path, clean_rees46):
    path, expected = make_source(tmp_path, LINES)
    with pytest.raises(etl.EtlError, match="SHA-256"):
        etl.import_file(clean_rees46, path, expected=etl.Source(expected.url, expected.size, "0" * 64))
    assert q(clean_rees46, "SELECT to_regclass('rees46.import_runs')") == [(None,)]


@pytest.mark.db
def test_import_leaves_the_three_service_schemas_untouched(seeded_db, tmp_path):
    from data import verify

    before = verify.fingerprint(seeded_db)
    path, expected = make_source(tmp_path, LINES)
    try:
        etl.import_file(seeded_db, path, expected=expected)
        assert verify.fingerprint(seeded_db) == before and verify.check(seeded_db) == []
    finally:
        with psycopg.connect(seeded_db, autocommit=True) as c:
            c.execute("DROP SCHEMA IF EXISTS rees46 CASCADE")


@pytest.mark.db
def test_migrate_reset_leaves_the_rees46_schema_untouched(migrated_db):
    """Réciproque du test précédent : `migrate --reset` n'efface que les 3 schémas des services."""
    from data import migrate

    with psycopg.connect(migrated_db, autocommit=True) as c:
        c.execute("DROP SCHEMA IF EXISTS rees46 CASCADE")
        c.execute("CREATE SCHEMA rees46")
        c.execute("CREATE TABLE rees46.canary (id int)")
        c.execute("INSERT INTO rees46.canary VALUES (1)")
    try:
        migrate.reset(migrated_db, allow_data_loss=True, allow_decision_loss=True)
        assert q(migrated_db, "SELECT id FROM rees46.canary") == [(1,)]
    finally:
        with psycopg.connect(migrated_db, autocommit=True) as c:
            c.execute("DROP SCHEMA IF EXISTS rees46 CASCADE")
        migrate.migrate(migrated_db)  # rétablit l'état attendu par les autres tests


@pytest.mark.db
def test_verify_detects_a_tampered_table(sample):
    url, path, expected = sample
    etl.import_file(url, path, expected=expected)
    assert etl.verify(url) == []
    with psycopg.connect(url, autocommit=True) as c:
        c.execute("INSERT INTO rees46.purchase_lines VALUES (1, 100, '2019-01-01', 5, 1)")
    assert etl.verify(url) != []


# --- téléchargement, rapport et CLI ----------------------------------------------------------------------

def test_download_verifies_and_never_leaves_a_corrupt_file(tmp_path):
    src, expected = make_source(tmp_path, [",".join(GOOD)])
    served = etl.Source(src.as_uri(), expected.size, expected.sha256)
    dest = tmp_path / "raw" / "rees46"
    assert etl.download(dest, served) == dest / "purchases.csv.gz"
    assert (dest / "purchases.csv.gz").read_bytes() == src.read_bytes()
    bad = etl.Source(src.as_uri(), expected.size, "0" * 64)
    other = tmp_path / "other"
    with pytest.raises(etl.EtlError, match="SHA-256"):
        etl.download(other, bad)
    assert list(other.iterdir()) == []  # ni fichier final, ni fichier partiel


@pytest.mark.db
def test_report_gives_revenue_orders_top_products_and_monthly_trend(sample):
    url, path, expected = sample
    etl.import_file(url, path, expected=expected)
    text = etl.report(url)
    assert "chiffre d'affaires total : 1 013.35" in text      # 162.35 + 41.00 + 810.00 = 1013.35 (unité monétaire inconnue)
    assert "dont electronics + computers : 203.35" in text
    assert "achats (commandes) : 7" in text
    assert "2020-01" in text and "2020-03" in text
    assert "1. produit 300" in text and "2. produit 100" in text and "3. produit 200" in text


@pytest.mark.db
def test_cli_import_verify_report_exit_codes(sample, capsys):
    url, path, expected = sample
    assert etl.main(["import", "--database-url", url, "--file", str(path)]) == 1  # taille officielle ≠ fichier de test
    assert "taille inattendue" in capsys.readouterr().err
    etl.import_file(url, path, expected=expected)
    assert etl.main(["verify", "--database-url", url]) == 0
    assert etl.main(["report", "--database-url", url]) == 0
    assert "chiffre d'affaires" in capsys.readouterr().out
    assert etl.main(["import", "--database-url", "postgresql://lso:lso@localhost:5433/lso_dev",
                     "--file", str(path)]) == 1
    assert "test" in capsys.readouterr().err


@pytest.mark.db
def test_fingerprint_does_not_depend_on_the_session_timezone(sample):
    url, path, expected = sample
    etl.import_file(url, path, expected=expected)
    first = etl.fingerprint(url)
    assert etl.fingerprint(url + "?options=-c%20TimeZone%3DAsia/Tokyo") == first


@pytest.mark.db
def test_bad_header_is_refused_before_replace_touches_anything(tmp_path, sample):
    url, path, expected = sample
    etl.import_file(url, path, expected=expected)
    (tmp_path / "bad").mkdir()
    bad, bad_expected = make_source(tmp_path / "bad", LINES, header="a,b")
    with pytest.raises(etl.EtlError, match="en-tête"):
        etl.import_file(url, bad, expected=bad_expected, replace=True)
    assert q(url, "SELECT count(*) FROM rees46.purchase_lines") == [(7,)]


@pytest.mark.db
def test_report_states_the_share_of_source_rows_it_covers(sample):
    url, path, expected = sample
    etl.import_file(url, path, expected=expected)
    assert "8 lignes sur 12" in etl.report(url)


def test_invalid_utf8_or_truncated_gzip_is_a_clean_etl_error(tmp_path):
    bad_utf8 = tmp_path / "a.csv.gz"
    bad_utf8.write_bytes(gzip.compress((HDR + "\n").encode() + b"\xff\xfe\n"))
    with pytest.raises(etl.EtlError, match="lecture"):
        list(etl.read_rows(bad_utf8))
    truncated = tmp_path / "b.csv.gz"
    truncated.write_bytes(gzip.compress(((HDR + "\n") + (",".join(GOOD) + "\n") * 500).encode())[:-20])
    with pytest.raises(etl.EtlError, match="lecture"):
        list(etl.read_rows(truncated))
