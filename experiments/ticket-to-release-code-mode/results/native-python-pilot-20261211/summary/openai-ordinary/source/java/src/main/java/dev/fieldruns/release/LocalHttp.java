package dev.fieldruns.release;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;

public final class LocalHttp {
    private static final HttpClient HTTP = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(5)).build();
    private LocalHttp() {}
    public static URI validate(String url) {
        var uri = URI.create(url);
        if (!"http".equals(uri.getScheme()) || !"127.0.0.1".equals(uri.getHost()) || uri.getUserInfo() != null)
            throw new IllegalArgumentException("Only local test endpoints are enabled");
        return uri;
    }
    public static String post(String url, Object data) {
        try {
            var request = HttpRequest.newBuilder(validate(url)).timeout(Duration.ofSeconds(300))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(Json.write(data))).build();
            var result = HTTP.send(request, HttpResponse.BodyHandlers.ofString());
            if (result.statusCode() != 200) throw new IllegalStateException("Local request failed");
            return result.body();
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt(); throw new IllegalStateException(error);
        } catch (java.io.IOException error) { throw new IllegalStateException(error); }
    }
}
