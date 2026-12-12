import example.DocumentClient;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.util.ArrayList;
import java.util.List;

public final class Harness {
    public static void main(String[] args) throws Exception {
        var input = new BufferedReader(new InputStreamReader(System.in));
        String line;
        while ((line = input.readLine()) != null) {
            var fields = line.split(",");
            int count = Integer.parseInt(fields[0]);
            int size = Integer.parseInt(fields[1]);
            boolean cycle = Boolean.parseBoolean(fields[2]);
            try {
                var result = DocumentClient.collect(cursor -> {
                    int offset = cursor == null ? 0 : Integer.parseInt(cursor);
                    int end = Math.min(offset + size, count);
                    var items = new ArrayList<String>();
                    for (int i = offset; i < end; i++) items.add("item-" + i);
                    return new DocumentClient.Page(items, end < count ? (cycle ? "0" : "" + end) : null);
                });
                System.out.println("value:" + String.join("|", result));
            } catch (IllegalStateException error) {
                System.out.println("error:IllegalStateException");
            }
        }
    }
}
