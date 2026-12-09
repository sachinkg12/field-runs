package dev.sachin.speaking.research;

import java.util.*;
import java.util.concurrent.Flow;
import java.util.function.Function;
import dev.sachin.speaking.support.Json;
import org.a2aproject.sdk.jsonrpc.common.json.JsonUtil;
import org.a2aproject.sdk.jsonrpc.common.wrappers.*;
import org.a2aproject.sdk.server.ServerCallContext;
import org.a2aproject.sdk.server.auth.UnauthenticatedUser;
import org.a2aproject.sdk.spec.AgentCard;
import org.a2aproject.sdk.transport.jsonrpc.handler.JSONRPCHandler;
import org.springframework.http.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

/** Thin HTTP binding to the SDK handler. Protocol and task behavior stay in the SDK. */
@RestController
class A2AController {
    private final AgentCard card;
    private final Map<String,Function<String,ResponseEntity<?>>> operations;
    A2AController(AgentCard card, JSONRPCHandler handler) {
        this.card=card;
        operations = Map.of(
            "SendMessage", body -> json(handler.onMessageSend(read(body, SendMessageRequest.class), context())),
            "SendStreamingMessage", body -> streaming(handler.onMessageSendStream(read(body, SendStreamingMessageRequest.class), context())),
            "GetTask", body -> json(handler.onGetTask(read(body, GetTaskRequest.class), context())),
            "CancelTask", body -> json(handler.onCancelTask(read(body, CancelTaskRequest.class), context())),
            "ListTasks", body -> json(handler.onListTasks(read(body, ListTasksRequest.class), context())),
            "SubscribeToTask", body -> streaming(handler.onSubscribeToTask(read(body, SubscribeToTaskRequest.class), context()))
        );
    }
    @GetMapping(value="/.well-known/agent-card.json", produces=MediaType.APPLICATION_JSON_VALUE)
    String card() { return encode(card); }
    @PostMapping(value="/a2a", consumes=MediaType.APPLICATION_JSON_VALUE)
    ResponseEntity<?> rpc(@RequestBody String body) {
        String method=Json.MAPPER.readTree(body).path("method").asString();
        var operation=operations.get(method);
        if (operation==null) {
            var error=new LinkedHashMap<String,Object>(); error.put("jsonrpc","2.0");
            error.put("id",Json.MAPPER.readTree(body).get("id"));
            error.put("error",Map.of("code",-32601,"message","Method not found"));
            return ResponseEntity.ok().contentType(MediaType.APPLICATION_JSON).body(Json.write(error));
        }
        return operation.apply(body);
    }
    private static ServerCallContext context() { return new ServerCallContext(UnauthenticatedUser.INSTANCE, new HashMap<>(), Set.of(), "1.0"); }
    private static <T> T read(String body, Class<T> type) { try { return JsonUtil.fromJson(body,type); } catch(Exception e) { throw new IllegalArgumentException("Invalid A2A request",e); } }
    private static String encode(Object value) { try { return JsonUtil.toJson(value); } catch(Exception e) { throw new IllegalStateException("Cannot serialize A2A response",e); } }
    private static ResponseEntity<?> json(Object value) { return ResponseEntity.ok().contentType(MediaType.APPLICATION_JSON).body(encode(value)); }
    private static <T> ResponseEntity<?> streaming(Flow.Publisher<T> publisher) {
        var emitter=new SseEmitter(120000L);
        publisher.subscribe(new Flow.Subscriber<>() {
            private Flow.Subscription subscription;
            public void onSubscribe(Flow.Subscription s) {
                subscription=s; emitter.onCompletion(s::cancel); emitter.onTimeout(s::cancel); emitter.onError(e -> s.cancel()); s.request(1);
            }
            public void onNext(T item) {
                try { emitter.send(SseEmitter.event().data(encode(item))); subscription.request(1); }
                catch(Exception e) { subscription.cancel(); emitter.completeWithError(e); }
            }
            public void onError(Throwable e) { emitter.completeWithError(e); }
            public void onComplete() { emitter.complete(); }
        });
        return ResponseEntity.ok().contentType(MediaType.TEXT_EVENT_STREAM).body(emitter);
    }
}
