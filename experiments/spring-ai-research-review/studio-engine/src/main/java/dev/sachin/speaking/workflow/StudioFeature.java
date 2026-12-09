package dev.sachin.speaking.workflow;

import java.util.Set;
import java.util.function.Consumer;
import org.springframework.ai.agent.*;
import org.springframework.ai.agent.model.ModelCallInterceptor;
import org.springframework.ai.agent.tools.ToolCallInterceptor;
import org.springframework.ai.agent.serialization.SerializableStorage.Key;

/** One small feature bundles the cross-cutting policies used by this application. */
public final class StudioFeature implements Feature {
    public static final AttributeKey<String> CALLER = AttributeKey.of("studioCaller", String.class);
    public static final Key<Integer> MODEL_CALLS = Key.of("studioModelCalls", Integer.class);
    private final Consumer<AgentEvent> listener;
    public StudioFeature(Consumer<AgentEvent> listener) { this.listener = listener; }
    @Override public void install(ExecutionPipeline.Builder pipeline) {
        pipeline.installHook(new RunHook() {
            @Override public void onRunStart(ExecutionContext ctx) {
                ctx.getPipeline().publish(new StudioProgressEvent(ctx.getPath(), "lifecycle", "Starting or resuming proposal workflow", null));
            }
        });
        pipeline.installInterceptor((ModelCallInterceptor) (next, prompt, ctx) -> {
            int calls = ctx.getRoot().getStorage().update(MODEL_CALLS, 0, n -> n + 1);
            if (calls > 40) throw new IllegalStateException("Model call budget exceeded");
            try { return next.proceed(prompt, ctx); }
            catch (RuntimeException transientFailure) {
                if (!(transientFailure.getCause() instanceof java.io.IOException)) throw transientFailure;
                ctx.getPipeline().publish(new StudioProgressEvent(ctx.getPath(), "retry", "Retrying one transient model connection failure", null));
                if (Thread.currentThread().isInterrupted()) throw transientFailure;
                return next.proceed(prompt, ctx);
            }
        });
        Set<String> allowed = Set.of("readSources", "lookup_evidence");
        pipeline.installInterceptor((ToolCallInterceptor) (next, name, args, ctx) -> {
            if (!allowed.contains(name)) throw new SecurityException("Tool is not permitted: " + name);
            return next.proceed(name, args, ctx);
        });
        pipeline.installListener(AgentListener.of(AgentEvent.class, listener));
    }
}
