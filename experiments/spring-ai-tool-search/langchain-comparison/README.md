# LangChain with direct tool callbacks

This earlier comparison connects the LangChain agent to the same simulated tools through Java callbacks. In the shared server comparison, the LangChain and Spring AI clients use MCP for those calls.

From the experiment directory, build the Java classpath and install the pinned Python 3.12 dependencies:

```sh
mvn -q test dependency:build-classpath -Dmdep.outputFile=target/classpath.txt
uv venv --python 3.12 .runs/direct-callback-deps/venv
uv pip sync --require-hashes --python .runs/direct-callback-deps/venv/bin/python langchain-comparison/requirements.txt
.runs/direct-callback-deps/venv/bin/python langchain-comparison/offline_checks.py
```

The offline check exercises prepared responses with both provider adapters. It checks that calls use an offered tool and that a zero spending cap blocks a request before it reaches the transport. The original direct-callback audit in `compare.py` reads historical raw journals and frozen sources. To run a new comparison from a clean checkout, follow the [shared server instructions](../mcp-comparison/README.md).
