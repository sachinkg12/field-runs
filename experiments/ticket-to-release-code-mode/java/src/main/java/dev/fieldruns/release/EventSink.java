package dev.fieldruns.release;

import java.util.Map;

/** Observations remain outside the model-controlled repository. */
public interface EventSink {
    void append(Map<String,Object> event);
    EventSink NONE = event -> {};
}
