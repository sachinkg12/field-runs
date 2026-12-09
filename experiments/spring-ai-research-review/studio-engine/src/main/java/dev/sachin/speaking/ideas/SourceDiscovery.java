package dev.sachin.speaking.ideas;
import dev.sachin.speaking.ideas.IdeaTypes.SourcePacket;
/** Public search is replaceable without changing idea approval or proposal routing. */
@FunctionalInterface
public interface SourceDiscovery {SourcePacket discover(String direction);}
