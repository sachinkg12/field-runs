package dev.fieldruns.release;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.context.annotation.AnnotationConfigApplicationContext;
import static org.junit.jupiter.api.Assertions.*;
import dev.fieldruns.release.Contracts.*;

public class ArchitectureTest {
    static class AddedGateway implements Gateway {
        final List<String> calls = new ArrayList<>();
        public List<ToolSpec> definitions() { return List.of(new ToolSpec("added_tool", "A registered extension", Map.of("type","object"))); }
        public String call(String name, String input) { calls.add(name); return "{\"ok\":true}"; }
    }

    @Test void addedToolNeedsNoAgentOrDirectStrategyChange() {
        var gateway = new AddedGateway();
        ModelSession model = (task, tools, dispatch) -> dispatch.apply(tools.getFirst().name(), "{}");
        assertEquals("{\"ok\":true}", new TicketAgent(model).run("task", new DirectStrategy(gateway)));
        assertEquals(List.of("added_tool"), gateway.calls);
    }

    @Test void addedToolAppearsInCodeModeWithoutStrategyChange() {
        var code = new CodeStrategy(new AddedGateway(), text -> text);
        assertTrue(code.definitions().getFirst().description().contains("added_tool"));
        assertEquals("async()=>1", code.dispatch("codemode", "{\"code\":\"async()=>1\"}"));
        assertThrows(IllegalArgumentException.class, () -> code.dispatch("codemode", "{\"code\":\"x\",\"permissions\":true}"));
        assertThrows(IllegalArgumentException.class, () -> code.dispatch("unknown", "{\"code\":\"x\"}"));
    }

    @Test void strategyRegistrationIsOpenForExtension() {
        ExecutionStrategy extension = new ExecutionStrategy() {
            public String name() { return "extension"; }
            public List<ToolSpec> definitions() { return List.of(); }
            public String dispatch(String name, String input) { return "extension"; }
        };
        assertSame(extension, new StrategyRegistry(List.of(extension)).select("extension"));
        assertThrows(IllegalArgumentException.class, () -> new StrategyRegistry(List.of(extension, extension)));
        assertThrows(IllegalArgumentException.class, () -> new StrategyRegistry(List.of(extension)).select("unknown"));
    }

    @Test void dependenciesCanBeInjectedWithoutStartingNetworkServices() {
        try (var context = new AnnotationConfigApplicationContext()) {
            context.registerBean(Gateway.class, AddedGateway::new);
            context.registerBean(DirectStrategy.class);
            context.refresh();
            assertEquals("ordinary", context.getBean(DirectStrategy.class).name());
            assertEquals("added_tool", context.getBean(DirectStrategy.class).definitions().getFirst().name());
        }
    }

    @Test void alternateGatewayImplementsSameWorkflowContract() {
        Gateway alternate = new Gateway() {
            public List<ToolSpec> definitions() { return List.of(new ToolSpec("alternate", "Alternate adapter", Map.of())); }
            public String call(String name, String arguments) { return "alternate-result"; }
        };
        ModelSession model = (task, tools, dispatch) -> dispatch.apply(tools.getFirst().name(), "{}");
        assertEquals("alternate-result", new TicketAgent(model).run("task", new DirectStrategy(alternate)));
    }

    @Test void externalEndpointsAreRejected() {
        for (String url : List.of("https://api.anthropic.com", "http://127.0.0.1:80@evil.invalid", "http://localhost:80"))
            assertThrows(IllegalArgumentException.class, () -> LocalHttp.validate(url));
    }
}
