package dev.sachin.speaking;

import java.time.Duration;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import java.util.stream.Stream;
import org.junit.jupiter.api.*;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.*;
import org.springframework.ai.agent.*;
import org.springframework.ai.agent.checkpoint.*;
import org.springframework.ai.agent.chatclient.ChatClientAgent;
import org.springframework.ai.agent.graph.*;
import org.springframework.ai.agent.graph.builtins.*;
import org.springframework.ai.agent.model.*;
import org.springframework.ai.agent.session.SessionFeature;
import org.springframework.ai.agent.test.ScriptedChatModel;
import org.springframework.ai.chat.client.*;
import org.springframework.ai.chat.client.advisor.api.*;
import org.springframework.ai.chat.messages.*;
import org.springframework.ai.graph.*;
import org.springframework.ai.session.*;
import org.springframework.ai.session.compaction.*;
import org.springframework.ai.streamsource.SourceAdapter;
import reactor.core.publisher.Flux;
import static org.assertj.core.api.Assertions.*;

/** Executable release examples for alternative capabilities outside the default workflow. */
class AgentCapabilitiesTest {
    @TempDir java.nio.file.Path checkpoints;
    static Stream<Arguments> policies() {
        return Stream.of(Arguments.of("all",SelectionPolicy.<String>all(),3),
            Arguments.of("first",SelectionPolicy.<String>first(),1),
            Arguments.of("first-n",SelectionPolicy.<String>first(2),2),
            Arguments.of("matching",SelectionPolicy.<String>firstMatching(s -> s.equals("beta")),1),
            Arguments.of("matching-n",SelectionPolicy.<String>firstMatching(2,s -> !s.isBlank()),2),
            Arguments.of("minimum",SelectionPolicy.<String>atLeast(2),3),
            Arguments.of("window",SelectionPolicy.<String>succeededWithin(Duration.ofSeconds(1)),3));
    }
    @ParameterizedTest(name="{0}") @MethodSource("policies")
    void selectionPoliciesRunRealParallelBranches(String name, SelectionPolicy<String> policy, int expected) {
        var nodes=List.of(value("a","alpha"),value("b","beta"),value("c","gamma"));
        var agent=GraphAgent.builder(Graph.sequence(AgentNodes.parallel("research",nodes,policy)).build()).build();
        var result=agent.result("question").output();
        assertThat(result).hasSize(expected);
        if(name.equals("matching")) assertThat(result).containsExactly("beta");
    }
    private static Node<String,String> value(String name,String value) {
        return AgentNodes.builder(name).inputType(String.class).outputType(String.class).action(input -> value).build();
    }
    @Test void parallelTimeoutCancelsCooperativeBranches() {
        var slow=AgentNodes.builder("slow").inputType(String.class).outputType(String.class).action(input -> {
            try { Thread.sleep(5000); return input; } catch(InterruptedException e) { Thread.currentThread().interrupt(); throw new IllegalStateException("cancelled",e); }
        }).build();
        var agent=GraphAgent.builder(Graph.sequence(AgentNodes.parallel("research",List.of(slow),SelectionPolicy.<String>all().withTimeout(Duration.ofMillis(30)))).build()).build();
        assertThatThrownBy(() -> agent.result("question")).isInstanceOf(RunException.class);
    }
    @Test void recoveringAnAtomicParallelNodeRepeatsCompletedBranches() {
        var firstCalls=new AtomicInteger(); var secondCalls=new AtomicInteger(); var firstFinished=new CountDownLatch(1);
        var first=AgentNodes.builder("first").inputType(String.class).outputType(String.class).action(input -> { firstCalls.incrementAndGet(); firstFinished.countDown(); return "first"; }).build();
        var second=AgentNodes.builder("second").inputType(String.class).outputType(String.class).action(input -> {
            try { firstFinished.await(2,TimeUnit.SECONDS); } catch(InterruptedException e) { Thread.currentThread().interrupt(); throw new IllegalStateException(e); }
            if(secondCalls.incrementAndGet()==1) throw new IllegalStateException("One controlled failure"); return "second";
        }).build();
        var seed=value("seed","question");
        var graph=Graph.sequence(seed).then(AgentNodes.parallel("parallel",List.of(first,second),SelectionPolicy.all())).build();
        var agent=GraphAgent.builder(graph).enable(new CheckpointFeature(new FileCheckpointStore(checkpoints.toFile()))).build();
        var id=RunIdentification.random();
        assertThatThrownBy(() -> agent.result("question",id)).isInstanceOf(RunException.class);
        assertThat(agent.result("question",id).output()).containsExactly("first","second");
        assertThat(firstCalls.get()).isEqualTo(2); assertThat(secondCalls.get()).isEqualTo(2);
    }
    static Stream<Arguments> propagations() {
        return Stream.of(Arguments.of("delegated",ExecutionContextPropagation.DELEGATED,true,true),
            Arguments.of("forked",ExecutionContextPropagation.FORKED,true,false),
            Arguments.of("isolated",ExecutionContextPropagation.ISOLATED,false,false));
    }
    @ParameterizedTest(name="{0}") @MethodSource("propagations")
    void propagationControlsHistoryAndReturnMessages(String name,ExecutionContextPropagation propagation,boolean seesHistory,boolean returnsMessage) {
        var caller=AttributeKey.of("caller",String.class);
        var inspect=AgentNodes.builder("inspect").inputType(String.class).outputType(String.class).action((input,ctx) -> {
            assertThat(ctx.requireAttribute(caller)).isEqualTo("trusted-user");
            assertThat(ctx.getConversation().getMessages().stream().anyMatch(m -> m.getText().equals("private-context"))).isEqualTo(seesHistory);
            ctx.getConversation().appendMessages(ctx,List.of(new UserMessage(input),new AssistantMessage("child-answer")));
            return "child-answer";
        }).build();
        var child=GraphAgent.builder(Graph.sequence(inspect).build()).build();
        var seed=AgentNodes.contributeMessage("seed",String.class,s -> new UserMessage("private-context"));
        var parent=GraphAgent.builder(Graph.sequence(seed).then(AgentNodes.subAgent("child",child,propagation)).build())
            .attribute(caller,ctx -> "trusted-user").build();
        var result=parent.result("question");
        assertThat(result.messages().stream().anyMatch(m -> m.getText().equals("child-answer"))).isEqualTo(returnsMessage);
    }
    @Test void sessionsCompactHistoryAndKeepNewSessionsSeparate() {
        var sessions=DefaultSessionService.builder().sessionRepository(InMemorySessionRepository.builder().build()).build();
        var model=new ScriptedChatModel().reply("first answer").reply("second answer").reply("new session");
        var agent=ModelGraphAgent.builder(ToolCallLoop.create(),model).enable(new SessionFeature(sessions,
            new TurnCountTrigger(1),WindowCompactionStrategy.builder().lastTurns(1).build())).build();
        agent.result("first question",RunIdentification.forSession("session-a"));
        agent.result("second question",RunIdentification.forSession("session-a"));
        assertThat(model.lastPrompt().getInstructions()).extracting(Message::getText).contains("first question","first answer","second question");
        assertThat(sessions.getActiveMessages("session-a")).extracting(Message::getText).containsExactly("second question","second answer");
        agent.result("fresh question",RunIdentification.forSession("session-b"));
        assertThat(model.lastPrompt().getInstructions()).extracting(Message::getText).containsExactly("fresh question");
    }
    @Test void streamFramesAreObservableAndARunHasOnlyOneConsumer() throws Exception {
        var agent=ChatClientAgent.of(ChatClient.create(new ScriptedChatModel().reply("hello developer")));
        var events=new ArrayList<AgentEvent>();
        try(var run=agent.run("question")) {
            var stream=run.events(); while(stream.receiveNext()) events.add(stream.next());
            assertThatThrownBy(run::output).isInstanceOf(IllegalStateException.class);
        }
        assertThat(events).anyMatch(e -> e instanceof ModelEvent.ModelFrameEvent);
        assertThat(events.getLast()).isInstanceOf(RunEvent.RunCompletedEvent.class);
    }
    @Test void cancellationReachesAnExecutingNode() throws Exception {
        var entered=new CountDownLatch(1); var interrupted=new CountDownLatch(1);
        var node=AgentNodes.builder("long-research").inputType(String.class).outputType(String.class).action(s -> {
            entered.countDown(); try { Thread.sleep(10000); return s; } catch(InterruptedException e) { interrupted.countDown(); Thread.currentThread().interrupt(); throw new IllegalStateException("cancelled",e); }
        }).build();
        try(var run=GraphAgent.builder(Graph.sequence(node).build()).build().run("question")) {
            assertThat(entered.await(2,TimeUnit.SECONDS)).isTrue(); run.cancel(); assertThat(interrupted.await(2,TimeUnit.SECONDS)).isTrue();
        }
    }
    @Test void reactiveAdapterPreservesValuesAndOrder() throws Exception {
        try(var source=SourceAdapter.toSource(Flux.just("source-a","source-b"),1)) {
            var values=new ArrayList<String>(); while(source.receiveNext()) values.add(source.next());
            assertThat(values).containsExactly("source-a","source-b");
        }
    }
    @Test void existingChatClientAdvisorCanReadTrustedRunAttributes() {
        var caller=AttributeKey.of("caller",String.class); var observed=new AtomicReference<String>();
        CallAdvisor advisor=new CallAdvisor() {
            public ChatClientResponse adviseCall(ChatClientRequest request,CallAdvisorChain chain) {
                observed.set(ExecutionContext.from(request.context()).requireAttribute(caller)); return chain.nextCall(request);
            }
            public String getName(){return "trusted-caller";} public int getOrder(){return -500;}
        };
        var client=ChatClient.builder(new ScriptedChatModel().reply("reviewed")).defaultAdvisors(advisor).build();
        var agent=ChatClientAgent.builder(client).attribute(caller,ctx -> "local-user").build();
        assertThat(agent.result("question").output()).isEqualTo("reviewed"); assertThat(observed.get()).isEqualTo("local-user");
    }
    @Test void customModelAccessorProvidesFallbackWithoutChangingGraph() {
        var primary=new ScriptedChatModel().failure("controlled primary outage"); var backup=new ScriptedChatModel().reply("backup answer");
        ModelAccessor accessor=(prompt,ctx) -> { try {return primary.call(prompt);} catch(IllegalStateException ex){return backup.call(prompt);} };
        var agent=ModelGraphAgent.builder(ToolCallLoop.create(),accessor).build();
        assertThat(agent.result("question").output()).isEqualTo("backup answer");
        assertThat(primary.getPrompts()).hasSize(1); assertThat(backup.getPrompts()).hasSize(1);
    }
    @Test void graphBudgetStopsCycles() {
        var step=AgentNodes.builder("increment").inputType(Integer.class).outputType(Integer.class).action(i -> i+1).build();
        var graph=Graph.builder().inputType(Integer.class).outputType(Integer.class).build(g -> g.edge(g.start,step).conditionalEdge(step,step,i -> i<1000).edge(step,g.end));
        var agent=GraphAgent.builder(graph).attribute(GraphWalker.MAX_ITERATIONS,ctx -> 3).build();
        assertThatThrownBy(() -> agent.result(0)).isInstanceOf(RunException.class);
    }
    @Test void nodeAndConversationInterceptorsApplyAtTheirDocumentedBoundaries() {
        var intercepted=new ArrayList<String>();
        var seed=AgentNodes.contributeMessage("seed",String.class,UserMessage::new);
        var graph=Graph.sequence(seed).then(value("answer","done")).build();
        var agent=GraphAgent.builder(graph)
            .interceptor((NodeInterceptor)(next,node,input,ctx) -> { intercepted.add(node.getName()); return next.proceed(node,input,ctx); })
            .interceptor((org.springframework.ai.agent.conversation.ConversationInterceptor)(next,oldMessages,newMessages,id) -> {
                var scrubbed=newMessages.stream().map(m -> (Message)new UserMessage(m.getText().replace("secret","[redacted]"))).toList();
                return next.proceed(oldMessages,scrubbed,id);
            }).build();
        var result=agent.result("secret");
        assertThat(result.messages()).extracting(Message::getText).containsExactly("[redacted]");
        assertThat(intercepted).containsExactly("seed","answer");
    }
    @Test void resultUsageAggregatesReportedMetadataFromSubagents() {
        var model=new ScriptedChatModel().reply("first").reply("second").usage(11,7);
        var first=ChatClientAgent.of(ChatClient.create(model)); var second=ChatClientAgent.of(ChatClient.create(model));
        var graph=Graph.sequence(AgentNodes.subAgent("first",first)).then(AgentNodes.subAgent("second",second)).build();
        var result=GraphAgent.builder(graph).build().result("question");
        assertThat(result.usage().getPromptTokens()).isEqualTo(22); assertThat(result.usage().getCompletionTokens()).isEqualTo(14);
    }
}
