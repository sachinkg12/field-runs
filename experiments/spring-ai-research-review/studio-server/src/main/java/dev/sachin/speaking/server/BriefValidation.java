package dev.sachin.speaking.server;
import java.util.HashSet;
import dev.sachin.speaking.domain.StudioTypes.Brief;
import dev.sachin.speaking.domain.StudioTypes.SourceDocument;
public final class BriefValidation {
    private BriefValidation() {}
    public static void validate(Brief b) {
        if (b==null || b.topic()==null || b.topic().isBlank() || b.topic().length()>200) throw new IllegalArgumentException("Enter a topic of 1–200 characters");
        if (b.audience()==null || b.audience().isBlank() || b.audience().length()>400) throw new IllegalArgumentException("Enter an audience of 1–400 characters");
        if (b.durationMinutes()<5 || b.durationMinutes()>180 || b.abstractWordLimit()<100 || b.abstractWordLimit()>1000) throw new IllegalArgumentException("Choose 5–180 minutes and a 100–1000 word abstract limit");
        if (b.sources()==null || b.sources().isEmpty() || b.sources().size()>10) throw new IllegalArgumentException("Supply 1–10 sources");
        var ids=new HashSet<String>(); int length=0;
        for (var source:b.sources()) {
            validateSource(source);
            if (!ids.add(source.id())) throw new IllegalArgumentException("Source IDs must be unique");
            length+=source.text().length();
        }
        if (length>50000) throw new IllegalArgumentException("Source text must total at most 50,000 characters");
    }
    public static void validateSource(SourceDocument source) {
        if(source==null)throw new IllegalArgumentException("A source document is missing");
        if(source.id()==null || !source.id().matches("[a-zA-Z0-9_-]{1,60}"))throw new IllegalArgumentException("Source IDs must contain only letters, digits, hyphens or underscores");
        if(source.title()==null || source.title().isBlank())throw new IllegalArgumentException("A source title is missing");
        if(source.title().length()>300)throw new IllegalArgumentException("Source titles must be 300 characters or fewer");
        if(source.text()==null || source.text().isBlank())throw new IllegalArgumentException("Source text is missing");
        if(source.url()!=null && !source.url().isBlank() && !source.url().matches("https?://[^\\s]+"))throw new IllegalArgumentException("Source links must use HTTP or HTTPS");
    }
}
