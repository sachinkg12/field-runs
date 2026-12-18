# Handling missing evidence in tool search

A fictional maintenance assistant has to find the inspection instruction for the circulation pump installed in Building A. This offline experiment compares three ways of searching the same catalog of 24 local tools. Every run gets the same question. The cases change what the inventory, work-order system, installation record, approval register, and documents contain.

Run with Python 3.10 or newer. There are no external Python dependencies.

```sh
python3 reproduce.py --verify
python3 -m unittest -v
python3 reproduce.py --output offline-rebuilt.json
```

The last command writes the complete trace of every search, the tools it exposed, the tool responses, and the resulting decision. The saved reference is [results/offline.json](results/offline.json).

## What changes between runs

Each lookup starts with the same query and searches the full catalog. Each page contains at most five tool definitions. The comparison changes how the application searches a second time if it did not establish the fact it needed.

| Mode | Second search |
|---|---|
| Ordinary, next page | Use the same query and read the next five results. |
| Ordinary, refine query | For manual lookups, build a smaller keyword query using the equipment family returned by inventory and the inspection intent in the request. Other lookups use the next page. |
| Evidence scoped | Keep the query and search only tools declaring the needed capability and, when known, a compatible equipment family. |

There is also a four-page ordinary control that keeps the original query and lets the same search continue farther into the catalog.

The three main modes use the same rules for asking, deferring, and accepting evidence. The workflow reads from one designated source for each of inventory, work assignments, installed configuration, and document approval. It confirms the document and its publisher against the approval record before returning an instruction. When the revision is unknown, it can return an instruction that is identical in the verified documents for every revision in a complete list from the configuration record.

## What the run establishes

The 13 cases are controlled fixtures. The application uses deterministic code and reads records only through tools returned by search. It never receives a case identifier or the answer key. The separate runner grades outcomes after the workflow returns. The tool catalog declares the role and source of each tool. Such declarations would have to come from a trusted application configuration in a real deployment.

Both refining the query and scoping the catalog verified 4 answers, asked 4 needed questions, and made 5 correct deferrals. Each used 54 searches and 45 tool calls. Paging through the same query with a two-page cap verified no answers and used 54 searches and 37 tool calls. It reached the correct reason in four of the five deferral cases. The four-page control matched the refined and scoped outcomes with 65 searches and 45 tool calls.

The comparison tests scripted software behavior with a fixed question and fictional data. It measures neither model behavior nor API costs. The grading can distinguish an approved document that the document source could not provide from a search that never exposed the designated source. It cannot judge the authority of an arbitrary external source or discover conflicts in sources the workflow did not read.

## Kubernetes and GitHub examples

```sh
python3 transfer.py --verify
python3 transfer.py --output transfer-rebuilt.json
```

The two workflows share a catalog of 28 fictional read-only tools. They use fixed local responses based on the [Kubernetes version skew policy](https://kubernetes.io/releases/version-skew-policy/) and [GitHub's documentation on code owners](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners). Within each pair, both modes get the same question and snapshot. Both start each lookup with the same search, can try a second search, and have the same limits of five definitions per search, six searches per run, and six tool calls per run. On a retry, ordinary search can revise its keywords. Scoped search keeps those initial words and restricts the tools by capability and product. Both use the same source checks. The runner reads the independently authored expected outcomes only after execution and replays each trace against the requested snapshots.

| Workflow | Cases per mode | Verified answers | Correct deferrals | Searches | Tool calls | Tool definitions returned, ordinary / scoped |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Kubernetes | 6 | 2 | 4 | 22 | 14 | 110 / 78 |
| GitHub | 7 | 4 | 3 | 21 | 19 | 105 / 97 |

The definition count includes repeated definitions on separate search pages. This measures search output size in entries, rather than model tokens or cost.

The two modes tied on all 13 paired cases. In Kubernetes, the first broad search for component versions surfaced a cluster version summary and node versions but omitted the individual API server snapshot tool. Both retries found it. The assistant checked every server in the roster before evaluating the kubelet version. It deferred when the roster, the per-server data, or the upstream policy could not be verified. The result concerns the captured upstream version-skew rule for Kubernetes 1.25 and newer, not overall upgrade readiness.

In GitHub, the successful cases found the needed tools on the first search. Both modes used the changed files from the captured pull request and the ownership file from its base commit. They did not substitute the default branch when base evidence was missing. The helper implements the fixture's limited pattern syntax (global rules and rooted directory or file rules), location precedence, and the last applicable rule. It reports code owners for files, not required approvals, write permissions, or notifications.

See [the recorded results and traces](results/transfer-offline.json) for the outcomes and the exact query, tool exposure, and tool response at each step.
