package dev.sachin.speaking.domain;

import java.util.List;
import dev.sachin.speaking.domain.StudioTypes.*;

/** Authored sample notes, not verbatim quotations or measured experiment results. */
public final class SampleSources {
    private SampleSources() {}
    public static List<SourceDocument> documents() {
        return List.of(
            new SourceDocument("spring-agent", "Spring AI Agent — sample notes", "https://spring.io/blog/2026/12/03/spring-ai-agent-announcement/",
                "Spring AI Agent provides typed input and output contracts and graph-based agent composition. A graph can combine model calls, tools, ordinary Java checks, and human approval steps.\n\nThese are authored demonstration notes. Consult the linked original documentation before using them in a real proposal."),
            new SourceDocument("a2a", "Remote agent collaboration — sample notes", "https://github.com/spring-projects-experimental/spring-ai-agent",
                "The A2A client can call a remote agent, and the A2A server adapter exposes a local agent to other applications. Local subagents can collaborate without using a network protocol.\n\nA remote service introduces network failures and separate deployment responsibilities."),
            new SourceDocument("recovery", "Recovery and review — sample notes", "https://github.com/spring-projects-experimental/spring-ai-agent/blob/v0.8.0/DESIGN.md",
                "Persistent checkpoints allow an interrupted run to resume after a restart. A parallel node may execute again as a whole during recovery. Human review remains necessary because model-generated judgments can be wrong.\n\nA source-reference check establishes that a passage exists, not that it supports every claim made about it.")
        );
    }
    public static Brief brief() { return new Brief("Building agents with Spring AI", "Java and Spring developers", 20, 250, documents()); }
}
