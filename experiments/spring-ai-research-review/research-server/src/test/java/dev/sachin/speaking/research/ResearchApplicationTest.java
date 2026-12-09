package dev.sachin.speaking.research;

import java.util.*;
import dev.sachin.speaking.domain.SampleSources;
import dev.sachin.speaking.domain.StudioTypes.ResearchRequest;
import dev.sachin.speaking.support.Json;
import org.a2aproject.sdk.jsonrpc.common.json.JsonUtil;
import org.a2aproject.sdk.jsonrpc.common.wrappers.SendMessageRequest;
import org.a2aproject.sdk.spec.*;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import static org.assertj.core.api.Assertions.*;

@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.NONE,properties="studio.mode=demo")
class ResearchApplicationTest {
    @Autowired A2AController controller;
    @Test void applicationWiringStartsWithoutCdiInfrastructure() {
        assertThat(controller.card()).contains("Speaking Studio Research","JSONRPC");
    }
    @Test void httpBindingUsesActualSdkWireMethodNames() throws Exception {
        var input=new ResearchRequest(SampleSources.brief(),List.of(),0);
        var message=Message.builder().messageId(UUID.randomUUID().toString()).role(Message.Role.ROLE_USER)
            .parts(new DataPart(Json.MAPPER.convertValue(input,Object.class))).build();
        var request=new SendMessageRequest(UUID.randomUUID().toString(),MessageSendParams.builder().message(message).build());
        var body=JsonUtil.toJson(request);
        assertThat(body).contains("SendMessage");
        var response=controller.rpc(body);
        assertThat(response.getStatusCode().is2xxSuccessful()).isTrue();
        assertThat(response.getBody().toString()).contains("findings","spring-agent");
    }
}
