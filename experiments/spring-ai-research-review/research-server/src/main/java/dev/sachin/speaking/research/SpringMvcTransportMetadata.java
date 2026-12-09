package dev.sachin.speaking.research;

import org.a2aproject.sdk.server.TransportMetadata;
import org.a2aproject.sdk.spec.TransportProtocol;

/** Public SDK extension point: advertise the HTTP transport supplied by A2AController. */
public final class SpringMvcTransportMetadata implements TransportMetadata {
    @Override public String getTransportProtocol() { return TransportProtocol.JSONRPC.asString(); }
}
