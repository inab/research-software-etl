from typing import List, Optional
from pydantic import BaseModel, Field, field_validator
import re
import unicodedata


# ------------------ TITLE CLEANING ------------------

# LaTeX accent commands and the Unicode combining mark each one stands for.
_LATEX_ACCENTS = {
    "`": "̀",  # grave      {\`e} -> è
    "'": "́",  # acute      {\'e} -> é
    "^": "̂",  # circumflex {\^o} -> ô
    "~": "̃",  # tilde      {\~n} -> ñ
    '"': "̈",  # umlaut     {\"u} -> ü
    "c": "̧",  # cedilla    {\c c} -> ç
}
_LATEX_ACCENT = re.compile(r"\{?\\([`'^~\"]|c\s)\s*\{?([A-Za-z])\}?\}?")


def clean_title(title: Optional[str]) -> Optional[str]:
    """
    Remove BibTeX markup from a publication title.

    Titles parsed from BibTeX (ToolShed citations, Bioconductor CITATION files,
    README/CITATION.cff via the github-metadata-api) keep the braces BibTeX uses to
    protect capitalisation (``{P}ython``), stray braces left by the parsers
    (``DEsubs}:``), LaTeX accents (``esp{\\`e}ces``) and hard line breaks. The same
    paper then has a different title depending on the source, and publications
    without a DOI are matched by exact title, so it is stored twice.

    Accents become the accented character, braces are removed and whitespace is
    collapsed. Anything else is left as it is.
    """
    if not isinstance(title, str):
        return title

    def accent(match):
        command, letter = match.group(1).strip(), match.group(2)
        return unicodedata.normalize("NFC", letter + _LATEX_ACCENTS[command])

    cleaned = _LATEX_ACCENT.sub(accent, title)
    cleaned = cleaned.replace("{", "").replace("}", "")
    cleaned = " ".join(cleaned.split())
    return cleaned


# ------------------ CITATIONS MODEL ------------------


class YearlyCitation(BaseModel):
    """Model for tracking citations per year."""

    year: int = Field(..., description="Year")
    count: int = Field(..., description="Citation count")


class CitationSource(BaseModel):
    """Model for tracking citations from a single source (Google Scholar, Semantic Scholar, etc.)."""

    source_id: str = Field(..., description="Unique ID from the citation source")
    total_citations: int = Field(default=0, description="Total number of citations")
    citations_per_year: List[YearlyCitation] = Field(
        default={}, description="Citations count per year"
    )


# ------------------ PUBLICATION METADATA ------------------


class Publication(BaseModel):
    """Stores publication metadata inside 'data' for consistency with software collection."""

    doi: Optional[str] = Field(
        pattern=r"10\.\d{4,9}\/[-._;()\/:a-zA-Z0-9]+",
        default=None,
        description="Digital Object Identifier",
    )
    pmcid: Optional[str] = Field(
        pattern=r"^PMC\d+$", default=None, description="PubMed Central ID"
    )
    pmid: Optional[str] = Field(
        pattern=r"^\d+$", default=None, description="PubMed Central ID"
    )
    url: Optional[str] = Field(None, description="URL to the paper or publisher's page")
    title: Optional[str] = Field(..., description="Title of the paper")
    abstract: Optional[str] = Field(None, description="Abstract of the paper")
    # authors: Optional[List[str]] = Field(None, description="List of authors")
    year: Optional[int] = Field(None, description="Year of publication")
    journal: Optional[str] = Field(None, description="Journal or conference name")
    citations: Optional[List[CitationSource]] = Field(
        None, description="Citation data from various sources"
    )

    @field_validator("title", mode="before")
    @classmethod
    def clean_title_markup(cls, value) -> Optional[str]:
        """Remove BibTeX braces, LaTeX accents and line breaks (see `clean_title`)."""
        return clean_title(value)

    @field_validator("pmcid", mode="before")
    @classmethod
    def drop_pmcid_version(cls, value):
        """``PMC6966772.4`` names version 4 of the article; the ID is ``PMC6966772``."""
        if isinstance(value, str):
            value = re.sub(r"^(PMC\d+)\.\d+$", r"\1", value.strip())
        return value

    @field_validator("doi", mode="before")
    @classmethod
    def clean_doi(cls, value) -> str:
        """
        Ensures that the DOI is trimmed to exclude the URL if it is provided as a full DOI URL.
        """
        if value and value.startswith("https://doi.org/"):
            match = re.match(r"https://doi\.org/(.+)", value)
            if match:
                value = match.group(1)

        return value
