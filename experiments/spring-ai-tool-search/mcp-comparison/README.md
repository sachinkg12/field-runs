# Pump lookup through a shared MCP server

Spring AI and LangChain connect to one loopback server using their own MCP clients. The server announces the original 100 tool definitions and runs every lookup in the unchanged Java fixture. Both clients use Streamable HTTP with protocol revision 2026-07-28. The wrappers preserve the same tool names and catalog order and pass the tool's JSON result to the model. Spring AI uses the Java MCP SDK and its tool callback provider. LangChain uses its MCP adapter and the Python MCP SDK.

Each framework uses the same search configuration as in its earlier direct-tool runs. Spring AI uses the experiment's keyword index, and LangChain uses its built-in BM25 keyword search. The benchmark repeats the Building A pump question three times in each framework/model/mode combination. It measures all tools and search with Claude Sonnet 5.5 and GPT-6.1 Sol, with provider caching disabled. Run order alternates which framework goes first. These are repeated model responses and the experiment compares the configurations as implemented.

From the parent experiment directory, prepare Java 21 and a Python 3.12 environment.

```sh
mvn -q test dependency:build-classpath -Dmdep.outputFile=target/classpath.txt
uv venv --python 3.12 .runs/mcp-comparison-deps/venv
uv pip sync --require-hashes --python .runs/mcp-comparison-deps/venv/bin/python mcp-comparison/requirements.txt
.runs/mcp-comparison-deps/venv/bin/python mcp-comparison/run.py --out .runs/mcp-pump-offline-check
```

Offline verification binds only to loopback. It checks the tools and runs scripted model replies with real local MCP calls. The online trial requires an explicit opt-in and a dollar ceiling that includes earlier runs. Supply model credentials through your process environment. Work is recorded in a fresh ignored directory. Raw provider journals can contain provider identifiers. Set `SHARED_MCP_MAX_USD` to your approved total for this shared-server series. The runner includes earlier shared-server journals in that directory. Allocate this series and any separately started Spring pilot their own caps. On a clean checkout, no earlier study is required.

```sh
.runs/mcp-comparison-deps/venv/bin/python mcp-comparison/run.py --live --approved-usd "$SHARED_MCP_MAX_USD" --out .runs/mcp-pump-live-comparison
.runs/mcp-comparison-deps/venv/bin/python mcp-comparison/audit.py .runs/mcp-pump-live-comparison
```

Use `python3 check_recorded.py` from the experiment folder to inspect the released run records without making paid calls. The audit of fresh trials checks request prices and compares server calls with the tool results each agent recorded. A correct answer requires the expected instruction, source and revision, plus calls to inventory and the approved inspection tool in order. Cost includes the paid model requests for failed attempts. The local MCP server has no per-call charge in this test.

The Opus 5.5 follow-up uses the same question, tool ordering, cache-off setting, low effort, and output limit. Add `--opus` to either command and use a fresh directory. The live follow-up needs only the Anthropic key. Run both cohorts to repeat the 36-trial design. Fresh runs can produce different model answers, usage, and charges.
