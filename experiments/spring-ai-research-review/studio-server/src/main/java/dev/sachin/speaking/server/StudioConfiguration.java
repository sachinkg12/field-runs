package dev.sachin.speaking.server;

import java.net.URI;
import java.nio.file.*;
import java.util.*;
import java.util.function.Supplier;
import javax.sql.DataSource;
import dev.sachin.speaking.agents.*;
import dev.sachin.speaking.model.*;
import dev.sachin.speaking.validation.ProposalRules;
import dev.sachin.speaking.workflow.*;
import io.micrometer.observation.ObservationRegistry;
import org.springframework.ai.agent.checkpoint.*;
import org.springframework.ai.session.*;
import org.springframework.ai.session.jdbc.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.*;
import org.springframework.core.io.ClassPathResource;
import org.springframework.jdbc.datasource.init.ResourceDatabasePopulator;

@Configuration
class StudioConfiguration {
    @Bean ScenarioRegistry scenarios() { return ScenarioRegistry.defaults(); }
    @Bean RevisionPolicy revisionPolicy(@Value("${studio.revision-policy:all-feedback}") String name) {
        var policies = Map.of("blocking", RevisionPolicy.blockingIssues(), "all-feedback", RevisionPolicy.allFeedback());
        return Optional.ofNullable(policies.get(name)).orElseThrow(() -> new IllegalArgumentException("Unknown revision policy"));
    }
    @Bean ModelProvider models(@Value("${studio.mode}") String mode, @Value("${studio.model}") String model,
                              @Value("${OPENAI_API_KEY:}") String key, ObservationRegistry observations) {
        Map<String,Supplier<ModelProvider>> providers = Map.of("demo", ModelProvider::demo,
            "live", () -> LiveModelProvider.create(key, model, observations));
        return Optional.ofNullable(providers.get(mode)).orElseThrow(() -> new IllegalArgumentException("Unknown model mode: " + mode)).get();
    }
    @Bean SessionService sessions(DataSource dataSource) {
        new ResourceDatabasePopulator(new ClassPathResource("org/springframework/ai/session/jdbc/schema-h2.sql")).execute(dataSource);
        var repository = JdbcSessionRepository.builder().dataSource(dataSource).dialect(new H2JdbcSessionRepositoryDialect()).build();
        return DefaultSessionService.builder().sessionRepository(repository).build();
    }
    @Bean CheckpointStore checkpoints(@Value("${studio.data-directory}") String directory) throws Exception {
        var path = Path.of(directory, "checkpoints"); Files.createDirectories(path); return new FileCheckpointStore(path.toFile());
    }
    @Bean ProposalWorkflow workflow(ModelProvider models, SessionService sessions, CheckpointStore checkpoints,
                                   RevisionPolicy revisionPolicy,
                                   @Value("${studio.research-url}") String researchUrl) {
        return new ProposalWorkflow(models, ResearchProviders.defaults(URI.create(researchUrl)),
            ProposalRules.defaults(), checkpoints, sessions, ReviewerDefinition.defaults(), revisionPolicy);
    }
}
