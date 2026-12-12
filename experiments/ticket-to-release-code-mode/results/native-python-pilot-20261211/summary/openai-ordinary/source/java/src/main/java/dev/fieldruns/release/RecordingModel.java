package dev.fieldruns.release;

import java.util.ArrayList;
import java.util.Map;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.ai.chat.model.ChatResponse;
import org.springframework.ai.chat.prompt.ChatOptions;
import org.springframework.ai.chat.prompt.Prompt;

/** Observe model actions without replacing Spring's actual tool-calling loop. */
public final class RecordingModel implements ChatModel {
    private final ChatModel delegate;
    private final EventSink events;
    public RecordingModel(ChatModel delegate,EventSink events) { this.delegate=delegate;this.events=events; }
    public ChatOptions getDefaultOptions() { return delegate.getDefaultOptions(); }
    public ChatOptions getOptions() { return delegate.getOptions(); }
    public ChatResponse call(Prompt prompt) {
        var response=delegate.call(prompt);
        var assistant=response.getResult().getOutput();
        var content=new ArrayList<Map<String,Object>>();
        String text=assistant.getText();
        if(text!=null && !text.isEmpty())content.add(Map.of("type","text","text",text));
        for(var call:assistant.getToolCalls())
            content.add(Map.of("type","tool_use","id",call.id(),"name",call.name(),"input",Json.object(call.arguments())));
        events.append(Map.of("event","model-response","content",content));
        return response;
    }
}
