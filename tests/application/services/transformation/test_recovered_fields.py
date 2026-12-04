"""
Raw fields the importers store that the transformers used to drop.

Each test pins one field that is now carried into the standardized record,
using raw records shaped like the ones in `alambiqueDev` (Nov 2026).
"""

from application.services.publications.bioconductor_extractor_standardizer import (
    BioconductorPublicationStandardizer,
)
from application.services.transformation.bioconda_recipes import (
    biocondaRecipesStandardizer,
)
from application.services.transformation.bioconductor import bioconductorStandardizer
from application.services.transformation.galaxy_opeb import galaxyOPEBStandardizer
from application.services.transformation.github import githubStandardizer
from application.services.transformation.toolshed import toolshedStandardizer
from application.use_cases.transformation.publications_processing import (
    resolve_publications_for_page,
)
from domain.models.software_instance.main import instance
from infrastructure.config import PipelineConfig
from tests.fakes import FakeDatabaseAdapter, fake_repos


def _one(standardizer, raw):
    tools = standardizer.transform_one(raw, [])
    assert len(tools) == 1
    return tools[0]


# --------------------------------------------------------------------------- #
# ToolShed wrappers
# --------------------------------------------------------------------------- #


def _toolshed_raw(**data):
    return {"data": {"id": "trimmer", "name": "Trimmer", "version": "1.0", **data}}


def test_toolshed_formats_are_read_from_input_and_output():
    tool = _one(
        toolshedStandardizer,
        _toolshed_raw(input=["fasta,fastq"], output=["tabular"]),
    )

    assert {f.term for f in tool.input} == {"FASTA", "FASTQ"}
    assert {str(f.uri) for f in tool.output} == {"http://edamontology.org/format_3475"}


def test_toolshed_unmatched_formats_do_not_drop_the_matched_ones():
    # `rdata` and `zip` have no EDAM equivalent; they used to fail the whole list.
    tool = _one(
        toolshedStandardizer,
        _toolshed_raw(input=["rdata", "fasta"], output=["zip"]),
    )

    assert [f.term for f in tool.input] == ["FASTA"]
    assert tool.output == []


def test_toolshed_package_requirements_become_dependencies():
    tool = _one(
        toolshedStandardizer,
        _toolshed_raw(
            requirements=[
                {"type": "package", "version": "0.23.4", "name": "pandas"},
                {"type": "package", "version": None, "name": "numpy"},
                {"type": "container", "version": None, "name": "quay.io/x/y"},
            ]
        ),
    )

    assert tool.dependencies == ["pandas 0.23.4", "numpy"]


# --------------------------------------------------------------------------- #
# Bioconductor
# --------------------------------------------------------------------------- #


def _bioconductor_raw(**data):
    return {
        "@source_url": "https://git.bioconductor.org/packages/BBCAnalyzer",
        "data": {"Package": "BBCAnalyzer", "Version": "1.0.0", **data},
    }


def test_bioconductor_author_field_is_used_without_authors_r():
    tool = _one(
        bioconductorStandardizer,
        _bioconductor_raw(
            Author=[
                {"name": "Sarah Sandmann"},
                {"name": "Jane Roe", "email": "jane@example.org"},
                {"other": "unparseable"},
            ],
            Maintainer=[
                {"name": "Sarah Sandmann", "email": "sarah.sandmann@uni-muenster.de"}
            ],
        ),
    )

    by_name = {author.name: author for author in tool.authors}
    assert set(by_name) == {"Sarah Sandmann", "Jane Roe"}
    assert by_name["Sarah Sandmann"].maintainer is True
    assert by_name["Jane Roe"].maintainer is False
    assert by_name["Jane Roe"].email == "jane@example.org"


def test_bioconductor_biocviews_become_topics():
    tool = _one(
        bioconductorStandardizer,
        _bioconductor_raw(biocViews=["Software", "Sequencing", "SNP", "SNP"]),
    )

    assert [(t.vocabulary, t.term) for t in tool.topics] == [
        ("biocViews", "Sequencing"),
        ("biocViews", "SNP"),
    ]
    assert str(tool.topics[0].uri) == (
        "https://bioconductor.org/packages/release/BiocViews.html#___Sequencing"
    )


def test_bioconductor_publication_year_is_read():
    publication = BioconductorPublicationStandardizer.standardize(
        {"title": "DEsubs", "journal": "Bioinformatics", "year": "2016"}
    )

    assert publication.year == 2016


# --------------------------------------------------------------------------- #
# Bioconda recipes
# --------------------------------------------------------------------------- #


def test_bioconda_multi_source_recipe_keeps_every_source_url():
    raw = {
        "data": {
            "name": "cfm",
            "@type": "cmd",
            "package": {"version": "33"},
            "source": [
                {"url": "https://depot.galaxyproject.org/software/cfm/cfm.zip"},
                {"url": ["https://a.org/x.tar.gz", "https://b.org/x.tar.gz"]},
            ],
        }
    }

    tool = _one(biocondaRecipesStandardizer, raw)

    expected = {
        "https://depot.galaxyproject.org/software/cfm/cfm.zip",
        "https://a.org/x.tar.gz",
        "https://b.org/x.tar.gz",
    }
    assert {str(url) for url in tool.source_code} == expected
    assert {str(url) for url in tool.download} == expected


def test_bioconda_doc_url_is_used_as_documentation():
    raw = {
        "data": {
            "name": "tool",
            "@type": "cmd",
            "package": {"version": "1"},
            "about": {
                "home": "https://tool.org",
                "doc_url": "https://tool.readthedocs.io",
            },
        }
    }

    tool = _one(biocondaRecipesStandardizer, raw)

    urls = {str(doc.url) for doc in tool.documentation}
    assert "https://tool.readthedocs.io/" in urls
    assert "https://tool.org/" not in urls


# --------------------------------------------------------------------------- #
# Galaxy (OpenEBench)
# --------------------------------------------------------------------------- #


def test_galaxy_opeb_operating_systems_are_set():
    raw = {"data": {"@label": "cut1", "@version": "1.0", "name": "Cut"}}

    tool = _one(galaxyOPEBStandardizer, raw)

    assert {os.value for os in tool.operating_system} == {"macOS", "Linux"}
    assert "operating_systems" not in tool.model_dump()


# --------------------------------------------------------------------------- #
# GitHub publications
# --------------------------------------------------------------------------- #


def test_github_publications_are_resolved():
    raw = {
        "_id": "github/pysradb",
        "data": {
            "publication": [
                {
                    "title": "pysradb: A Python package",
                    "year": "2019",
                    "doi": "10.12688/f1000research.18676.1",
                    "url": "https://doi.org/10.12688/f1000research.18676.1",
                }
            ]
        },
    }
    db = FakeDatabaseAdapter()
    repos = fake_repos(db, publications=True)

    result = resolve_publications_for_page([raw], "github", PipelineConfig(), repos)

    assert len(result[0]) == 1
    stored = repos.publications.find_by_doi("10.12688/f1000research.18676.1")
    assert stored["data"]["title"] == "pysradb: A Python package"
    assert stored["data"]["year"] == 2019


def test_github_transformer_does_not_carry_a_stray_publications_field():
    data = {
        "name": "pysradb",
        "description": ["d"],
        "version": [],
        "label": ["pysradb"],
        "links": [],
        "webpage": [],
        "download": [],
        "repository": ["https://github.com/saketkc/pysradb"],
        "os": [],
        "documentation": [],
        "authors": [],
        "publication": [{"title": "x"}],
        "topics": [],
        "license": [],
    }

    tool = _one(githubStandardizer, {"data": data})

    assert "publications" not in tool.model_dump()


# --------------------------------------------------------------------------- #
# Model
# --------------------------------------------------------------------------- #


def test_model_keeps_structured_formats_untouched():
    edam = {
        "vocabulary": "EDAM",
        "term": "FASTA",
        "uri": "http://edamontology.org/format_1929",
    }

    tool = instance(name="x", input=[edam, {"term": "rdata", "uri": None}])

    assert [str(f.uri) for f in tool.input] == ["http://edamontology.org/format_1929"]
