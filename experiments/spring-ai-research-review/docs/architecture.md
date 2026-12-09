# Architecture

The application separates domain records, model calls, workflow rules, HTTP transport and the frontend. The engine uses typed Spring AI Agent inputs and outputs. Two Spring Boot applications share the engine; A2A connects remote research to the coordinator. React is built separately and packaged into the proposal server.

## Workflow

Research produces an evidence packet. The writer creates a draft from it. Technical and audience reviewers evaluate the current draft in parallel, while Java rules validate references and required fields. The graph combines findings, reassesses required comments and chooses revision or human review. Automatic revision is bounded at two passes. Outstanding required changes block approval.

## Ownership and persistence

A comment retains its identity, owner, requested change and resolution history. Checkpoints and run snapshots support recovery. The server checks the current revision when applying approval or continuation. A focused edit overlays only the selected fields and preserves frozen claims and citations; a whole-proposal continuation permits broader revision.

## Boundaries

Provider schemas validate output shape. Java checks exact fields and passages. A model and a person must still judge whether evidence supports a claim. Prepared responses exercise the graph and protocols without claiming live model quality. This is a local single-user demonstration, not an authenticated multi-tenant service.

Extend the existing rule, provider, reviewer and scenario interfaces rather than adding case-specific branches to stable shared code.
