package dev.fieldruns.release;

import java.util.List;
import java.util.Map;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import dev.fieldruns.release.Contracts.*;

/** Registration is the composition point; extension does not change the agent loop. */
@Configuration
public class Wiring {
    @Bean(destroyMethod="close") Gateway gateway(Job job) { return new ModernMcpGateway(job.backendUrl(), job.token()); }
    @Bean Executor executor(Job job) {
        return code -> LocalHttp.post(job.runtimeUrl() + "/execute", Map.of("task_token", job.token(), "code", code));
    }
    @Bean ExecutionStrategy direct(Gateway gateway) { return new DirectStrategy(gateway); }
    @Bean ExecutionStrategy code(Gateway gateway, Executor executor) { return new CodeStrategy(gateway, executor); }
    @Bean StrategyRegistry strategies(List<ExecutionStrategy> strategies) { return new StrategyRegistry(strategies); }
    @Bean ModelSession model(Job job) { return new SpringModelSession(job.providerUrl()); }
    @Bean TicketAgent agent(ModelSession model) { return new TicketAgent(model); }
    public record Job(String backendUrl, String runtimeUrl, String providerUrl, String token) {}
}
