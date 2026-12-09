package dev.sachin.speaking.server.ideas;
import java.nio.file.*;
import java.util.*;
import dev.sachin.speaking.ideas.IdeaTypes.IdeaSet;
import dev.sachin.speaking.ideas.IdeaTypes.IdeaApproval;
import dev.sachin.speaking.support.Json;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

@Component
public final class IdeaStore {
    private final Path directory;
    public IdeaStore(@Value("${studio.data-directory}") String directory) throws Exception {this.directory=Path.of(directory,"ideas");Files.createDirectories(this.directory);}
    public IdeaSet require(String id) {
        if(!id.matches("[a-f0-9-]{36}"))throw new IllegalArgumentException("Invalid idea set ID");
        try {var file=directory.resolve(id+".json");if(!Files.isRegularFile(file))throw new NoSuchElementException("Idea set not found");return Json.read(Files.readString(file),IdeaSet.class);}
        catch(java.io.IOException e){throw new IllegalStateException("Cannot read saved ideas",e);}
    }
    public synchronized IdeaSet save(IdeaSet value) {
        try {var temp=Files.createTempFile(directory,"ideas-",".tmp");Files.writeString(temp,Json.write(value));Files.move(temp,directory.resolve(value.id()+".json"),StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING);return value;}
        catch(Exception e){throw new IllegalStateException("Cannot save ideas",e);}
    }
    private Path approvalPath(String rootId) {
        if(rootId==null || !rootId.matches("[a-f0-9-]{36}"))throw new IllegalArgumentException("Invalid research ID");
        return directory.resolve(rootId+".approval.json");
    }
    public synchronized Optional<IdeaApproval> approval(String rootId) {
        try {var path=approvalPath(rootId);return Files.exists(path) ? Optional.of(Json.read(Files.readString(path),IdeaApproval.class)) : Optional.empty();}
        catch(java.io.IOException e){throw new IllegalStateException("Cannot read idea approval",e);}
    }
    public synchronized void reserve(IdeaApproval selection) {
        var existing=approval(selection.rootId());
        if(existing.isPresent() && !existing.get().equals(selection))throw new IllegalStateException("Another idea version was already approved for this research");
        if(existing.isPresent())return;
        try {var temp=Files.createTempFile(directory,"selection-",".tmp");Files.writeString(temp,Json.write(selection));Files.move(temp,approvalPath(selection.rootId()),StandardCopyOption.ATOMIC_MOVE);}
        catch(java.io.IOException e){throw new IllegalStateException("Cannot save idea approval",e);}
    }
}
