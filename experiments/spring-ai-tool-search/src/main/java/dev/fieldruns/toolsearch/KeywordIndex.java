package dev.fieldruns.toolsearch;

import java.util.*;
import java.util.regex.Pattern;
import org.springframework.ai.tool.toolsearch.ToolIndex;
import org.springframework.ai.tool.toolsearch.ToolReference;
import org.springframework.ai.tool.toolsearch.ToolSearchRequest;
import org.springframework.ai.tool.toolsearch.ToolSearchResponse;

/** Shared lexical ranking. The two modes differ in who decides what to search and when. */
final class KeywordIndex implements ToolIndex {
    static final int LIMIT = 5;
    static final List<String> FACTS = List.of("equipmentFamily", "assetId", "revision", "procedureType");
    private static final Pattern WORD = Pattern.compile("[a-z0-9]+");
    private static final Set<String> COMMON = Set.of("a", "an", "and", "by", "for", "from", "in", "is",
            "of", "on", "or", "the", "to", "what", "which", "with");
    private final Map<String, Map<String, ToolReference>> sessions = new HashMap<>();

    @Override
    public void indexTool(String session, ToolReference reference) {
        sessions.computeIfAbsent(session, ignored -> new LinkedHashMap<>()).put(reference.toolName(), reference);
    }

    @Override
    public ToolSearchResponse search(ToolSearchRequest request) {
        var tools = sessions.getOrDefault(request.sessionId(), Map.of()).values();
        int limit = Math.min(LIMIT, request.maxResults() == null ? LIMIT : Math.max(0, request.maxResults()));
        var query = words(request.query());
        String category = request.categoryFilter() == null ? "" : request.categoryFilter().strip().toLowerCase(Locale.ROOT);
        var ranked = tools.stream()
                .filter(tool -> (tool.toolName() + " " + tool.summary()).toLowerCase(Locale.ROOT).contains(category))
                .map(tool -> new ToolReference(tool.toolName(), score(query, tool), tool.summary()))
                .filter(tool -> tool.relevanceScore() > 0)
                .sorted(Comparator.comparing(ToolReference::relevanceScore).reversed().thenComparing(ToolReference::toolName))
                .toList();
        return new ToolSearchResponse(ranked.stream().limit(limit).toList(), ranked.size(), null);
    }

    private static double score(Set<String> query, ToolReference tool) {
        var name = words(tool.toolName());
        var description = words(tool.summary());
        return query.stream().mapToInt(word -> name.contains(word) ? 3 : description.contains(word) ? 1 : 0).sum();
    }

    private static Set<String> words(String text) {
        var found = new HashSet<String>();
        WORD.matcher(Objects.toString(text, "").toLowerCase(Locale.ROOT)).results()
                .map(java.util.regex.MatchResult::group).filter(token -> !COMMON.contains(token))
                .forEach(found::add);
        return found;
    }

    @Override
    public void clearIndex(String session) {
        sessions.remove(session);
    }
}
