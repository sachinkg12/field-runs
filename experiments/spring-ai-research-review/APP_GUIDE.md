# Run and extend the research-and-review application

The application turns a research direction and supplied sources into a reviewed conference proposal. A coordinator calls a separate research service through Agent2Agent (A2A), writes a proposal, runs technical and audience reviews in parallel, and applies Java validation rules. Required changes can trigger two automatic revision passes. The current draft and unresolved issues return to a person before approval.

## Start

Build with `python3 reproduce.py verify`, then run `./scripts/run.sh`. Open `http://127.0.0.1:8090`. Demo mode uses prepared responses and needs no provider key. Stop both services with Ctrl+C. Local state stays in the ignored `.studio/` directory.

The UI supports idea selection, proposal inspection, sources and citations, review comments, requested changes and local export. Approval marks the current proposal ready; it does not send or submit it.

## Source layout

- `studio-engine/`: domain records, agent definitions, workflow graph, rules and persistence boundaries.
- `studio-server/`: HTTP API, saved runs and packaged React UI.
- `research-server/`: the separate A2A research service.
- `examples/`: a compiled Kotlin graph example.
- `ui/`: React and TypeScript frontend with a dependency lockfile.
- `scripts/`: build and local integration commands.

## Extend behavior

Use the existing `ProposalRule`, `ReviewerDefinition`, `ResearchAgentFactory`, `ModelProvider`, `RevisionPolicy` and `WorkflowScenario` interfaces at the composition root. Do not add a central switch for every new provider or rule. Keep domain records independent of HTTP and the UI.

## Checks and limits

`python3 reproduce.py http` starts isolated demo services, checks the supported scenarios and stops them. JUnit tests execute the actual Spring AI Agent API. Prepared responses establish software behavior; they do not establish the quality of future model judgment. Citation checks establish that a referenced passage exists, while semantic support and final approval require separate review.

Optional scripts named `live-*` call a provider and can cost money. Use them only with explicit authorization and locally supplied credentials. They are not part of automatic GitHub Actions.
