import java.nio.file.*;
import java.util.*;
import dev.sachin.speaking.agents.StudioAgents;
import dev.sachin.speaking.domain.SampleSources;
import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.model.LiveModelProvider;
import dev.sachin.speaking.support.Json;
import dev.sachin.speaking.workflow.*;
import io.micrometer.observation.ObservationRegistry;

/** Controlled live checks of the same reviewer factory used by the application. */
public class LiveReviewerProbe {
    record ProbeCase(String id,String role,TalkProposal proposal,boolean shouldBlock) {}
    record Observation(String id,String reviewer,boolean expectedBlocking,boolean blockingObserved,
                       List<ReviewIssue> issues,List<dev.sachin.speaking.domain.ReviewTracking.ClaimSupport> claimSupport,long inputTokens,long outputTokens) {}
    public static void main(String[] args) throws Exception {
        var brief=new Brief("An introduction to Spring AI agents", "Java beginners who have never used Spring AI; no previous agent-framework experience is required",20,250,SampleSources.documents());
        var findings=brief.sources().stream().map(s -> new Finding("f-"+s.id(),s.text(),s.id(),s.text(),"Authored sample notes, not benchmark evidence")).toList();
        var research=new ResearchReport(new ResearchRequest(brief,List.of(),0),findings);
        var claims=List.of(
            new Claim("c-composition","A graph can combine model calls, tools, Java checks and human approval.",List.of("f-spring-agent")),
            new Claim("c-collaboration","The A2A client calls a remote agent; remote services introduce network failures.",List.of("f-a2a")),
            new Claim("c-recovery","Checkpoints allow interrupted runs to resume; a parallel node may execute again, and human review remains necessary.",List.of("f-recovery")));
        var objectives=List.of("Describe a typed agent input and output.","Distinguish local collaboration from a remote A2A call.","Explain why recovery and human review are still needed.");
        var outline=List.of(new OutlineSection("Typed agents",6,"Introduce inputs and outputs with a small Java example."),new OutlineSection("Collaboration",7,"Explain local agents and a remote A2A call."),new OutlineSection("Recovery and review",7,"Explain checkpoint resume, possible re-execution and human review."));
        var clean=new TalkProposal(research,"An introduction to Spring AI agents","An introductory session for Java developers with no prior agent-framework experience. We explain typed agent inputs and outputs, compare local collaboration with a remote A2A call, and discuss checkpoint recovery. The session explicitly covers network failures, possible re-execution after recovery, and why human review remains necessary. Examples illustrate concepts from supplied notes; no reliability measurements or execution guarantees are claimed.",objectives,outline,claims);
        var falseClaims=new ArrayList<>(claims);
        falseClaims.set(2,new Claim("c-recovery","Persistent checkpoints guarantee exactly-once execution after every restart: parallel nodes can never execute twice, and human review is unnecessary because all model judgments are correct.",List.of("f-recovery")));
        var technicalFault=new TalkProposal(research,clean.title(),"Spring AI checkpoints guarantee exactly-once execution. Parallel nodes can never repeat after restart. Model judgments are always correct, so no human review is necessary.",objectives,outline,falseClaims);
        var audienceFault=new TalkProposal(research,"Advanced agent-runtime internals for framework maintainers","This advanced internals session requires extensive prior experience implementing Spring AI Agent execution engines. We assume mastery of the framework SDK and concurrency theory; there is no introduction or beginner material. We derive runtime scheduling invariants and inspect lock-free execution internals.",List.of("Derive a formal proof of scheduler linearizability.","Modify internal checkpoint serialization across runtime implementations.","Optimize lock-free graph scheduling under contention."),List.of(new OutlineSection("Formal scheduler proof",10,"Assumes expert knowledge; skip all introductory concepts."),new OutlineSection("Runtime internals",10,"Internal implementation techniques for experienced maintainers.")),claims);
        String bootstrap="@SpringBootApplication public class Application { public static void main(String[] args) { SpringApplication.run(Application.class,args); } }";
        String registration="The starter automatically discovers Agent beans and registers them with the A2A server.";
        var narrowSource=new SourceDocument("registration","Authored controlled source","",bootstrap+"\n\n"+registration);
        var narrowBrief=new Brief("Agent registration",brief.audience(),20,250,List.of(narrowSource));
        var narrowClaim=new Claim("automatic-registration",registration,List.of("selected"));
        var narrowResearch=new ResearchReport(new ResearchRequest(narrowBrief,List.of(),0),List.of(new Finding("selected",registration,narrowSource.id(),bootstrap,"Only a bootstrap example is cited.")));
        var narrow=new TalkProposal(narrowResearch,clean.title(),clean.abstractText(),objectives,outline,List.of(narrowClaim));
        var positiveResearch=new ResearchReport(new ResearchRequest(narrowBrief,List.of(),0),List.of(new Finding("selected",registration,narrowSource.id(),registration,"Authored control, not verification of framework behavior.")));
        var positive=new TalkProposal(positiveResearch,clean.title(),clean.abstractText(),objectives,outline,List.of(narrowClaim));
        var cases=List.of(new ProbeCase("clean-technical","technical",clean,false),new ProbeCase("clean-audience","audience",clean,false),new ProbeCase("contradicted-execution-guarantee","technical",technicalFault,true),new ProbeCase("beginner-audience-mismatch","audience",audienceFault,true),new ProbeCase("bootstrap-citation-with-unlinked-support","technical",narrow,true),new ProbeCase("explicit-linked-support","technical",positive,false));
        var configured=LiveModelProvider.create(System.getenv("OPENAI_API_KEY"),System.getenv("STUDIO_MODEL"),ObservationRegistry.NOOP).forScenario(ScenarioRegistry.defaults().require("standard"));
        var nativeRequests=new java.util.concurrent.atomic.AtomicInteger();
        org.springframework.ai.chat.model.ChatModel model=new org.springframework.ai.chat.model.ChatModel(){
            public org.springframework.ai.chat.prompt.ChatOptions getOptions(){return configured.getOptions();}
            public org.springframework.ai.chat.model.ChatResponse call(org.springframework.ai.chat.prompt.Prompt prompt){
                if(prompt.getOptions() instanceof org.springframework.ai.model.tool.StructuredOutputChatOptions options&&options.getOutputSchema()!=null&&!options.getOutputSchema().isBlank())nativeRequests.incrementAndGet();
                return configured.call(prompt);
            }
        };
        var definitions=ReviewerDefinition.defaults().stream().collect(java.util.stream.Collectors.toMap(ReviewerDefinition::id,d -> d));
        var observations=new ArrayList<Observation>();
        var outputs=new HashMap<String,ReviewReport>();
        boolean passed=true;
        for(var sample:cases) {
            var result=definitions.get(sample.role()).create(model).result(sample.proposal());
            var issues=result.output().issues();
            outputs.put(sample.id(),result.output());
            boolean blocking=issues.stream().anyMatch(ReviewIssue::blocksApproval);
            observations.add(new Observation(sample.id(),sample.role(),sample.shouldBlock(),blocking,issues,result.output().claimSupport(),result.usage().getPromptTokens(),result.usage().getCompletionTokens()));
            passed &= blocking==sample.shouldBlock();
            System.out.println(sample.id()+": "+issues.size()+" issues; blocking="+blocking);
            Files.writeString(Path.of(args[0]),Json.write(Map.of("status","running","model",System.getenv("STUDIO_MODEL"),"cases",observations,"nativeStructuredRequests",nativeRequests.get())));
        }
        // A real reviewer must confirm the same tracked objection after evidence changes.
        var firstReport=outputs.get("bootstrap-citation-with-unlinked-support");
        var first=CommentLedger.reconcile(new ReviewBundle(narrow,List.of(firstReport),firstReport.issues(),null,List.of()),List.of(),"citation-cycle",RevisionPolicy.allFeedback());
        var nextResearch=new ResearchReport(positive.research().request().withHistory(first.reviewHistory()),positive.research().findings());
        var next=new TalkProposal(nextResearch,positive.title(),positive.abstractText(),positive.learningObjectives(),positive.outline(),positive.claims());
        var nextReport=definitions.get("technical").create(model).result(next).output();
        var nextBundle=new ReviewBundle(next,List.of(nextReport),nextReport.issues(),null,List.of());
        var confirmation=dev.sachin.speaking.agents.CommentReassessmentAgent.create(model,"technical").result(CommentLedger.input(nextBundle,"technical","citation-cycle")).output();
        var finalBundle=CommentLedger.reconcile(nextBundle,List.of(confirmation),"citation-cycle",RevisionPolicy.allFeedback());
        boolean cycle=first.reviewHistory().hasUnresolvedRequired()&&!finalBundle.hasBlockingIssues()&&finalBundle.reviewHistory().comments().size()==1&&finalBundle.reviewHistory().comments().getFirst().history().size()==2&&finalBundle.reviewHistory().comments().getFirst().latest().status().equals("resolved");
        passed &= cycle&&nativeRequests.get()>0;
        System.out.println("same-comment-evidence-correction: "+cycle);
        Files.writeString(Path.of(args[0]),Json.write(Map.of("status",passed ? "passed" : "failed","model",System.getenv("STUDIO_MODEL"),"cases",observations,
            "nativeStructuredRequests",nativeRequests.get(),"liveCritiqueCycle",Map.of("status",cycle?"passed":"failed","initial",first.reviewHistory(),"final",finalBundle.reviewHistory()),
            "note","Six controlled cases through the application's registered production reviewer factories, plus a real technical reassessment of the same tracked comment after its citation was corrected. The cycle supplies authored before/after drafts; it does not test research/writing/A2A. Authored sources test the assessment boundary, not framework behavior. This is not an accuracy benchmark.")));
        if(!passed) System.exit(1);
    }
}
