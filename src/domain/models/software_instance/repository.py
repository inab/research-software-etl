from pydantic import BaseModel, HttpUrl, model_validator
from typing import Optional
from enum import Enum


class repository_kind(str, Enum):
    """
    Class to represent a repository kind. These are the kinds normally found
    for the tools in the Life Sciences.
    """

    github = "github"
    bitbucket = "bitbucket"
    sourceforge = "sourceforge"
    gitlab = "gitlab"
    bioconda = "bioconda"
    bioconductor = "bioconductor"


class repository_item(BaseModel):
    """
    Class to represent a repository.
    """

    url: HttpUrl
    kind: Optional[repository_kind] = None
    source_hasAnonymousAccess: Optional[bool] = None
    source_isDownloadRegistered: Optional[bool] = None
    source_isFree: Optional[bool] = None
    source_isRepoAccessible: Optional[bool] = None

    @model_validator(mode="before")
    @classmethod
    def guess_kind(cls, data):
        """
        Guess the kind of the repository.
        """
        # Not a dict, or no url: leave it to field validation, which drops it.
        if not isinstance(data, dict) or data.get("kind", None):
            return data
        url = str(data.get("url") or "")
        if "github.com" in url:
            data["kind"] = "github"
        elif "bitbucket.org" in url:
            data["kind"] = "bitbucket"
        elif "sourceforge.net" in url:
            data["kind"] = "sourceforge"
        elif "gitlab.com" in url:
            data["kind"] = "gitlab"
        elif "anaconda.org/bioconda" in url:
            data["kind"] = "bioconda"
        elif "git.bioconductor.org" in url:
            data["kind"] = "bioconductor"
        else:
            data["kind"] = None

        return data
