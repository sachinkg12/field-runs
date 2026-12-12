package dev.fieldruns.release;

import java.util.List;
import java.util.Map;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import dev.fieldruns.release.Contracts.*;

/** Registration is the composition point; extension does not change the agent loop. */
@Configuration
public class Wiring {
    @Bean(destroyMethod="close") Gateway gateway(Job job) { return new ModernMcpGateway(job.backendUrl(), job.token(), job.mcpHeaders()); }
    @Bean Executor executor(Job job) {
        return code -> LocalHttp.post(job.runtimeUrl() + "/execute", Map.of("task_token", job.token(), "code", code));
    }
    @Bean ExecutionStrategy direct(Gateway gateway) { return new DirectStrategy(gateway); }
    @SuppressWarnings("unchecked")
    @Bean ExecutionStrategy code(Gateway gateway, Executor executor,Job job) { return new CodeStrategy(gateway, executor,
        (String)job.taskOptions().get("code_description"),(Map<String,Object>)job.taskOptions().get("code_schema")); }
    @Bean StrategyRegistry strategies(List<ExecutionStrategy> strategies) { return new StrategyRegistry(strategies); }
    @Bean EventSink events(Job job) { return job.eventPath()==null ? EventSink.NONE : new JsonEventSink(java.nio.file.Path.of(job.eventPath())); }
    @Bean ModelSession model(Job job,EventSink events) { return new SpringModelSession(job.providerUrl(),job.modelOptions(),job.gatewayKey(),events,
        (String)job.taskOptions().getOrDefault("system",SpringModelSession.SYSTEM)); }
    @Bean TicketAgent agent(ModelSession model) { return new TicketAgent(model); }
    public record Job(String backendUrl, String runtimeUrl, String providerUrl, String token,
                      Map<String,Object> modelOptions, String gatewayKey, Map<String,String> mcpHeaders,String eventPath,Map<String,Object> taskOptions) {
        public Job(String backendUrl,String runtimeUrl,String providerUrl,String token,Map<String,Object> modelOptions,
                   String gatewayKey,Map<String,String> mcpHeaders,String eventPath) {
            this(backendUrl,runtimeUrl,providerUrl,token,modelOptions,gatewayKey,mcpHeaders,eventPath,Map.of());
        }
        public Job(String backendUrl,String runtimeUrl,String providerUrl,String token,Map<String,Object> modelOptions,
                   String gatewayKey,Map<String,String> mcpHeaders) {
            this(backendUrl,runtimeUrl,providerUrl,token,modelOptions,gatewayKey,mcpHeaders,null);
        }
        public Job(String backendUrl,String runtimeUrl,String providerUrl,String token) {
            this(backendUrl,runtimeUrl,providerUrl,token,Map.of("model","prepared-local","max_tokens",8192),"provider-free",Map.of());
        }
    }
}
