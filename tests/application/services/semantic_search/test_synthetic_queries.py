from application.services.semantic_search.synthetic_queries import (
    MAX_DESCRIPTION_CHARS,
    MAX_QUERIES,
    MAX_README_CHARS,
    PROMPT_VERSION,
    README_PROMPT_VERSION,
    STATUS_GENERATED,
    STATUS_INSUFFICIENT,
    build_request,
    build_tool_context,
    clean_readme,
    github_repos,
    input_hash,
    is_current,
    parse_queries,
    readme_repos,
    result_from_completion,
    vocabulary,
)


def _edam(*terms):
    return [{"vocabulary": "EDAM", "term": t, "uri": "x"} for t in terms]


class TestBuildToolContext:
    def test_includes_name_type_descriptions_and_edam_terms(self):
        context = build_tool_context(
            {
                "name": "samtools",
                "type": ["cmd", "suite", "cmd"],
                "description": ["Short one.", "A much longer description."],
                "topics": _edam("Sequencing", "Mapping"),
                "operations": _edam("Sorting"),
                "input": _edam("BAM", "SAM"),
                "output": _edam("BAM"),
            }
        )

        assert context == (
            "Name: samtools\n"
            "Type: cmd, suite\n"
            "Description:\nA much longer description.\nShort one.\n"
            "Topics: Mapping, Sequencing\n"
            "Operations: Sorting\n"
            "Input formats: BAM, SAM\n"
            "Output formats: BAM"
        )

    def test_duplicate_descriptions_appear_once(self):
        context = build_tool_context(
            {"name": "x", "description": ["Aligns reads.", "aligns reads.", " "]}
        )
        assert context.count("ligns reads") == 1

    def test_descriptions_are_capped(self):
        context = build_tool_context({"name": "x", "description": ["a" * 5000]})
        assert context.count("a") <= MAX_DESCRIPTION_CHARS + 1

    def test_falls_back_to_help_documentation(self):
        context = build_tool_context(
            {
                "name": "x",
                "description": [],
                "documentation": [
                    {"type": "manual", "content": "ignored"},
                    {"type": "help", "content": "Trims adapters from reads."},
                ],
            }
        )
        assert "Trims adapters from reads." in context
        assert "ignored" not in context

    def test_edam_terms_alone_are_enough(self):
        assert build_tool_context({"name": "x", "topics": _edam("Proteomics")})

    def test_a_name_alone_is_not_enough(self):
        assert build_tool_context({"name": "x", "type": ["cmd"]}) is None

    def test_order_of_list_fields_does_not_change_the_context(self):
        a = {"name": "x", "description": ["one", "two"], "topics": _edam("A", "B")}
        b = {"name": "x", "description": ["two", "one"], "topics": _edam("B", "A")}
        assert build_tool_context(a) == build_tool_context(b)


class TestBuildRequest:
    def test_hash_tracks_the_context_not_the_rest_of_the_record(self):
        tool = {"_id": "t1", "data": {"name": "x", "description": ["Aligns reads."]}}
        churned = {
            "_id": "t1",
            "data": {**tool["data"], "version": ["2.0"], "download": ["http://d"]},
        }
        changed = {"_id": "t1", "data": {"name": "x", "description": ["Sorts BAM."]}}

        assert build_request(tool).input_hash == build_request(churned).input_hash
        assert build_request(tool).input_hash != build_request(changed).input_hash

    def test_names_include_labels(self):
        request = build_request(
            {"_id": 1, "data": {"name": "samtools", "label": ["SAMtools"]}}
        )
        assert request.tool_id == "1"
        assert request.names == ["SAMtools", "samtools"]

    def test_is_current_needs_same_hash_and_prompt_version(self):
        request = build_request(
            {"_id": "t", "data": {"name": "x", "description": ["d"]}}
        )
        stored = {"input_hash": request.input_hash, "prompt_version": "1"}

        assert is_current(request, stored)
        assert not is_current(request, None)
        assert not is_current(request, {**stored, "input_hash": input_hash("other")})
        assert not is_current(request, {**stored, "prompt_version": "0"})


class TestReadme:
    tool = {"_id": "t", "data": {"name": "x", "description": ["Aligns reads."]}}
    readme = "# x\n\nAligns long nanopore reads to a reference genome."

    def test_v1_ignores_the_readme(self):
        request = build_request(self.tool, readme=self.readme)
        assert request.prompt_version == PROMPT_VERSION
        assert request == build_request(self.tool)

    def test_v2_appends_the_readme_and_mentions_it_in_the_prompt(self):
        request = build_request(
            self.tool, readme=self.readme, prompt_version=README_PROMPT_VERSION
        )
        assert request.prompt_version == README_PROMPT_VERSION
        assert request.context.endswith(
            "README (excerpt):\nx\n\nAligns long nanopore reads to a reference genome."
        )
        prompt = request.messages()[0]["content"]
        assert "README" in prompt
        assert "example datasets" in prompt and "mostly 4-10" in prompt
        assert "README" not in build_request(self.tool).messages()[0]["content"]

    def test_the_readme_is_part_of_the_hash(self):
        v2 = README_PROMPT_VERSION
        assert (
            build_request(self.tool, readme=self.readme, prompt_version=v2).input_hash
            != build_request(self.tool, readme="Other.", prompt_version=v2).input_hash
        )
        # No README: same context as v1, so only the prompt version tells them apart.
        assert (
            build_request(self.tool, prompt_version=v2).input_hash
            == build_request(self.tool).input_hash
        )

    def test_a_readme_alone_is_enough(self):
        assert build_tool_context({"name": "x"}, readme="Aligns reads.")

    def test_unknown_prompt_version(self):
        try:
            build_request(self.tool, prompt_version="99")
        except ValueError:
            return
        raise AssertionError("expected ValueError")

    def test_clean_readme_keeps_prose_and_drops_boilerplate(self):
        cleaned = clean_readme(
            "<!-- hidden -->\n"
            "# Tool [![CI](https://b/badge.svg)](https://ci)\n\n"
            "Calls [variants](https://docs) in <b>tumour</b> samples.\n\n"
            "```bash\npip install tool\n```\n\n"
            "## Installation\nRun pip.\n### From source\nmake\n\n"
            "## Supported formats\nVCF and BAM.\n\n"
            "## Benchmarks\n| tool | 3.2x |\n\n"
            "## Running the tests\npytest\n\n"
            "License\n-------\nMIT\n\n"
            "[ref]: https://example.org\n"
        )
        assert cleaned == (
            "Tool\n\nCalls variants in tumour samples.\n\n"
            "Supported formats\nVCF and BAM."
        )

    def test_clean_readme_rst(self):
        cleaned = clean_readme(
            "Tool\n====\n\n|badge|\n\nWraps `htslib <https://h>`_ and samtools_.\n\n"
            ".. _samtools: https://s\n"
            "..  image:: https://b.svg\n   :target: https://c\n\n"
            "Example::\n\n   tool run\n\nDone.\n"
        )
        assert cleaned == "Tool\n\nWraps htslib and samtools.\n\nExample:\nDone."

    def test_clean_readme_is_capped_at_a_line_boundary(self):
        cleaned = clean_readme("\n".join(["word " * 20] * 100))
        assert len(cleaned) <= MAX_README_CHARS
        assert cleaned.endswith("word")

    def test_clean_readme_of_nothing(self):
        assert clean_readme(None) is None
        assert clean_readme("![logo](x.png)\n## License\nMIT") is None


class TestReadmeRepos:
    def _tool(self, tool_id, *urls):
        return {"_id": tool_id, "data": {"repository": [{"url": u} for u in urls]}}

    def test_github_repos_are_normalized(self):
        tool = self._tool(
            "t",
            "https://github.com/Owner/Repo.git",
            "git@github.com:owner/repo",
            "https://gitlab.com/owner/other",
        )
        assert github_repos(tool) == {("owner", "repo")}

    def test_webpage_is_a_fallback_for_the_repository(self):
        homepage = {"_id": "t", "data": {"webpage": ["https://github.com/a/tool/"]}}
        assert github_repos(homepage) == {("a", "tool")}
        both = self._tool("t", "https://github.com/a/tool")
        both["data"]["webpage"] = ["https://github.com/a/tool-docs"]
        assert github_repos(both) == {("a", "tool")}
        org_page = {"_id": "t", "data": {"webpage": ["https://github.com/qiime2"]}}
        assert github_repos(org_page) == set()

    def test_a_webpage_repository_counts_as_shared(self):
        tools = [
            self._tool("own", "https://github.com/a/own"),
            {"_id": "other", "data": {"webpage": ["https://github.com/a/own"]}},
        ]
        assert readme_repos(tools) == {}

    def test_only_a_sole_unshared_repository_counts(self):
        tools = [
            self._tool("own", "https://github.com/a/own"),
            self._tool("hub1", "https://github.com/ucsc/kent"),
            self._tool("hub2", "https://github.com/ucsc/kent/tree/master/src"),
            self._tool("two", "https://github.com/a/x", "https://github.com/a/y"),
            self._tool("none", "https://example.org"),
            {"_id": "empty", "data": {}},
        ]
        assert readme_repos(tools) == {"own": ("a", "own")}


class TestNameFilterVocabulary:
    def _tools(self, text, n):
        return [{"description": [text]} for _ in range(n)]

    def test_vocabulary_is_words_in_enough_descriptions(self):
        tools = self._tools("Prioritize cancer driver genes.", 3) + self._tools(
            "BRINDA adjusts biomarkers.", 1
        )
        vocab = vocabulary(tools, min_df=3)
        assert {"driver", "cancer", "genes"} <= vocab
        assert "brinda" not in vocab

    def test_a_name_made_of_vocabulary_does_not_filter(self):
        tool = {
            "_id": "t",
            "data": {
                "name": "driver",
                "label": ["driveR", "word_cloud", "BRINDA"],
                "description": ["d"],
            },
        }
        request = build_request(tool, vocab=frozenset({"driver", "word", "cloud"}))
        assert request.names == ["BRINDA"]
        answer = (
            '{"queries": ["prioritize cancer driver genes from somatic data", '
            '"draw a word cloud from text", "BRINDA inflammation adjustment method"]}'
        )
        assert parse_queries(answer, request.names) == [
            "prioritize cancer driver genes from somatic data",
            "draw a word cloud from text",
        ]

    def test_without_a_vocabulary_every_name_filters(self):
        tool = {"_id": "t", "data": {"name": "driver", "description": ["d"]}}
        assert build_request(tool).names == ["driver"]


class TestParseQueries:
    def test_plain_json(self):
        raw = '{"queries": ["sort aligned reads by coordinate", "index BAM files quickly"]}'
        assert parse_queries(raw, []) == [
            "sort aligned reads by coordinate",
            "index BAM files quickly",
        ]

    def test_code_fences_think_blocks_and_chatter_are_tolerated(self):
        raw = (
            "<think>The user wants {queries}...</think>\nSure! Here they are:\n"
            '```json\n{"queries": ["convert SAM to BAM format"]}\n```'
        )
        assert parse_queries(raw, []) == ["convert SAM to BAM format"]

    def test_a_bare_list_is_accepted(self):
        assert parse_queries('["call variants from aligned reads"]', []) == [
            "call variants from aligned reads"
        ]

    def test_unparseable_is_none(self):
        assert parse_queries("", []) is None
        assert parse_queries("I cannot help with that.", []) is None
        assert parse_queries('{"queries": "not a list"}', []) is None

    def test_an_empty_list_is_a_valid_answer(self):
        assert parse_queries('{"queries": []}', []) == []

    def test_filters(self):
        raw = """{"queries": [
            "BAM",
            "sort reads with SAMtools quickly",
            "samtools-like sorting of alignments",
            "remove PCR duplicates from alignments",
            "Remove PCR duplicates from alignments.",
            "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen",
            42
        ]}"""
        assert parse_queries(raw, ["samtools"]) == [
            "remove PCR duplicates from alignments"
        ]

    def test_short_names_do_not_filter_ordinary_words(self):
        # A two-letter name would otherwise match inside every query.
        assert parse_queries('["align paired reads to genome"]', ["al"]) == [
            "align paired reads to genome"
        ]

    def test_at_most_max_queries(self):
        many = [f"query number {i} about genomes" for i in range(10)]
        assert len(parse_queries(str(many).replace("'", '"'), [])) == MAX_QUERIES


class TestResultFromCompletion:
    request = build_request({"_id": "t", "data": {"name": "x", "description": ["d"]}})

    def test_generated(self):
        result = result_from_completion(
            self.request, '{"queries": ["detect copy number variants in tumours"]}'
        )
        assert result.status == STATUS_GENERATED
        assert result.queries == ["detect copy number variants in tumours"]

    def test_empty_answer_is_insufficient(self):
        result = result_from_completion(self.request, '{"queries": []}')
        assert result.status == STATUS_INSUFFICIENT
        assert result.queries == []

    def test_garbage_is_a_failure(self):
        assert result_from_completion(self.request, "oops") is None
