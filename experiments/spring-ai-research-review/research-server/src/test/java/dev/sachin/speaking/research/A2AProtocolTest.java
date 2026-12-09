package dev.sachin.speaking.research;

import java.util.*;
import java.util.concurrent.*;
import dev.sachin.speaking.agents.StudioAgents;
import dev.sachin.speaking.domain.SampleSources;
import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.model.ModelProvider;
import dev.sachin.speaking.support.Json;
import dev.sachin.speaking.workflow.ScenarioRegistry;
import org.a2aproject.sdk.spec.*;
import org.junit.jupiter.api.*;
import org.springframework.ai.agent.*;
import org.springframework.ai.agent.a2a.client.*;
import org.springframework.ai.agent.a2a.server.*;
import org.springframework.ai.agent.a2a.test.transport.*;
import org.springframework.ai.agent.checkpoint.*;
import org.springframework.ai.agent.graph.GraphAgent;
import org.springframework.ai.agent.graph.builtins.AgentNodes;
import org.springframework.ai.graph.Graph;
import static org.assertj.core.api.Assertions.*;

class A2AProtocolTest {
    private final ExecutorService executor=Executors.newVirtualThreadPerTaskExecutor();
    @AfterEach void close(){executor.shutdownNow();}
    private AgentCard card() {
        return AgentCard.builder().name("research-test").description("Protocol integration test").version("1")
            .capabilities(AgentCapabilities.builder().streaming(true).build()).defaultInputModes(List.of("application/json"))
            .defaultOutputModes(List.of("application/json")).skills(List.of())
            .supportedInterfaces(List.of(new AgentInterface(InProcessClientTransportProvider.PROTOCOL,"inprocess://research"))).build();
    }
    @Test void typedA2AClientAndServerPreserveOriginalSourcesAndStructuredArtifacts() throws Exception {
        var researcher=StudioAgents.researcher(ModelProvider.demo().forScenario(ScenarioRegistry.defaults().require("standard")));
        var handler=new ResearchConfiguration().requestHandler(new AgentExecutorAdapter(ConvertingAgent.builder(researcher).build()),executor);
        var client=A2ARemoteAgent.builder(card()).inputType(ResearchRequest.class)
            .outputConverter(ResearchReport.class,(artifacts,ctx) -> Json.MAPPER.convertValue(((DataPart)artifacts.getFirst().parts().getFirst()).data(),ResearchReport.class))
            .configureClient(builder -> builder.withTransport(InProcessClientTransport.class,new InProcessClientTransportConfig(handler))).build();
        var request=new ResearchRequest(SampleSources.brief(),List.of(),0);
        assertThat(client.run(request).output().request()).isEqualTo(request);
    }
    @Test void nativeA2AClientReturnsProtocolArtifacts() {
        var researcher=StudioAgents.researcher(ModelProvider.demo().forScenario(ScenarioRegistry.defaults().require("standard")));
        var handler=new ResearchConfiguration().requestHandler(new AgentExecutorAdapter(ConvertingAgent.builder(researcher).build()),executor);
        var nativeAgent=A2ANativeRemoteAgent.builder(card())
            .configureClient(builder -> builder.withTransport(InProcessClientTransport.class,new InProcessClientTransportConfig(handler))).build();
        var request=new ResearchRequest(SampleSources.brief(),List.of(),0);
        var result=nativeAgent.result(List.of(new DataPart(Json.MAPPER.convertValue(request,Object.class)))).output();
        assertThat(result).hasSize(1); assertThat(result.getFirst().parts().getFirst()).isInstanceOf(DataPart.class);
    }
    @Test void remoteHumanInterruptionResumesTheSameTask() {
        var seed=AgentNodes.builder("prepare").inputType(String.class).outputType(String.class).action(s -> "Prepared: " + s).build();
        var approval=AgentNodes.interrupt("approve",String.class,String.class,s -> "Approve " + s + "?");
        var remote=GraphAgent.builder(Graph.sequence(seed).then(approval).build()).build();
        var exposed=ConvertingAgent.builder(remote).enable(new CheckpointFeature(new InMemoryCheckpointStore())).build();
        var handler=new ResearchConfiguration().requestHandler(new AgentExecutorAdapter(exposed),executor);
        var client=A2ARemoteAgent.builder(card()).inputType(String.class).outputType(String.class)
            .configureClient(builder -> builder.withTransport(InProcessClientTransport.class,new InProcessClientTransportConfig(handler)))
            .enable(new CheckpointFeature(new InMemoryCheckpointStore())).build();
        var id=RunIdentification.random();
        var interruption=catchThrowableOfType(InteractionRequiredException.class,() -> client.result("proposal",id));
        assertThat(interruption).isNotNull();
        assertThat(client.resumeResult(id,"approved").output()).isEqualTo("approved");
    }
}
