package dev.fieldruns.toolsearch;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.Map;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;

/** Run the same local tool code as Spring AI for every argument that LangChain sends. */
public final class CatalogBridge {
    public static void main(String[] args) throws Exception {
        var json = new ObjectMapper();
        var entries = new LinkedHashMap<String, Catalog.Entry>();
        Catalog.create(100).entries().forEach(entry -> entries.put(entry.name(), entry));
        try (var reader = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8))) {
            String line;
            while ((line = reader.readLine()) != null) {
                var request = json.readTree(line);
                if (request.has("catalog")) {
                    var definitions = entries.values().stream().map(entry -> Map.of(
                            "name", entry.name(), "description", entry.description(),
                            "kind", entry.kind(), "schema", entry.inputSchema())).toList();
                    var task = Catalog.tasks().stream().filter(t -> t.id().equals("chained-pump"))
                            .findFirst().orElseThrow();
                    System.out.println(json.writeValueAsString(Map.of("tools", definitions, "task", task)));
                }
                else {
                    var entry = entries.get(request.required("name").textValue());
                    if (entry == null) throw new IllegalArgumentException("Unknown benchmark tool");
                    var arguments = json.convertValue(request.required("arguments"),
                            new TypeReference<Map<String, Object>>() {});
                    System.out.println(json.writeValueAsString(entry.execute(arguments)));
                }
            }
        }
    }
}
