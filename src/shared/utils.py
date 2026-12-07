import copy
import hashlib
import json
import time
import logging
import urllib.parse
from functools import wraps
from typing import Any, Optional
from pydantic import ValidationError

logger = logging.getLogger("rs-etl-pipeline")


# --------------------------------------------
# Galaxy EU link migration
# --------------------------------------------
# Galaxy EU tool links used to live on the Freiburg domain
# (https://galaxy.bi.uni-freiburg.de/tool_runner?tool_id=...), which no longer
# resolves. The current instance answers the same tool at
# https://usegalaxy.eu/root?tool_id=<tool>.
OLD_GALAXY_EU_HOST = "galaxy.bi.uni-freiburg.de/tool_runner"


def usegalaxy_eu_url(url: str) -> Optional[str]:
    """
    Given an old Galaxy EU tool link, build an equivalent link on the current
    usegalaxy.eu domain. Returns ``None`` for any URL that is not an old Galaxy
    EU ``tool_runner`` link or from which a tool id cannot be extracted.
    """
    if not isinstance(url, str) or OLD_GALAXY_EU_HOST not in url:
        return None

    parsed = urllib.parse.urlparse(url)
    tool_id = urllib.parse.parse_qs(parsed.query).get("tool_id", [None])[0]
    if not tool_id:
        return None

    # tool_id is a toolshed path such as
    # "toolshed.g2.bx.psu.edu/repos/<owner>/<repo>/<tool>/<version>";
    # usegalaxy.eu addresses the tool by its short name (the tool segment,
    # second from the end). A bare tool id without a path is used as is.
    segments = tool_id.split("/")
    tool_name = segments[-2] if len(segments) >= 2 else tool_id
    return f"https://usegalaxy.eu/root?tool_id={tool_name}"


def _canonicalize(value: Any) -> Any:
    """
    Rewrite ``value`` into a form whose JSON serialization does not depend on
    list order.

    Merged tool ``data`` is built through pydantic validators that call
    ``list(set(...))`` (``source_code``, ``description``, ...), so the order of
    those lists is not stable from one run to the next even when the content is
    identical. Sorting every list here makes the fingerprint order-insensitive:
    it flips only when the *set* of values changes, not when they are shuffled.

    The trade-off is that a change consisting solely of reordering a list (e.g.
    which ``version`` is listed first) is not seen as a change. FAIR indicators
    key on presence and counts rather than position, so this is acceptable.
    """
    if isinstance(value, dict):
        return {key: _canonicalize(val) for key, val in value.items()}
    if isinstance(value, list):
        canon = [_canonicalize(item) for item in value]
        return sorted(
            canon, key=lambda item: json.dumps(item, sort_keys=True, default=str)
        )
    return value


def content_hash(data: dict) -> str:
    """
    A stable fingerprint of a record's ``data`` payload.

    Two records with the same content produce the same hash regardless of
    run-to-run list ordering, so a stage can tell whether a record actually
    changed since the previous run. Pure: no clock, no database, no
    iteration-order dependence.
    """
    payload = json.dumps(
        _canonicalize(data), sort_keys=True, default=str, ensure_ascii=False
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# --------------------------------------------
# Constants
# --------------------------------------------
global webTypes
webTypes = ["rest", "web", "app", "suite", "workbench", "db", "soap", "sparql"]


sources_labels = {
    "BIOCONDUCTOR": "bioconductor",
    "BIOCONDA": "bioconda",
    "BIOTOOLS": "biotools",
    "TOOLSHED": "toolshed",
    "GALAXY_METADATA": "galaxy_metadata",
    "SOURCEFORGE": "sourceforge",
    "GALAXY_EU": "galaxy",
    "OPEB_METRICS": "opeb_metrics",
    "BIOCONDA_RECIPES": "bioconda_recipes",
    "BIOCONDA_CONDA": "bioconda_conda",
    "REPOSITORIES": "repository",
    "GITHUB": "github",
    "BITBUCKET": "bitbucket",
}


def timeit(func):
    @wraps(func)
    def timeit_wrapper(*args, **kwargs):
        start_time = time.perf_counter()
        result = func(*args, **kwargs)
        end_time = time.perf_counter()
        total_time = end_time - start_time
        print(f"Function {func.__name__}{args} {kwargs} Took {total_time:.4f} seconds")
        return result

    return timeit_wrapper


def is_github_repo(url):
    """
    Checks if the url is a github repository.
    - url: url to check
    """
    if isinstance(url, str):
        if "github.com/" in url:
            if len(url.split("github.com/")) > 1:
                end = url.split("github.com/")[1]
                if len(end.split("/")) >= 2:
                    owner = end.split("/")[0]
                    repo = end.split("/")[1]

                    clean_repo = f"https://github.com/{owner}/{repo}"
                    return clean_repo

    else:
        return None


def is_gitlab_repo(url):
    """
    Checks if the url is a gitlab repository.
    - url: url to check
    """
    if isinstance(url, str):
        if "gitlab.com/" in url:
            if len(url.split("gitlab.com/")) > 1:
                end = url.split("gitlab.com/")[1]
                if len(end.split("/")) >= 2:
                    owner = end.split("/")[0]
                    repo = end.split("/")[1]

                    clean_repo = f"https://gitlab.com/{owner}/{repo}"
                    return clean_repo

    else:
        return None


def is_bitbucket_repo(url):
    """
    Checks if the url is a bitbucket repository.
    - url: url to check
    """
    if isinstance(url, str):
        if "bitbucket.org/" in url:
            if len(url.split("bitbucket.org/")) > 1:
                end = url.split("bitbucket.org/")[1]
                if len(end.split("/")) >= 2:
                    owner = end.split("/")[0]
                    repo = end.split("/")[1]

                    clean_repo = f"https://bitbucket.org/{owner}/{repo}"
            return clean_repo

    else:
        return None


def is_repository(url):
    """
    Checks if the url is a repository.
    - url: url to check
    """
    gh_repo = is_github_repo(url)
    if gh_repo:
        return {"kind": "github", "url": gh_repo}

    gitlab_repo = is_gitlab_repo(url)
    if gitlab_repo:
        return {"kind": "gitlab", "url": gitlab_repo}

    bitbucket_repo = is_bitbucket_repo(url)
    if bitbucket_repo:
        return {"kind": "bitbucket", "url": bitbucket_repo}

    return None


_DROP = object()  # marks a value to remove; see `_prune`


def _prune(data: dict, loc: tuple) -> bool:
    """
    Mark for removal the deepest value of ``data`` on the error path ``loc``.

    ``loc`` can go further than ``data`` does: pydantic adds the names of union
    members (``('topics', 0, 'vocabularyItem', 'uri')``) and points at missing keys.
    The path is followed while it exists, and the last value reached is dropped: the
    key itself when it exists (a bad ``email`` inside an author), otherwise the item
    holding it (a topic matching no union member, an author missing a required
    ``name``). Returns False when only the record itself could be dropped.
    """
    parent, key, node = None, None, data
    for step in loc:
        if isinstance(node, dict) and step in node:
            parent, key, node = node, step, node[step]
        elif isinstance(node, list) and isinstance(step, int) and 0 <= step < len(node):
            parent, key, node = node, step, node[step]
        else:
            break
    if parent is None or node is _DROP:
        return parent is not None
    parent[key] = _DROP
    return True


def _purge(value):
    """Remove the values `_prune` marked, from dicts and lists at any depth."""
    if isinstance(value, dict):
        return {k: _purge(v) for k, v in value.items() if v is not _DROP}
    if isinstance(value, list):
        return [_purge(v) for v in value if v is not _DROP]
    return value


def validate_and_filter(instance_cls, **data):
    """
    Validate ``data`` against ``instance_cls``, dropping only what fails.

    An invalid element is removed on its own: one bad URL in a list of webpages
    drops that URL, an invalid ``email`` drops the email but keeps the author, and
    a topic that matches no vocabulary drops that topic. A field is dropped whole
    only when the field itself is invalid (e.g. a string where a list is expected).
    Raises ``ValidationError`` if the record cannot be made valid (e.g. a missing
    required field).
    """
    data = copy.deepcopy(data)
    try:
        return instance_cls(**data)
    except ValidationError as e:
        error = e

    # Removing an item can expose another error (e.g. an emptied required list),
    # so repeat while each round removes something.
    label = f"{instance_cls.__name__} {data.get('name') or data.get('title') or ''}".strip()
    for _ in range(10):
        pruned = False
        for detail in error.errors():
            field = ".".join(str(part) for part in detail["loc"])
            value = (
                "missing"
                if detail["type"] == "missing"
                else repr(str(detail.get("input"))[:80])
            )
            logger.warning(
                f"Excluded invalid value from {label[:80]}: {field} = {value} "
                f"({detail['msg']})"
            )
            pruned = _prune(data, tuple(detail["loc"])) or pruned
        if not pruned:
            raise error
        data = _purge(data)
        try:
            return instance_cls(**data)
        except ValidationError as e:
            error = e
    raise error
