import pytest

from domain.models.publication.publication import Publication, clean_title


@pytest.mark.parametrize(
    "raw, expected",
    [
        (
            "Scikit-learn: Machine Learning in {P}ython",
            "Scikit-learn: Machine Learning in Python",
        ),
        ("DEsubs}: an R package", "DEsubs: an R package"),
        (
            "{CAP3: A DNA sequence assembly program.}",
            "CAP3: A DNA sequence assembly program.",
        ),
        (
            "API design for machine learning software: experiences from the scikit-learn\nproject",
            "API design for machine learning software: experiences from the scikit-learn project",
        ),
        (
            "Vigie-Chiro: suivi des esp{\\`e}ces communes",
            "Vigie-Chiro: suivi des espèces communes",
        ),
        ("M{\\\"u}ller and {\\'e}t{\\c c}", "Müller and étç"),
        ("A plain title", "A plain title"),
        (None, None),
    ],
)
def test_clean_title(raw, expected):
    assert clean_title(raw) == expected


def test_clean_title_is_idempotent():
    once = clean_title("P}axtools{R}: {P}athway {A}nalysis")
    assert clean_title(once) == once == "PaxtoolsR: Pathway Analysis"


def test_publication_model_cleans_incoming_titles():
    publication = Publication(title="beadarray: {R} classes for {I}llumina data")
    assert publication.title == "beadarray: R classes for Illumina data"
