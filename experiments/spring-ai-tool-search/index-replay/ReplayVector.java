import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.ai.document.Document;
import org.springframework.ai.embedding.Embedding;
import org.springframework.ai.embedding.EmbeddingModel;
import org.springframework.ai.embedding.EmbeddingRequest;
import org.springframework.ai.embedding.EmbeddingResponse;
import org.springframework.ai.tool.toolsearch.ToolReference;
import org.springframework.ai.tool.toolsearch.ToolSearchRequest;
import org.springframework.ai.tool.toolsearch.index.vectorstore.VectorToolIndex;
import org.springframework.ai.vectorstore.SimpleVectorStore;

public class ReplayVector {
    private static final String SESSION = "pump-catalog";
    private static final String APPROVED = "get_centrifugal_pump_inspection";
    private static final String ARCHIVE = "get_centrifugal_pump_archived_inspection";

    public static void main(String[] args) throws Exception {
        var mapper = new ObjectMapper();
        var inputs = mapper.readTree(Path.of(args[0]).toFile());
        var vectors = mapper.readTree(Path.of(args[1]).toFile());

        // Only vector production is replayed from saved BGE embeddings. The Spring
        // index and store still perform indexing, filtering, ranking, and selection.
        EmbeddingModel model = new EmbeddingModel() {
            public float[] embed(Document document) {
                return vector(vectors.get("documents").get(document.getText()), document.getText());
            }

            public EmbeddingResponse call(EmbeddingRequest request) {
                var embeddings = new ArrayList<Embedding>();
                for (String query : request.getInstructions()) {
                    embeddings.add(new Embedding(vector(vectors.get("queries").get(query), query), embeddings.size()));
                }
                return new EmbeddingResponse(embeddings);
            }

            public int dimensions() {
                return 384;
            }
        };
        var tools = new ArrayList<ToolReference>();
        for (var tool : inputs.get("tools")) {
            tools.add(new ToolReference(tool.get("name").asText(), null, tool.get("description").asText()));
        }
        try (var index = new VectorToolIndex(SimpleVectorStore.builder(model).build())) {
            index.indexTools(SESSION, tools);
            for (var item : inputs.get("queries")) {
                String query = item.asText();
                var all = rank(index, query, 100);
                var five = rank(index, query, 5);
                var defaultList = rank(index, query, null);
                if (!five.equals(all.subList(0, Math.min(5, all.size())))
                        || !defaultList.equals(all.subList(0, Math.min(10, all.size())))) {
                    throw new IllegalStateException("Shortlists do not match the top of the full ranking");
                }
                var result = new LinkedHashMap<String, Object>();
                result.put("query", query);
                result.put("approved_rank", all.indexOf(APPROVED) + 1);
                result.put("archive_rank", all.indexOf(ARCHIVE) + 1);
                result.put("top_five", five);
                result.put("default_list", defaultList);
                result.put("full_ranking", all);
                System.out.println(mapper.writeValueAsString(result));
            }
        }
    }

    private static float[] vector(JsonNode values, String text) {
        if (values == null || values.size() != 384) {
            throw new IllegalArgumentException("No matching BGE vector for " + text);
        }
        var vector = new float[values.size()];
        for (int i = 0; i < vector.length; i++) {
            vector[i] = values.get(i).floatValue();
        }
        return vector;
    }

    private static List<String> rank(VectorToolIndex index, String query, Integer limit) {
        return index.search(new ToolSearchRequest(SESSION, query, limit, null))
            .toolReferences().stream().map(ToolReference::toolName).toList();
    }
}
