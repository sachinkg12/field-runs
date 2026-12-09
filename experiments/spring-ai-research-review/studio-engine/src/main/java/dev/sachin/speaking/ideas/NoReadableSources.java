package dev.sachin.speaking.ideas;

/** Search ran, but no cited page could provide usable source text. */
public final class NoReadableSources extends IllegalStateException {
    public NoReadableSources(String message) {super(message);}
}
