package dev.sachin.speaking.agents;

/** Retry only malformed structured output, never authentication/provider failures. */
final class AssessmentFormat {
    private AssessmentFormat() {}
    static boolean malformed(Throwable failure) {
        for(var cause=failure;cause!=null;cause=cause.getCause())if(cause instanceof tools.jackson.core.JacksonException)return true;
        return false;
    }
    static final String REPAIR="The previous response could not be parsed as the requested record. Return the complete structured assessment, using only its requested fields and allowed enum values. Evidence paths are JSON Pointer strings, not arrays or objects. Select current paths or linked evidence IDs; do not regenerate observedText, currentText, or quotations. Java attaches those original values.";
}
