# Metadata mapping

This page maps metadata in both directions:

- **[Sources → Observatory](#how-a-field-travels)**: where each field of an Observatory tool
  record comes from: which registry it originates in, how it reached the Observatory
  database, and what was done to it along the way.
- **[Observatory → exports](#exports-observatory-cff-and-masmp-json-ld)**: how a tool record
  becomes a `CITATION.cff` file or a maSMP JSON-LD document.

It is written for people who know the source registries
(bio.tools, Bioconda, Bioconductor, Galaxy, GitHub, …) but not the Observatory internals.


---

## Sources at a glance

| Source label | Upstream | Importer | How the raw record is obtained | One raw record per… | Reaches final tools in a default run? |
|---|---|---|---|---|---|
| `biotools` | [bio.tools](https://bio.tools) | `opeb-tools-importer` | Read from the **OpenEBench tool API** (`openebench.bsc.es/monitor/tool`), which republishes bio.tools entries in its own JSON format | bio.tools entry × version × type, as split by OpenEBench | Yes |
| `bioconda_recipes` | [Bioconda](https://bioconda.github.io) | `bioconda-importer` | Parses each recipe's `meta.yaml` in [bioconda-recipes](https://github.com/bioconda/bioconda-recipes) with `bioconda_utils` (rendered Jinja) | package × inferred type (`cmd`/`lib`) | Yes |
| `bioconductor` | [Bioconductor](https://bioconductor.org) | `bioconductor-importer` | Clones each package from `git.bioconductor.org`, reads `DESCRIPTION` (via R `desc`) and `inst/CITATION` | package (current version) | Yes |
| `toolshed` | [Galaxy ToolShed](https://toolshed.g2.bx.psu.edu) | `toolshed-config-importer` | Downloads each ToolShed repository archive and parses every Galaxy tool **XML wrapper** (macros and tokens resolved) | tool wrapper | Yes |
| `galaxy_metadata` | Galaxy ToolShed | `toolshed-metadata-importer` | ToolShed API: `/api/repositories` → `/api/repositories/<id>/metadata`, latest revision | tool id × version listed in a repository | Yes |
| `github` | GitHub | `github-importer` | For every GitHub repo **already found in other sources**, calls the Observatory's [github-metadata-api](https://github.com/inab/github-metadata-api) (GitHub GraphQL API + repo files) | repository | Yes |
| `sourceforge` | [SourceForge](https://sourceforge.net) | `sourceforge-importer` | Scrapes project pages listed under `sourceforge.net/directory/bio-informatics/` | project | Yes |
| `galaxy` | A Galaxy server (usegalaxy.eu), via OpenEBench | `opeb-tools-importer` | OpenEBench tool API records with `@id` `…/tool/galaxy:…` | tool × version | Stale: not imported since Aug 2025; existing raw records are still transformed |


---

## The final tool record

A document in the `tools` collection looks like this:

```json
{
  "_id": "…",                       // stable across runs (inherited from the previous run's tool)
  "source": ["biotools/trimal/cmd/1.4", "bioconda_recipes/trimal/cmd/1.4.1", "…"],
  "created_at": "2024-…",          // first time this tool appeared
  "last_updated_at": "2026-…",     // last run in which its content changed
  "content_hash": "…",
  "data": { … the fields below … }
}
```

`source` at the top level is the tool's **lineage**: the ids of the standardized
records it was merged from. They have the form `<source label>/<name>/<type>/<version>`,
so they also tell you which registries contributed. `data.source` is the plain list of
source labels.

### Fields of `data`

"Merge rule" says how values from several sources are combined into one tool.

| Field | Type | Meaning | Merge rule |
|---|---|---|---|
| `name` | string | Identifier-like name, lowercase for most sources | Name of the first record; the others go to `other_names` |
| `other_names` | list[str] | Names of merged records that differ from `name` | union |
| `type` | list[enum] | `cmd`, `web`, `db`, `app`, `lib`, `ontology`, `workflow`, `plugin`, `sparql`, `soap`, `script`, `rest`, `workbench`, `suite` | union |
| `version` | list[str] | Versions | union |
| `label` | list[str] | Display names | union |
| `preferred_label` | string | The single label shown in the front end | taken from the **most recently updated** source record that has one |
| `description` | list[str] | Descriptions (first letter capitalized, final `.` added) | union |
| `preferred_description` | string | The single description shown in the front end | most recently updated source record that has one |
| `webpage` | list[URL] | Homepages. URLs ending in an archive or file extension are removed, and so are `ftp://ftp.` links | union |
| `repository` | list[{`url`, `kind`}] | Source-code repositories. `kind` (`github`, `gitlab`, `bitbucket`, `sourceforge`, `bioconda`, `bioconductor`) is guessed from the host when the source does not give it | union by URL |
| `download` | list[URL] | Downloadable packages or archives | union |
| `source_code` | list[URL] | Source-code archives | union |
| `links` | list[URL] | Other links. **Only links to files** (`.tar`, `.gz`, `.zip`, `.json`, `.txt`, `.py`, `.md`, …) are kept | union |
| `operating_system` | list[enum] | `Linux`, `Windows`, `macOS`, `BSD`, `Solaris`, `Android`, `iOS`, `ChromeOS`, `other` (`Mac` → `macOS`) | union |
| `license` | list[{`name`, `url`}] | Licenses. After merge, `name` is mapped to an SPDX id and `url` to the SPDX page | merged by name, then SPDX-normalized and deduplicated |
| `documentation` | list[{`type`, `url`, `content`}] | Documentation links or inline text. `type` is free text (`general`, `installation_instructions`, `help`, `readme`, …); `documentation` is renamed to `general` | merged by (`type`, `url`) |
| `authors` | list[contributor] | {`name`, `email`, `type` (`Person`/`Organization`), `maintainer`, `url`, `orcid`}. Types such as institute, project, funding agency, division or consortium become `Organization`; having an ORCID makes it `Person` | merged by name, keeping the non-empty attributes |
| `dependencies` | list[str] | Dependency names, often with version constraints (`R (>= 4.0)`, `python >=3.8`) | union |
| `topics` | list[{`vocabulary`, `term`, `uri`}] | Topics from several vocabularies: EDAM (bio.tools), `biocViews` (Bioconductor) and GitHub repository topics (empty `vocabulary`). For EDAM URIs, `term` and `vocabulary` are filled from a bundled EDAM table | merged by (`uri`, `term`) |
| `operations` | list[{`vocabulary`, `term`, `uri`}] | EDAM operations | merged by (`uri`, `term`) |
| `input`, `output` | list[data_format] | {`vocabulary`, `term`, `uri`, `datatype`: {`vocabulary`, `term`, `uri`}}. Free-text formats are kept only if they exactly match an EDAM format label | merged by (`vocabulary`, `term`) |
| `tags` | list[str] | Free tags | union |
| `test` | bool | Test data or tests are available | logical OR |
| `publication` | list[ObjectId] | References to documents in the `publications` collection | union |
| `source` | list[str] | Source labels that contributed | union |

These fields are in the model but **no transformer fills them**, so they always hold
their default value (`false` or `[]`): `edam_topics`, `edam_operations` (bio.tools EDAM
terms go to `topics`/`operations` instead), `https`, `ssl`, `operational`, `bioschemas`
(website status is in the separate web-availability collection), `inst_instr`,
`contribution_policy`, `termsUse`, `languages`, `citation`, `sources_labels`.

---

## Which source fills which field

● mapped from the source's metadata · ◆ fixed or derived value set by the transformer
(not from the registry) · blank: not provided

| Field | biotools | bioconda_recipes | bioconductor | toolshed | galaxy_metadata | github | sourceforge | galaxy (OEB) |
|---|---|---|---|---|---|---|---|---|
| name | ● | ● | ● | ● | ● | ● | ● | ● |
| type | ● | ● | ◆ `lib` | ◆ `cmd` | ◆ `cmd` | | | ◆ `cmd` |
| version | ● | ● | ● | ● | ● | ● | | ● |
| label | ● | ● | ● | ● | ● | ● | ◆ | ● |
| description | ● | ● | ● | ● | | ● | ● | ● |
| webpage | ● | ● | ●◆ | | | ● | ● | ●◆ |
| repository | ● | ● | ● | ● | | ● | ● | |
| download | | ● | | | | ● | ◆ | |
| source_code | | ● | | | | | | |
| links | ● | | | | | ● | | |
| operating_system | ● | ◆ | ◆ | ◆ | | ● | ● | ◆ |
| license | ● | ● | ● | | | ● | ● | |
| documentation | ● | ◆● | | ● | | ● | | |
| authors | ● | ● | ● | | | ● | | |
| dependencies | | ● | ● | ● | ● | ● | | |
| topics | ● | | ● | | | ● | | |
| operations | ● | | | | | | | |
| input / output | ● | | | ● | | | | |
| tags | ● | | | | | | | |
| test | | | | ● | | | | |
| publication | ● | ● | ● | ● | | ● | | |

---

## Per-source mappings

### bio.tools (`biotools`)

The raw record is the **OpenEBench** version of a bio.tools entry, not the bio.tools
JSON itself. OpenEBench republishes bio.tools in its own schema and splits an entry by
version and by tool type. Example `@id`:
`https://openebench.bsc.es/monitor/tool/biotools:trimal:1.4/cmd/trimal.cgenomics.org`.
The *Upstream origin* column gives the bio.tools field that the OpenEBench field
comes from. OpenEBench does this conversion, not the Observatory.

| Observatory field | Raw field (OpenEBench) | Upstream origin (bio.tools) | Transformation |
|---|---|---|---|
| `name` | `@label` | `biotoolsID` | lowercased |
| `type` | `@type` | `toolType` (one record per type) | OpenEBench type vocabulary |
| `version` | `@version` | `version` | |
| `label` | `name` (falls back to `@label`) | `name` | |
| `description` | `description` | `description` | |
| `webpage` | `web.homepage` | `homepage` | |
| `repository` | `repositories[]` | `link[]` of type *Repository* | `kind` guessed from host |
| `operating_system` | `os[]` | `operatingSystem` | |
| `license` | `license` (string or list) | `license` | a value that is a URL goes to `url`, otherwise to `name` |
| `documentation` | `documentation.doc_links[]` and the other keys of `documentation` | `documentation[]` | `doc_links` → type `general`; any other key becomes the `type` with its value as `url` |
| `input` / `output` | `semantics.inputs[]` / `semantics.outputs[]` (`{datatype, formats[]}`) | `function[].input/output` (EDAM data + formats) | one item per format, with `datatype` nested; EDAM labels looked up |
| `topics` | `semantics.topics[]` (EDAM URIs) | `topic[]` | term and vocabulary filled from EDAM |
| `operations` | `semantics.operations[]` (EDAM URIs) | `function[].operation` | term and vocabulary filled from EDAM |
| `authors` | `credits[]` | `credit[]` | contributor rules (Organization/Person reclassification) |
| `tags` | `tags[]` | as exposed by OpenEBench | |
| `links` | `links[]` | | only links to files survive |
| `test` | — | | always `false` |
| `publication` | `publications[]` (`doi`, `pmid`, `pmcid`, `title`, `journal`, `year`) | `publication[]` | |



### Bioconda recipes (`bioconda_recipes`)

Raw record: a recipe's `meta.yaml`, rendered by `bioconda_utils`, so its structure
is the conda recipe structure (`package`, `source`, `requirements`, `about`, `extra`, …).
The importer adds `name` (= `package.name`) and `@type`. It **infers the type**
from the recipe: Bioconductor packages, or recipes with `test.imports` or with
python/perl/R in both host and run requirements, are `lib`; recipes with
`test.commands`, `test.source_files` or `build.entrypoints` are `cmd`; the default is `cmd`.
A recipe that qualifies for both types gives one record per type.

| Observatory field | Raw field (`meta.yaml`) | Transformation |
|---|---|---|
| `name` | `name` (= `package.name`) | lowercased |
| `type` | `@type` | inferred by the importer (see above) |
| `version` | `package.version` | |
| `label` | `name` | original case |
| `description` | `about.description`, else `about.summary` | |
| `webpage` | `about.home` | |
| `source_code` and `download` | `source.url` of every source (`source` is a mapping or, for multi-source recipes, a list; each `url` is a string or a list of mirrors) | the same URLs go into both fields |
| `repository` | the first of `about.home`, `about.dev_url`, `source.url` that is a GitHub, GitLab or Bitbucket repository URL | normalized to the repository root |
| `license` | `about.license` | as `name` |
| `dependencies` | `requirements.run[]` | strings such as `python >=3.8`; host and build requirements are not used |
| `authors` | `about.maintainers` (maintainer = true), `about.authors` | strings split on `, ` and ` and `; a one-word name is treated as a GitHub username (`url: https://github.com/<name>`) |
| `documentation` | ◆ `https://bioconda.github.io/recipes/<name>/README.html` (added twice, as `installation_instructions` and `general`), plus `about.docs`, or else `about.doc_url`, if it is a valid URL | |
| `operating_system` | ◆ | always `Linux`, `macOS`, `Windows` |
| `test` | ◆ | always `false` |
| `publication` | `extra.identifiers[]` matching `doi:…` or `https://doi.org/…`, and `extra.doi[]` | DOI only |

!!! note "Not mapped on purpose"
    Few recipes have `about.authors` or `about.maintainers`. Bioconda lists its
    maintainers under `extra.recipe-maintainers`, but these are the
    people who maintain the conda package, not the software's authors, so they are
    **not** mapped to `authors`.

### Bioconductor (`bioconductor`)

Raw record: the package's `DESCRIPTION` file parsed into key/value pairs. These list
fields are split on commas: `Depends`, `Imports`, `LinkingTo`, `Suggests`, `Enhances`,
`License`, `biocViews`. `Maintainer` and `Authors@R` are parsed into `{name, email, …}`.
Publications come from the article entries in `inst/CITATION`. `@source_url` is
`https://git.bioconductor.org/packages/<Package>`.

| Observatory field | Raw field (`DESCRIPTION`) | Transformation |
|---|---|---|
| `name` | `Package` | lowercased |
| `type` | ◆ | always `lib` |
| `version` | `Version` | |
| `label` | `Package` | original case |
| `description` | `Description` | |
| `webpage` | `URL` | split on `, `; stray quotes and brackets removed, missing scheme repaired; `TBA` ignored. If there is no usable URL, ◆ the landing page `https://bioconductor.org/packages/<Package>` |
| `repository` | `@source_url`, plus a GitHub repository found in `BugReports` | `git.bioconductor.org/packages/<pkg>` (kind `bioconductor`) and `github.com/<owner>/<repo>` |
| `license` | `License[]` | a URL goes to `url`, anything else to `name` (e.g. `GPL (>= 2)`, `file LICENSE`, later SPDX-mapped) |
| `dependencies` | `Depends[]` + `Imports[]` | strings such as `R (>= 4.0)`; `LinkingTo`, `Suggests`, `Enhances` not used |
| `authors` | `Maintainer` (parsed, `maintainer: true`), then the `Authors@R (parsed)` entries not already listed as maintainers. Packages without `Authors@R` (about 40%) use the plain-text `Author` field instead, as parsed by the importer | emails cleaned; `DECEASED`/`-` and invalid emails dropped; entries without a name skipped |
| `topics` | `biocViews[]` | each term becomes `{vocabulary: "biocViews", term, uri: https://bioconductor.org/packages/release/BiocViews.html#___<term>}`; `Software` (carried by every software package) is skipped |
| `operating_system` | ◆ | always `Linux`, `macOS`, `Windows` |
| `publication` | `publication[]` (from `inst/CITATION`, article entries only: `title`, `journal`, `doi`, `year`, `url`) | |

!!! note "biocViews are not EDAM"
    `topics` mixes vocabularies: bio.tools gives EDAM topics, GitHub gives repository
    topics (empty `vocabulary`), and Bioconductor gives biocViews terms. Use the
    `vocabulary` field to tell them apart.



### Galaxy ToolShed tool wrappers (`toolshed`)

Raw record: one Galaxy **tool XML wrapper**, from a ToolShed repository archive
(`toolshed.g2.bx.psu.edu/repository/download?repository_id=…&changeset_revision=…`),
with macros and `@TOKEN@`s resolved. The repositories to download come from the
`galaxy_metadata` records.

| Observatory field | Raw field (from the XML) | Upstream origin | Transformation |
|---|---|---|---|
| `name` | `id` | `<tool id="…">` | lowercased |
| `type` | ◆ | | always `cmd` |
| `version` | `version` | `<tool version="…">` | |
| `label` | `name` | `<tool name="…">` | |
| `description` | `description` | `<description>` | trimmed |
| `documentation` | `help` | `<help>` text (usually reStructuredText) | `{type: help, url: null, content: <text>}` |
| `test` | `tests` | `true` if the wrapper has `<test>` elements | |
| `repository` | `citation[]` of type `bibtex` | `<citations>` | a GitHub, GitLab or Bitbucket URL found in the `url` or `crossref` of a `@misc` BibTeX entry |
| `operating_system` | ◆ | | always `Linux`, `macOS` |
| `input` / `output` | `input[]` / `output[]` | Galaxy datatypes of `<param type="data" format="…">` / `<data format="…">` | comma-separated values split; a datatype is kept only if it matches an EDAM format label (about 74% of datatype mentions do; `fastq.gz`, `rdata`, `zip`, … do not) |
| `dependencies` | `requirements[]` | `<requirement type="package" version="…">name</requirement>` | `"<name> <version>"`; container requirements skipped |
| `publication` | `citation[]` | `<citation type="doi">` → DOI; `<citation type="bibtex">` → `url`, `title`, `year`, `journal`, `doi`, `pmid` of non-`@misc` entries | |

Not mapped: `command`, `interpreter`, `language`, `code_file`.

### Galaxy ToolShed repository metadata (`galaxy_metadata`)

Raw record: one tool listed in the **latest revision** of a ToolShed repository,
from the ToolShed API (`/api/repositories/<id>/metadata`).

| Observatory field | Raw field | Upstream origin | Transformation |
|---|---|---|---|
| `name` | `id` | tool id | lowercased |
| `type` | ◆ | | always `cmd` |
| `version` | `version` | tool version | |
| `label` | `name` | tool name (`id` if absent) | |
| `dependencies` | `dependencies[]` | keys of the revision's `tool_dependencies` | |

!!! note "Not mapped on purpose"
    The raw record also has `homepage` (the repository's `homepage_url`) and `repository`
    (`remote_repository_url`). These usually point to the **Galaxy wrapper's** repository
    (e.g. `galaxyproject/tools-iuc`), not to the tool's own code, and records are grouped
    by repository URL, so mapping them would merge unrelated tools that share a wrapper
    repository. They are deliberately left out.

### GitHub (`github`)

The GitHub importer does not discover software. It takes the GitHub repository URLs
that other sources already gave (`pretools` → `data.repository.url`) and asks the
Observatory's **github-metadata-api** for each one. That API reads the GitHub GraphQL
API and some files in the repository, and returns a record already shaped like the
Observatory model.

| Observatory field | Raw field | Upstream origin (GitHub) | Transformation |
|---|---|---|---|
| `name` | `name` | repository name | **not** lowercased |
| `type` | — | | always empty |
| `version` | `version[]` | release tag names (latest releases) | |
| `label` | `label[]` | repository name | |
| `description` | `description[]` | the repository "About" text | |
| `webpage` | `webpage[]` | `homepageUrl` (website set in "About") | empty values removed |
| `repository` | `repository[0]` | repository URL | kind `github` |
| `links` | `links[]` | `mirrorUrl` | only links to files survive |
| `download` | `download[]` | | currently always empty |
| `license` | `license[]` | `licenseInfo` (`name`, `url`) detected by GitHub | |
| `authors` | `authors[]` | authors of recent commits on the default branch | `person` → `Person`, `maintainer: false` |
| `topics` | `topics[]` | repository topics | `term` = topic name, `uri` = GitHub topic URL, empty vocabulary |
| `documentation` | `documentation[]` | files found in the repo: README, CONTRIBUTING, INSTALL, … | |
| `dependencies` | `dependencies[]` | dependency manifests (`package.json`, `pyproject.toml`, `DESCRIPTION`, `Cargo.toml`, `go.mod`, …), when extracted | |
| `operating_system` | `os[]` | | always empty |
| `publication` | `publication[]` (`title`, `year`, `doi`, `url`) | journal references found in the README and in `CITATION.cff` | |

!!! note "Not mapped"
    The API also returns `citation`, the raw text of `CITATION.cff`. It is not stored
    on the tool.

### SourceForge (`sourceforge`)

Raw record: fields scraped from the project page `https://sourceforge.net/projects/<slug>`.

| Observatory field | Raw field | Upstream origin (project page) | Transformation |
|---|---|---|---|
| `name` | `@source_url` | project slug (last path segment) | lowercased |
| `label` | ◆ | | same as `name` |
| `version` | — | | empty |
| `type` | — | | empty |
| `description` | `description` | project summary (`itemprop="description"`) | |
| `webpage` | `homepage` | the "Homepage" link | `http://` added when there is no scheme |
| `repository` | `repository` | always `https://sourceforge.net/projects/<slug>` | kind `sourceforge` |
| `download` | ◆ `@source_url` | | the project page |
| `license` | `license[]` | the "License" section | as `name` |
| `operating_system` | `operating_systems[]` | the "Operating System" section | trimmed; values outside the allowed list are dropped |

---

## Exports: Observatory → CFF and maSMP JSON-LD

The FAIRsoft Evaluator exports a tool's metadata as a
[`CITATION.cff`](https://citation-file-format.github.io) 1.2.0 file or as a **maSMP**
JSON-LD document ([schema.org](https://schema.org) `SoftwareApplication`,
[Bioschemas](https://bioschemas.org), [CodeMeta](https://codemeta.github.io),
[maSMP](https://zbmed-semtec.github.io/maSMPs/)). The converters live in
**`observatory-api`**:

| Export | Endpoint | Code |
|---|---|---|
| CFF | `POST /tools/cff` | `app/helpers/makecff.py::create_cff` |
| JSON-LD | `POST /tools/jsonld` | `app/helpers/makejson.py::build_json_ld` |

### Converter input

The converters receive the metadata loaded in the Evaluator, which the user may have
edited, not the stored record:

```
tools.data ──GET /tools──▶ Evaluator (user may edit) ──POST /tools/{cff,jsonld}──▶ converter
```

The Evaluator can also load metadata from a GitHub repository or from an uploaded
JSON/JSON-LD file, in the same format. That format differs from `tools.data` in these
ways:

| `tools.data` | Converter input | Done by |
|---|---|---|
| `operating_system` | `os` | API |
| `source_code` | `src` | API |
| `repository` (`{url, kind}`) | `repository` (URLs) | API |
| `publication` (ids) | publication objects without `abstract` and `citations` | API |
| `version` (list) | `version` (first value) and `other_versions` | front end |
| null `authors[].type` / `.name` / `.email` | `'unknown'` / `'unknown'` / `''` | API |
| `webpage` | near-duplicate URLs removed | API |
| tool `last_updated_at` | `last_updated_at` | API (GET); the front end must send it back |
| — | `registration_not_mandatory` (bool) | front end |

Both exports use `name`, the Observatory identifier, as the title. It is lowercase for
most sources.

---

### CFF export

| CFF key | Observatory field | Rule |
|---|---|---|
| `cff-version`, `message` | — | fixed |
| `title` | `name` | required; without it the export is `""` |
| `authors[]` | `authors[]` | required; without usable authors the export is `""`. See [Authors](#cff-authors) |
| `version` | `version` | first value, as a string |
| `doi` | `doi` | only when the Evaluator input has it (the pipeline model has no `doi`) |
| `abstract` | `description[0]` | |
| `license[]` | `license[]` | SPDX id from the `spdx.org` URL, else the name if it is a valid SPDX id, else the licenses-mapping service; unmapped licenses dropped |
| `keywords[]` | `tags`, `topics[].term`, `operations[].term` | deduplicated |
| `repository-code` | `repository[0]` | |
| `url` | `webpage[0]` | |
| `references[]` | `publication[]` with a title and authors | `{type: article, title, authors, doi, journal, year}`. Authors come from the publication's `authors` string (`"Kauffmann A, Huber W."`) |
| `identifiers[]` | `publication[]` without title or authors | `{type: doi, value, description: "Publication: <title>"}` |

#### CFF authors

- **Persons** are split into `given-names`, `name-particle` and `family-names`. Both
  "Given Family" and "Family, Given" work, as do particles such as "Van de". A
  one-word name (often a user handle) becomes `alias`.
- **Organizations** are authors typed `organization`. They become `name`.
- `email` is kept only when it is valid, and `orcid` (persons only) is normalized to
  `https://orcid.org/…`. If either makes the author invalid, both are dropped and the
  author is kept.
- Authors without a name, or named `unknown`, are dropped.

Each optional key is validated with `cffconvert` and left out if it makes the file
invalid.

#### Not exported

`label`, other webpages and repositories, `download`, `documentation`, affiliations,
`date-released`.

#### Limitations

- About 21% of stored publications have no `authors` (Nov 2026: 31,220 of 39,309 have
  them). Those publications are exported as DOI identifiers only, and are left out when
  they have no DOI either.
- The name split is a heuristic. Names with several family names ("García López") put
  all but the last word in `given-names`.

---

### JSON-LD (maSMP) export

#### Context

```json
{
  "schema":     "https://schema.org/",
  "bs":         "https://bioschemas.org/terms/",
  "bioschemas": "https://bioschemas.org/terms/",
  "edam":       "http://edamontology.org/",
  "codemeta":   "https://w3id.org/codemeta/",
  "rdf":        "https://www.w3.org/1999/02/22-rdf-syntax-ns#",
  "rdfs":       "https://www.w3.org/2000/01/rdf-schema#",
  "maSMP":      "https://discovery.biothings.io/view/maSMP/"
}
```

The root is a `schema:SoftwareApplication`. Empty values (`""`, `[]`, `null`, `false`)
are left out.

#### Mapping

| JSON-LD property | Observatory field | Rule |
|---|---|---|
| `@id` | `name`, `version`, `type` | `https://openebench.bsc.es/bioschemas/tools/observatory:<name>:<version>/<type>` (first values) |
| `schema:name` | `name` | |
| `schema:description` | `description[0]` | |
| `schema:url` | `webpage[]` | |
| `schema:softwareVersion` | `version` | |
| `schema:applicationCategory[]` | `type` | label: `cmd` → `Command-line tool`, `web` → `Web application`, `lib` → `Library`, … (unknown types dropped) |
| `schema:additionalType[]` | `type` | `https://openebench.bsc.es/bioschemas/oebtools#<type>` (known types only) |
| `schema:applicationSubcategory[]` | `topics[]` | EDAM → `edam:topic_XXXX`; other vocabularies → their URI (biocViews `https://bioconductor.org/packages/release/BiocViews.html#___<term>`, GitHub `https://github.com/topics/<topic>`); else the term |
| `schema:featureList[]` | `operations[]` | as topics |
| `schema:operatingSystem` | `os[]` | |
| `schema:license[]` | `license[]` | `{@type: schema:CreativeWork, schema:name, schema:url}` |
| `schema:author[]` | `authors[]` | `{@type, schema:name, schema:email}`: `schema:Organization` if typed `organization`, else `schema:Person` |
| `schema:maintainer[]` | `authors[]` with `maintainer = true` | as authors (Bioconductor `Maintainer`, Bioconda `about.maintainers`) |
| `schema:codeRepository` | `repository[]` | |
| `schema:downloadURL` | `download[]` | |
| `schema:softwareHelp[]` | `documentation[].url` | `{@id: <url>}` |
| `schema:requirements` | `dependencies[]` | |
| `schema:isAccessibleForFree` | `registration_not_mandatory` | only when `true` |
| `schema:dateModified` | `last_updated_at` | ISO 8601; omitted if the front end does not send it |
| `bioschemas:input[]`, `bioschemas:output[]` | `input[]`, `output[]` | `{@type: https://bioschemas.org/FormatParameter, bioschemas:encodingFormat: edam:format_XXXX}` or the term |
| `codemeta:referencePublication[]` | `publication[]` | `{@type: schema:CreativeWork, @id, schema:url: https://doi.org/<doi>, schema:name: <title>}` |
| `codemeta:readme` | `documentation[]` | URL of the first `readme` item |
| `maSMP:userDocumentation[]` | `documentation[]` of type `user`/`general` | `{@type: schema:CreativeWork, @id, schema:name: <type>, schema:url}` |

#### Example

```json
{
  "@type": "schema:SoftwareApplication",
  "@id": "https://openebench.bsc.es/bioschemas/tools/observatory:trimal:1.4/cmd",
  "schema:name": "trimal",
  "schema:description": "Automated alignment trimming.",
  "schema:applicationCategory": ["Command-line tool"],
  "schema:additionalType": ["https://openebench.bsc.es/bioschemas/oebtools#cmd"],
  "schema:applicationSubcategory": ["edam:topic_3293"],
  "schema:featureList": ["edam:operation_2089"],
  "schema:license": [{"@type": "schema:CreativeWork", "schema:name": "GPL-3.0-only",
                      "schema:url": "https://spdx.org/licenses/GPL-3.0-only.html"}],
  "schema:author": [{"@type": "schema:Person", "schema:name": "Salvador Capella", "schema:email": "sc@bsc.es"},
                    {"@type": "schema:Organization", "schema:name": "BSC"}],
  "schema:dateModified": "2026-09-22T10:06:42",
  "bioschemas:input": [{"@type": "https://bioschemas.org/FormatParameter",
                        "bioschemas:encodingFormat": "edam:format_1929"}],
  "codemeta:referencePublication": [{"@type": "schema:CreativeWork",
                                     "@id": "https://doi.org/10.1093/bioinformatics/btp348",
                                     "schema:name": "trimAl: a tool for automated alignment trimming"}],
  "codemeta:readme": "https://github.com/inab/trimal#readme",
  "maSMP:userDocumentation": [{"@type": "schema:CreativeWork", "@id": "http://trimal.cgenomics.org/use",
                               "schema:name": "user"}]
}
```

#### Not exported

`label`, `src`, `links`, `tags`, author ORCIDs and affiliations, and publication PMID,
PMCID, year, journal and authors.

#### Limitations

- Authors with no name are exported as a person named `unknown`; the CFF export drops
  them.
- `schema:name` of user documentation is its type (`user`, `general`), since
  documentation items have no title.
