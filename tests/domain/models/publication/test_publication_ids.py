"""Identifier clean-up in the Publication model."""

from domain.models.publication.publication import Publication


def test_pmcid_version_suffix_is_removed():
    assert Publication(title="t", pmcid="PMC6966772.4").pmcid == "PMC6966772"


def test_plain_pmcid_is_unchanged():
    assert Publication(title="t", pmcid="PMC6966772").pmcid == "PMC6966772"
