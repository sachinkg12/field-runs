# Comparing tool selection policies in Spring AI

A maintenance assistant must use the procedure for the equipment revision installed at a site. This experiment checks when an assistant should receive all tool definitions, get a refreshed keyword shortlist, or search for tools itself.

## Recorded comparison

Spring AI and LangChain each connected to the same local Model Context Protocol (MCP) server. The server exposed 100 tools for a fictional maintenance system. The same pump question ran with three models, in two modes: all tool definitions and tool search. Each client, model, and mode combination had three trials. Caching was off. A correct answer had to match the expected instruction, source, and revision and use the required tools in order. The check allows a Markdown code fence around the JSON answer.

| Setup | Correct answers | Estimated model charges |
| --- | ---: | ---: |
| Send all 100 definitions | 18 of 18 | $1.68 |
| Search the same catalog | 6 of 18 | $0.51 |

Run `python3 check_recorded.py` to recalculate the unrounded costs and grades from the [36 run records](results/shared-server/runs.json). The [archive example](results/shared-server/archived-answer.json) includes the queries, application tools in the next model request, tool results, and the answer. The recorded check needs Python 3.10 or newer and no credentials. This comparison covers one maintenance question with fictional data.

See the [shared server instructions](mcp-comparison/README.md) to run the two clients, and the [ranking replay](semantic-replay/README.md) to check which tools appear in the shortlist for the saved queries. The [Spring AI index replay](index-replay/README.md) includes the Regex, Lucene, vector, and local decision index outputs.

## Run locally

Use Java 21, Maven 3.9+ and Python 3. Maven resolves the pinned dependencies on the first build.

```sh
python3 reproduce.py verify
python3 reproduce.py schedule --out target/schedule.json
python3 reproduce.py rehearse --out target/prepared.json
```

The schedule covers 126 task runs. The rehearsal sends prepared responses through the same Spring AI Anthropic client, advisors, local callbacks, and scoring code used by the live runner. It reads fixture data and inspects the JSON built for each model request. Figures such as simulated request counts describe the scripted examples. Answer quality, timing and prices for actual generations need a live run.

## Comparison

- **All tools.** Every definition in the assigned catalog goes to the model.
- **Keyword shortlist.** The application selects up to five tools and refreshes after successful tool results. It reuses the initial question and four fields from the result when present, equipment family, asset ID, revision, and procedure type. Case-insensitive token overlap gives three points for a match in the tool name and one for a match only in the description. Ties follow tool name. Previously exposed tools remain available.
- **Spring AI tool search.** Spring's Tool Search advisor exposes a search tool first. The model can request up to five definitions per lookup using the same lexical ranking. Definitions accumulate during the task.

The large catalog contains the same 30 tools plus 35 plausible alternatives and 35 unrelated facility tools. Each tool reads fictional local data. Two tasks are direct lookups, two specify similar equipment assemblies, and two require an inventory lookup before a manual lookup. The final answer must match the instruction, source and revision, and the required tools must have returned supporting evidence in order. The code labels an omitted tool, a wrong call or revision, a skipped prerequisite, and an unsupported answer. Empty or unsuccessful cases remain in the results.

The cache-off schedule assigns six tasks to each of three methods at 30 and 100 tools, with three repeats. Every method occupies every sequence position once for each task and size. The cache-on schedule uses one direct and one chained task at 100 tools in three independent pairs per method. The first task starts cold and the second can reuse a matching prefix. The pair order is shared by all methods in each batch, with two batches in one order and one in the other.

## Live measurement

Use the verified `claude-sonnet-5-5` API model and an explicit allowance. Add `ANTHROPIC_API_KEY` to the environment through your secret store. Put the run in an ignored `.runs/` subdirectory. Set `CLAUDE_PILOT_MAX_USD` to the approved dollar limit for this Claude journal.

```sh
python3 reproduce.py live --phase initial --approved-usd "$CLAUDE_PILOT_MAX_USD" --out .runs/study
python3 review.py .runs/study/live.ndjson
```

The initial phase schedules 36 tasks. After inspection, the `repeat` phase schedules 72 more and `cache` schedules 18. The allowance is cumulative for phases in the same directory. Each new journal has its own cap. The journal holds a reservation before each request and reconciles it from reported usage. An interrupted request with unknown usage keeps its reservation and stops the study until the record is reconciled. A request can be authorized only when the remaining allowance covers the published model context limit and the output cap, priced as fresh input or cache writes under the selected policy. This headroom is returned after settlement. These limits estimate standard API charges and exclude infrastructure, discounts, and taxes.

The journal records exact tool definitions, prompt bodies, provider JSON responses, calls, grades and estimated costs. It omits authentication headers. A source hash list prevents continuing the study with different inputs or implementation. Release or publication of any result bundle requires a separate review.

## OpenAI comparison

Run the same initial 36 tasks with the OpenAI Responses API using the `gpt-6.1-sol` model. The application uses the same questions, local tools, keyword ranking, advisors, and scoring. In the cache-off phases it uses explicit mode without cache points and checks that provider-reported reads and writes are zero. In the cache-on phase it places a cache point after the stable developer instructions and uses the provider's 30-minute retention. Claude marks the corresponding system instructions and uses five-minute retention. Set `OPENAI_PILOT_MAX_USD` to a separate approved amount for the OpenAI journal before running it. When both pilots draw from one budget, subtract the amount already used before allocating the next cap. The first Claude phase retains its own frozen producing source.

```sh
python3 reproduce.py live --provider openai --phase initial --approved-usd "$OPENAI_PILOT_MAX_USD" --out .runs/study-openai
python3 review.py .runs/study-openai/live.ndjson
```

Set `OPENAI_API_KEY` through your secret store before using that command. [GPT-6.1 Sol API model and rates](https://developers.openai.com/api/docs/models/gpt-6.1-sol).

Spring AI is pinned to 2.1.0. Each model request allows up to 768 output tokens and each task up to 12 model requests. The publisher's rates for Sonnet 5.5 are recorded in `Provider.java` and checked offline by `review.py`. Sources: [Spring AI tool search](https://docs.spring.io/spring-ai/reference/api/tools/tool-search-tool.html), [Claude Sonnet 5.5](https://platform.claude.com/docs/en/models/sonnet-5-5/overview), [Claude prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching).
