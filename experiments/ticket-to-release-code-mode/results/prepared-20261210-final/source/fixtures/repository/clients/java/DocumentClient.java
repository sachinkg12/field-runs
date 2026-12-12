package example;

import java.util.List;
import java.util.function.Function;

public final class DocumentClient {
    public record Page(List<String> items, String nextCursor) {}

    public static List<String> collect(Function<String, Page> fetch) {
        return fetch.apply(null).items();
    }
}
