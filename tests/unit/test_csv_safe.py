"""CSV formula-injection guard tests (OWASP: prefix =,+,-,@ trigger cells)."""

from fhrs.api.main import _csv_safe


def test_csv_safe_prefixes_formula_triggers():
    assert _csv_safe("=cmd|'/c calc'!A1") == "'=cmd|'/c calc'!A1"
    assert _csv_safe("+1+2") == "'+1+2"
    assert _csv_safe("@SUM(A1:A2)") == "'@SUM(A1:A2)"
    assert _csv_safe("\t=1+1") == "'\t=1+1"
    assert _csv_safe("\r=1+1") == "'\r=1+1"


def test_csv_safe_leaves_pure_numbers_alone():
    # negative coordinates are legitimate data, not formulas
    assert _csv_safe("-12.345") == "-12.345"
    assert _csv_safe("-0.001") == "-0.001"
    assert _csv_safe("42") == "42"


def test_csv_safe_passes_through_non_strings_and_plain_text():
    assert _csv_safe("SRR1234567") == "SRR1234567"
    assert _csv_safe(None) is None
    assert _csv_safe(3.14) == 3.14
    assert _csv_safe("") == ""
    # dash followed by non-numeric is a formula attempt
    assert _csv_safe("-1+2") == "'-1+2"
    assert _csv_safe("-cmd") == "'-cmd"
