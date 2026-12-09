package dev.sachin.speaking.validation;

import java.util.List;
import dev.sachin.speaking.domain.StudioTypes.*;

/** Add a rule by registration; the workflow never branches over rule implementations. */
@FunctionalInterface
public interface ProposalRule {
    List<ReviewIssue> check(TalkProposal proposal);
}
