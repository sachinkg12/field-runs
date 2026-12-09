# Research and review with Spring AI Agent

A complete Java and React application for researching, drafting, reviewing and revising a conference proposal.

## Practical question

How can an application research a talk proposal, write it, review it in parallel, revise required issues and retain human control over approval?

The complete application includes two Java services, a React UI, fictional demo sources and tests using the actual Spring AI Agent API. Research, drafting, technical review, audience review and final approval are separate steps. Approval prepares a local export; it does not send or submit anything.

## Setup

- Java 21 and Maven 3.9+
- Node.js 22.12+ and npm
- Python 3

Spring Boot 4.2.0, Spring AI 2.1.0 and Spring AI Agent 0.8.0 are pinned in `pom.xml`. The UI's resolved dependencies and integrity hashes are in `ui/package-lock.json`. Spring AI Agent is experimental.

## Build and verify

From this folder:

```bash
python3 reproduce.py verify
python3 reproduce.py http
```

The build installs the locked UI dependencies, builds the frontend, runs the Python and JUnit checks, and packages both Java services. It writes `.runs/verify.json` with counts from the actual JUnit XML files. A failing build or test fails the command.

The HTTP command starts its own services on available loopback ports with isolated state. It runs the demo scenarios, including remote research over Agent2Agent (A2A), approval and cancellation, and then stops only its own processes. Results go to `.runs/http.json`. It strips model keys from the subprocess environment and forces demo mode.

Prepared responses check the software's behavior; they do not measure live model quality, research truthfulness or production performance. Exact timestamps, IDs, ports and elapsed times vary.

## Open the application

After building:

```bash
./scripts/run.sh
```

Open `http://127.0.0.1:8090`. Demo mode needs no provider key. Stop with Ctrl+C. The [complete application guide](APP_GUIDE.md) explains workflows, extension points and optional live checks. Live checks use a model provider and can cost money; they are not run by the default commands or GitHub Actions.

## Recorded evidence

```bash
python3 reproduce.py recorded
```

`results/reference/` contains the reviewed local build and HTTP verification records. These are software checks with prepared responses, not raw hosted-model conversations. The command parses the included records; `verify` and `http` execute the software again.

## Layout and changes

`studio-engine/` holds domain records, agents and rules. `studio-server/` hosts the API and packaged UI. `research-server/` exposes the research agent over A2A. `examples/` contains a compiled Kotlin graph example; `ui/` is the frontend. `docs/` includes architecture and verification notes.

The imported application remains separate from its original development repository. The build script supports the default macOS Bash. Generated state, credentials and build outputs are ignored. GitHub Actions runs the provider-free build and HTTP checks; current outcomes are recorded in the repository verification record.

Original code uses the MIT license in `LICENSE`. Third-party dependencies retain their licenses; historical generated output is not relabeled as MIT code.
