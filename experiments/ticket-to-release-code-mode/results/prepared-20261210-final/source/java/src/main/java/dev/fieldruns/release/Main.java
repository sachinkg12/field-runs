package dev.fieldruns.release;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;
import org.springframework.context.annotation.AnnotationConfigApplicationContext;

public final class Main {
    public static void main(String[] args) throws Exception {
        var job = Json.object(Files.readString(Path.of(args[0])));
        long started = System.nanoTime();
        try (var context = new AnnotationConfigApplicationContext()) {
            context.registerBean(Wiring.Job.class, () -> new Wiring.Job((String)job.get("backend_url"),
                (String)job.get("runtime_url"), (String)job.get("provider_url"), (String)job.get("task_token")));
            context.register(Wiring.class);
            context.refresh();
            var strategy = context.getBean(StrategyRegistry.class).select((String)job.get("mode"));
            Path out = Path.of((String)job.get("out"));
            Files.writeString(out.resolve("tools.json"), Json.write(strategy.definitions()));
            var answer = context.getBean(TicketAgent.class).run((String)job.get("task"), strategy);
            Files.writeString(out.resolve("client.json"), Json.write(Map.of("client", "spring-ai",
                "mode", strategy.name(), "final", answer, "elapsed_ms", (System.nanoTime() - started) / 1e6)));
        }
    }
}
