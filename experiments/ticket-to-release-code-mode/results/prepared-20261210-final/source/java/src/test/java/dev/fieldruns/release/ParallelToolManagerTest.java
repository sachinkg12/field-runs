package dev.fieldruns.release;

import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Test;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.model.ChatResponse;
import org.springframework.ai.chat.model.Generation;
import org.springframework.ai.chat.prompt.Prompt;
import org.springframework.ai.tool.ToolCallback;
import org.springframework.ai.tool.definition.ToolDefinition;
import static org.junit.jupiter.api.Assertions.*;

public class ParallelToolManagerTest {
    static ToolCallback callback(String name, java.util.function.Function<String,String> action) {
        return new ToolCallback() {
            public ToolDefinition getToolDefinition() { return ToolDefinition.builder().name(name).description(name).inputSchema("{\"type\":\"object\"}").build(); }
            public String call(String input) { return action.apply(input); }
        };
    }
    static ChatResponse response(String... names) {
        var calls = java.util.Arrays.stream(names).map(n -> new AssistantMessage.ToolCall(n,"function",n,"{}")).toList();
        return new ChatResponse(List.of(new Generation(AssistantMessage.builder().content("").toolCalls(calls).build())));
    }

    @Test void independentCallsActuallyOverlap() {
        var latch = new CountDownLatch(2);
        java.util.function.Function<String,String> work = value -> {
            latch.countDown();
            try { if (!latch.await(3,TimeUnit.SECONDS)) throw new IllegalStateException("Serialized calls"); }
            catch (InterruptedException e) { Thread.currentThread().interrupt();throw new IllegalStateException(e); }
            return "done";
        };
        var manager = new ParallelToolManager(List.of(callback("one",work),callback("two",work)));
        assertEquals(3, manager.executeToolCalls(new Prompt("task"),response("one","two")).conversationHistory().size());
    }

    @Test void unknownCallsDoNotStartAnyBatchWork() {
        var count = new java.util.concurrent.atomic.AtomicInteger();
        var manager = new ParallelToolManager(List.of(callback("one",v->{count.incrementAndGet();return "done";})));
        assertThrows(IllegalArgumentException.class, () -> manager.executeToolCalls(new Prompt("task"),response("one","unknown")));
        assertEquals(0,count.get());
    }

    @Test void failureStillSettlesTheOtherCall() {
        var finished = new java.util.concurrent.atomic.AtomicBoolean();
        var manager = new ParallelToolManager(List.of(callback("one",v->{throw new IllegalStateException("failed");}),
            callback("two",v->{finished.set(true);return "done";})));
        assertThrows(IllegalStateException.class, () -> manager.executeToolCalls(new Prompt("task"),response("one","two")));
        assertTrue(finished.get());
    }
}
