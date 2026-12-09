package dev.sachin.speaking.agents;

import java.util.*;
import java.util.regex.Pattern;
import java.util.stream.Collectors;
import dev.sachin.speaking.domain.StudioTypes.*;

/** Restore original source text when a model changed only a quotation's whitespace. */
public final class SourcePassages {
    private SourcePassages() {}
    public static List<Finding> restoreOriginalText(ResearchRequest request, List<Finding> findings) {
        var sources=request.brief().sources().stream().collect(Collectors.toMap(SourceDocument::id, SourceDocument::text));
        return findings.stream().map(finding -> {
            var source=sources.get(finding.sourceId()); var passage=finding.passage();
            if (source==null || passage==null || passage.isBlank() || source.contains(passage)) return finding;
            var whitespace=Pattern.compile("\\s+",Pattern.UNICODE_CHARACTER_CLASS);
            var quotedWords=Arrays.stream(whitespace.split(passage.strip())).map(Pattern::quote).collect(Collectors.joining("\\s+"));
            var match=Pattern.compile(quotedWords,Pattern.UNICODE_CHARACTER_CLASS).matcher(source);
            if (!match.find()) return finding; // Word, punctuation or case changes remain invalid.
            return new Finding(finding.id(),finding.statement(),finding.sourceId(),source.substring(match.start(),match.end()),finding.limitation());
        }).toList();
    }
}
