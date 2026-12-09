package dev.sachin.speaking.model;

import java.util.*;
import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.agents.EvidenceLookup;
import dev.sachin.speaking.support.Json;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.prompt.Prompt;

public final class ProposalReply implements DemoReply {
    private final boolean injectUnsupportedClaim;
    public ProposalReply(boolean injectUnsupportedClaim) { this.injectUnsupportedClaim = injectUnsupportedClaim; }
    @Override public String role() { return "writer"; }
    @Override public AssistantMessage reply(Prompt prompt) {
        var report = DemoChatModel.input(prompt, ResearchReport.class);
        if (!DemoChatModel.toolReturned(prompt)) return DemoChatModel.tool("lookup_evidence",
            new EvidenceLookup.Question("Which supplied findings can support this proposal?", report.findings()));
        var brief = report.request().brief();
        boolean inject = injectUnsupportedClaim && report.request().revision() == 0;
        List<Claim> claims = new ArrayList<>();
        for (var finding : report.findings()) claims.add(new Claim("claim-" + finding.id(), finding.statement(), List.of(finding.id())));
        if (inject) claims.add(new Claim("claim-unsupported", "Multiple agents guarantee that every technical claim is correct.", List.of()));
        String abstractText = "A technical proposal can sound convincing while making claims its sources do not support. "
            + "This session uses “" + brief.topic() + "” as a practical example for " + brief.audience() + ". "
            + "We follow supplied documents through research, drafting, critical review, and a bounded revision loop. "
            + "The demonstration connects each technical claim to its supporting passage, separates ordinary Java checks from model judgments, "
            + "and pauses for human approval. Participants will see where the workflow helps, where evidence is insufficient, "
            + "and what additional calls and recovery steps cost. "
            + (inject ? "Multiple agents guarantee that every technical claim is correct. " : "The checks provide evidence for review; they do not prove factual correctness. ")
            + "The accompanying project includes repeatable offline fixtures and a separately configured live model mode.";
        int total = brief.durationMinutes();
        int first = Math.max(1, total / 5), middle = Math.max(1, total / 3);
        int third = Math.max(1, total / 3), last = total - first - middle - third;
        var proposal = new TalkProposal(report, brief.topic() + ": From Sources to a Reviewed Proposal", abstractText,
            List.of("Compose typed agents around a concrete research task", "Inspect evidence and distinguish checks from judgments", "Recover a workflow and approve its final draft"),
            List.of(new OutlineSection("The claim that slipped through", first, "Introduce the source packet and its limits."),
                new OutlineSection("Build the agent workflow", middle, "Research, draft, and review with explicit inputs and outputs."),
                new OutlineSection("Challenge, revise, and recover", third, "Inspect a failed check and resume from a checkpoint."),
                new OutlineSection("Tradeoffs and questions", Math.max(0, last), "Review observed behavior and unresolved limitations.")), claims);
        return new AssistantMessage(Json.write(new ProposalContent(proposal.title(), proposal.abstractText(),
            proposal.learningObjectives(), proposal.outline(), proposal.claims())));
    }
}
