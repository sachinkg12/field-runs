package dev.sachin.speaking.research;

import java.util.*;
import java.util.concurrent.*;
import dev.sachin.speaking.agents.StudioAgents;
import dev.sachin.speaking.model.*;
import dev.sachin.speaking.workflow.ScenarioRegistry;
import io.micrometer.observation.ObservationRegistry;
import org.a2aproject.sdk.server.agentexecution.AgentExecutor;
import org.a2aproject.sdk.server.events.*;
import org.a2aproject.sdk.server.requesthandlers.*;
import org.a2aproject.sdk.server.tasks.*;
import org.a2aproject.sdk.spec.*;
import org.a2aproject.sdk.transport.jsonrpc.handler.JSONRPCHandler;
import org.springframework.ai.agent.a2a.server.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.*;

@Configuration
class ResearchConfiguration {
    @Bean(destroyMethod="close") ExecutorService a2aExecutor() { return Executors.newVirtualThreadPerTaskExecutor(); }
    @Bean AgentCard researchCard(@Value("${research.public-url}") String url) {
        return AgentCard.builder().name("Speaking Studio Research").description("Research explicitly supplied source documents and preserve passages.")
            .version("0.1.0").capabilities(AgentCapabilities.builder().streaming(true).build())
            .defaultInputModes(List.of("application/json")).defaultOutputModes(List.of("application/json"))
            .skills(List.of()).supportedInterfaces(List.of(new AgentInterface("JSONRPC", url + "/a2a"))).build();
    }
    @Bean AgentExecutor researchExecutor(@Value("${studio.mode}") String mode, @Value("${studio.model}") String model,
                                        @Value("${OPENAI_API_KEY:}") String key) {
        var provider = mode.equals("live") ? LiveModelProvider.create(key, model, ObservationRegistry.NOOP) : ModelProvider.demo();
        var researcher = StudioAgents.researcher(provider.forScenario(ScenarioRegistry.defaults().require("standard")));
        return new AgentExecutorAdapter(ConvertingAgent.builder(researcher).build());
    }
    // The SDK handler is CDI-oriented. Keep it inside this adapter rather than exposing
    // it as a Spring bean (which would process its unrelated @Inject fields).
    RequestHandler requestHandler(AgentExecutor agent, ExecutorService executor) {
        var tasks = new InMemoryTaskStore(); var bus = new MainEventBus();
        var queues = new InMemoryQueueManager(tasks, bus);
        var processor = new MainEventBusProcessor(bus, tasks, (event, task) -> {}, queues); processor.start();
        return SdkHandlerConfiguration.configure(DefaultRequestHandler.builder().agentExecutor(agent).taskStore(tasks).queueManager(queues)
            .pushConfigStore(new InMemoryPushNotificationConfigStore()).mainEventBusProcessor(processor)
            .executor(executor).eventConsumerExecutor(executor).authorizationRequired(false).pushNotificationsEnabled(false).build());
    }
    @Bean JSONRPCHandler rpcHandler(AgentCard card, AgentExecutor agent, ExecutorService executor) { return new JSONRPCHandler(card, requestHandler(agent,executor), executor); }
}
