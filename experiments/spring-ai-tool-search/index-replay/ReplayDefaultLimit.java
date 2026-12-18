import java.nio.file.Path;
import java.util.List;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.ai.tool.toolsearch.ToolIndex;
import org.springframework.ai.tool.toolsearch.ToolReference;
import org.springframework.ai.tool.toolsearch.ToolSearchRequest;
import org.springframework.ai.tool.toolsearch.index.lucene.LuceneToolIndex;
import org.springframework.ai.tool.toolsearch.index.regex.RegexToolIndex;

public class ReplayDefaultLimit {
    private static final String SESSION = "recorded-pump-task";
    private static final String APPROVED = "get_centrifugal_pump_inspection";
    private static final String ARCHIVE = "get_centrifugal_pump_archived_inspection";

    private static List<String> rank(ToolIndex index, String query, Integer limit) {
        return index.search(new ToolSearchRequest(SESSION, query, limit, null))
            .toolReferences().stream().map(ToolReference::toolName).toList();
    }

    public static void main(String[] args) throws Exception {
        var input = new ObjectMapper().readTree(Path.of(args[0]).toFile());
        try (var lucene = new LuceneToolIndex()) {
            for (var index : List.of(new RegexToolIndex(), lucene)) {
                for (var tool : input.get("tools")) {
                    index.indexTool(SESSION, new ToolReference(tool.get("name").asText(), null,
                        tool.get("description").asText()));
                }
                for (var text : input.get("queries")) {
                    var query = text.asText();
                    var shortlist = rank(index, query, null);
                    var all = rank(index, query, 100);
                    if (!shortlist.equals(all.subList(0, Math.min(10, all.size())))) {
                        throw new IllegalStateException("Shortlist differs from the first ten of the full ranking");
                    }
                    System.out.printf("%s | %s | approved=%d archive=%d hits=%d | %s%n",
                        index.getClass().getSimpleName(), query, all.indexOf(APPROVED)+1, all.indexOf(ARCHIVE)+1,
                        all.size(), shortlist);
                }
            }
        }
    }
}
