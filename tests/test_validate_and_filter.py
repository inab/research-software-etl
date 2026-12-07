"""`validate_and_filter` drops only the invalid element, not the whole field."""

import pytest
from pydantic import ValidationError

from domain.models.software_instance.main import instance
from shared.utils import validate_and_filter


def test_one_bad_list_item_keeps_the_others():
    tool = validate_and_filter(
        instance,
        name="x",
        webpage=["https://ok.org", "not a url"],
        operating_system=["Linux", "Plan9"],
    )

    assert [str(url) for url in tool.webpage] == ["https://ok.org/"]
    assert [os.value for os in tool.operating_system] == ["Linux"]


def test_bad_key_inside_an_item_keeps_the_item():
    tool = validate_and_filter(
        instance, name="x", license=[{"name": "MIT", "url": "nope"}]
    )

    assert [(lic.name, lic.url) for lic in tool.license] == [("MIT", None)]


def test_union_item_matching_no_member_is_dropped_alone():
    edam = {
        "vocabulary": "EDAM",
        "term": "Proteomics",
        "uri": "http://edamontology.org/topic_0121",
    }
    tool = validate_and_filter(
        instance, name="x", topics=[edam, {"vocabulary": "EDAM", "term": "zzz"}]
    )

    assert [topic.term for topic in tool.topics] == ["Proteomics"]


def test_field_of_the_wrong_shape_is_dropped_whole():
    tool = validate_and_filter(
        instance, name="x", test="maybe", webpage=["https://ok.org"]
    )

    assert tool.test is False
    assert [str(url) for url in tool.webpage] == ["https://ok.org/"]


def test_caller_data_is_not_modified():
    webpage = ["https://ok.org", "not a url"]

    validate_and_filter(instance, name="x", webpage=webpage)

    assert webpage == ["https://ok.org", "not a url"]


def test_missing_required_field_still_raises():
    with pytest.raises(ValidationError):
        validate_and_filter(instance, webpage=["https://ok.org"])


def test_repository_without_url_is_dropped_not_crashing():
    tool = validate_and_filter(
        instance,
        name="x",
        repository=[{"url": "https://github.com/a/b"}, {"source_isFree": True}],
    )

    assert [(str(r.url), r.kind.value) for r in tool.repository] == [
        ("https://github.com/a/b", "github")
    ]


def test_excluded_value_is_logged_on_one_line(caplog):
    validate_and_filter(instance, name="mytool", webpage=["not a url"])

    lines = [r.getMessage() for r in caplog.records]
    assert len(lines) == 1
    assert "mytool" in lines[0] and "webpage.0" in lines[0] and "\n" not in lines[0]
