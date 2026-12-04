import logging
from typing import Any, Dict, List

from application.services.publications.publication_extractor import PublicationExtractor
from application.services.publications.publication_standardizer import (
    PublicationStandardizer,
)
from domain.models.publication.publication import Publication
from shared.utils import validate_and_filter

logger = logging.getLogger("rs-etl-pipeline")


class GithubPublicationExtractor(PublicationExtractor):
    """Extracts publication data from GitHub repository metadata."""

    @classmethod
    def extract_publications(cls, raw_data) -> List[Dict]:
        """
        The github-metadata-api returns the repository's publications in
        ``data.publication``: journal references found in the README and in
        ``CITATION.cff``, as ``{title, year, doi, url}`` dicts.
        """
        publications = (raw_data.get("data") or {}).get("publication") or []
        return [pub for pub in publications if isinstance(pub, dict)]


class GithubPublicationStandardizer(PublicationStandardizer):
    """Standardizes publication data from GitHub repository metadata."""

    @classmethod
    def standardize(cls, raw_data) -> Dict[str, Any]:
        try:
            publication_dict = {
                "doi": raw_data.get("doi"),
                "url": raw_data.get("url"),
                "pmid": raw_data.get("pmid"),
                "pmcid": raw_data.get("pmcid"),
                "title": raw_data.get("title"),
                "year": raw_data.get("year"),
                "journal": raw_data.get("journal"),
            }

            return validate_and_filter(Publication, **publication_dict)

        except Exception as e:
            logger.error(f"Error processing GitHub publication data: {str(e)}")
            return None
