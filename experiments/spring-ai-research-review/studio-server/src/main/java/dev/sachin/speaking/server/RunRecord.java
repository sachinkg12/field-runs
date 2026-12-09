package dev.sachin.speaking.server;

import java.util.*;
import dev.sachin.speaking.domain.StudioTypes.*;

public record RunRecord(String id, String sessionId, String scenarioId, String mode, String createdAt,
                        String status, String error, ResearchRequest request, ProposalPackage result,
                        ProposalPackage pendingApproval, List<TalkProposal> drafts, List<ReviewBundle> reviews,
                        List<RecordedEvent> events, int modelCalls, Long inputTokens, Long outputTokens) {
    public record RecordedEvent(long sequence, String type, String path, String message, Object data, String time) {}
    public RunRecord state(String status, String error, ProposalPackage result, ProposalPackage pending) {
        return new RunRecord(id, sessionId, scenarioId, mode, createdAt, status, error, request, result, pending,
            drafts, reviews, events, modelCalls, inputTokens, outputTokens);
    }
}
