package dev.sachin.speaking.research;

import org.a2aproject.sdk.server.requesthandlers.DefaultRequestHandler;
import org.springframework.util.ReflectionUtils;

/**
 * Compatibility adapter for pinned A2A SDK 1.4.0.Final. Its non-CDI builder hardcodes
 * short blocking timeouts and exposes no setter. Keep the workaround here, outside
 * domain/workflow code; remove it when the SDK provides public builder configuration.
 * The upstream Spring AI integration tests use the same field-based workaround.
 */
final class SdkHandlerConfiguration {
    private SdkHandlerConfiguration() {}
    static DefaultRequestHandler configure(DefaultRequestHandler handler) {
        set(handler,"agentCompletionTimeoutSeconds",90);
        set(handler,"consumptionCompletionTimeoutSeconds",30);
        set(handler,"reconciliationTimeoutSeconds",5);
        return handler;
    }
    private static void set(DefaultRequestHandler handler,String name,int value) {
        var field=ReflectionUtils.findField(DefaultRequestHandler.class,name);
        if(field==null) throw new IllegalStateException("A2A SDK compatibility changed: review timeout adapter for " + name);
        ReflectionUtils.makeAccessible(field); ReflectionUtils.setField(field,handler,value);
    }
}
