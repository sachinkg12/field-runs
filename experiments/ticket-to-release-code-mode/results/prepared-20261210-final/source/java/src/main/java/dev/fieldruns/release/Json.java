package dev.fieldruns.release;

import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import tools.jackson.databind.json.JsonMapper;

public final class Json {
    public static final JsonMapper MAPPER = JsonMapper.builder().build();
    private Json() {}
    public static String write(Object value) { return MAPPER.writeValueAsString(value); }
    @SuppressWarnings("unchecked")
    public static Map<String,Object> object(String value) { return MAPPER.readValue(value, Map.class); }
    public static Object sorted(Object value) {
        if (value instanceof Map<?,?> map) {
            var result = new TreeMap<String,Object>();
            map.forEach((key,item) -> result.put((String)key, sorted(item)));
            return result;
        }
        if (value instanceof List<?> list) return list.stream().map(Json::sorted).toList();
        return value;
    }
}
