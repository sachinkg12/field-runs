package dev.fieldruns.release;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import org.springframework.ai.chat.messages.Message;
import org.springframework.ai.chat.messages.ToolResponseMessage;
import org.springframework.ai.chat.model.ChatResponse;
import org.springframework.ai.chat.prompt.Prompt;
import org.springframework.ai.model.tool.*;
import org.springframework.ai.tool.ToolCallback;
import org.springframework.ai.tool.definition.ToolDefinition;

/** Application adapter for independent calls; the task service still enforces prerequisites. */
public final class ParallelToolManager implements ToolCallingManager {
    private final Map<String,ToolCallback> callbacks = new LinkedHashMap<>();
    private int totalCalls;
    public ParallelToolManager(List<ToolCallback> tools) {
        for (var tool : tools)
            if (callbacks.putIfAbsent(tool.getToolDefinition().name(), tool) != null)
                throw new IllegalArgumentException("Duplicate tool callback");
    }
    public List<ToolDefinition> resolveToolDefinitions(ToolCallingChatOptions options) {
        return callbacks.values().stream().map(ToolCallback::getToolDefinition).toList();
    }
    public ToolExecutionResult executeToolCalls(Prompt prompt, ChatResponse response) {
        return executeToolCalls(prompt, response, null);
    }
    public ToolExecutionResult executeToolCalls(Prompt prompt, ChatResponse response, ToolCallDecisions decisions) {
        var assistant = response.getResult().getOutput();
        var calls = assistant.getToolCalls();
        if (calls.size() > 32 || (totalCalls += calls.size()) > 256)
            throw new IllegalStateException("Task tool-call limit exceeded");
        var ids = new java.util.HashSet<String>();
        for (var call : calls)
            if (call.id() == null || !ids.add(call.id()) || !callbacks.containsKey(call.name()))
                throw new IllegalArgumentException("Invalid or unknown tool call");
        var keys = ToolCallDecisions.toolCallKeys(assistant);
        var responses = new ArrayList<ToolResponseMessage.ToolResponse>();
        try (var pool = Executors.newFixedThreadPool(Math.max(1, Math.min(8, calls.size())))) {
            var futures = new ArrayList<Future<ToolResponseMessage.ToolResponse>>();
            for (int i=0; i<calls.size(); i++) {
                var call = calls.get(i);
                var decision = decisions == null ? null : decisions.decisionOn(keys.get(i));
                futures.add(pool.submit(() -> new ToolResponseMessage.ToolResponse(call.id(), call.name(),
                    decision != null && !decision.allowed() ? decision.denyMessage()
                        : callbacks.get(call.name()).call(call.arguments()))));
            }
            Throwable failure = null;
            for (var future : futures) {
                try { responses.add(future.get()); }
                catch (InterruptedException error) { Thread.currentThread().interrupt(); failure = error; }
                catch (java.util.concurrent.ExecutionException error) { failure = error.getCause(); }
            }
            if (failure != null) throw new IllegalStateException("Tool batch failed after settlement", failure);
        }
        var history = new ArrayList<Message>(prompt.getInstructions());
        history.add(assistant);
        history.add(ToolResponseMessage.builder().responses(responses).build());
        return ToolExecutionResult.builder().conversationHistory(history).returnDirect(false).build();
    }
}
