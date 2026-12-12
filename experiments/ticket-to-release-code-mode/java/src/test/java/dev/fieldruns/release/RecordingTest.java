package dev.fieldruns.release;

import java.nio.file.Files;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.ai.chat.model.ChatResponse;
import org.springframework.ai.chat.model.Generation;
import org.springframework.ai.chat.prompt.Prompt;
import static org.junit.jupiter.api.Assertions.*;

public class RecordingTest {
    @Test void structuredMcpDataAppearsOnlyOnce() {
        String raw="{\"content\":[{\"text\":\"{\\\"ok\\\":true,\\\"name\\\":\\\"sample\\\"}\"}],\"structuredContent\":{\"ok\":true,\"name\":\"sample\"}}";
        assertEquals(Map.of("ok",true,"name","sample"),Json.object(ModernMcpGateway.normalize(raw)));
    }
    @Test void structuredDenialStaysADenial() {
        var denied=Map.of("ok",false,"denied",true,"error","Missing prerequisite");
        assertEquals(denied,Json.object(ModernMcpGateway.normalize(Json.write(Map.of("structuredContent",denied)))));
        assertEquals("mcp-input-validation",Json.object(ModernMcpGateway.normalize("{\"isError\":true,\"content\":[]}")).get("boundary"));
    }
    @Test void recordingDoesNotReplaceOrChangeModelResponse() {
        var message=AssistantMessage.builder().content("Checking").toolCalls(List.of(
            new AssistantMessage.ToolCall("id","function","read_ticket","{}"))).build();
        var response=new ChatResponse(List.of(new Generation(message)));
        ChatModel delegate=prompt->response;
        var events=new ArrayList<Map<String,Object>>();
        assertSame(response,new RecordingModel(delegate,events::add).call(new Prompt("task")));
        assertEquals("model-response",events.getFirst().get("event"));
        assertEquals(2,((List<?>)events.getFirst().get("content")).size());
    }
    @Test void recordingPreservesBothModelOptionAccessors() {
        var current=org.springframework.ai.chat.prompt.ChatOptions.builder().model("current").build();
        var defaults=org.springframework.ai.chat.prompt.ChatOptions.builder().model("defaults").build();
        ChatModel delegate=new ChatModel() {
            public org.springframework.ai.chat.prompt.ChatOptions getOptions() { return current; }
            public org.springframework.ai.chat.prompt.ChatOptions getDefaultOptions() { return defaults; }
            public ChatResponse call(Prompt prompt) { throw new UnsupportedOperationException(); }
        };
        var recording=new RecordingModel(delegate,EventSink.NONE);
        assertSame(current,recording.getOptions());assertSame(defaults,recording.getDefaultOptions());
    }
    @Test void jsonEventsAreSequencedAndFlushed() throws Exception {
        var path=Files.createTempFile("fieldruns-events-",".jsonl");
        try {
            var events=new JsonEventSink(path);
            events.append(Map.of("event","first"));events.append(Map.of("event","second"));
            var lines=Files.readAllLines(path);
            assertEquals(2,lines.size());assertEquals(0,Json.object(lines.getFirst()).get("sequence"));
            assertEquals(1,Json.object(lines.getLast()).get("sequence"));
        } finally { Files.delete(path); }
    }
}
