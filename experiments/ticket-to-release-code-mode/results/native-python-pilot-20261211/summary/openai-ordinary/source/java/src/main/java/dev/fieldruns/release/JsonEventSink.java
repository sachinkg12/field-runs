package dev.fieldruns.release;

import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.LinkedHashMap;
import java.util.Map;

public final class JsonEventSink implements EventSink {
    private final Path path;
    private int sequence;
    public JsonEventSink(Path path) { this.path=path; }
    public synchronized void append(Map<String,Object> event) {
        var value=new LinkedHashMap<String,Object>(event);
        value.put("sequence",sequence++);value.put("monotonic_ns",System.nanoTime());
        var bytes=ByteBuffer.wrap((Json.write(value)+"\n").getBytes(StandardCharsets.UTF_8));
        try(var channel=FileChannel.open(path,StandardOpenOption.CREATE,StandardOpenOption.APPEND,StandardOpenOption.WRITE)) {
            while(bytes.hasRemaining())channel.write(bytes);
            channel.force(true);
        } catch(java.io.IOException error) { throw new IllegalStateException("Cannot persist client observation",error); }
    }
}
