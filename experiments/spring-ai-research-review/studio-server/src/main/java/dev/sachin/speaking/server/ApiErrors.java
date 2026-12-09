package dev.sachin.speaking.server;

import java.util.*;
import org.springframework.http.*;
import org.springframework.web.bind.annotation.*;

@RestControllerAdvice
class ApiErrors {
    @ExceptionHandler(IllegalArgumentException.class) ResponseEntity<?> badRequest(IllegalArgumentException e) { return error(400, e); }
    @ExceptionHandler(IllegalStateException.class) ResponseEntity<?> conflict(IllegalStateException e) { return error(409, e); }
    @ExceptionHandler(NoSuchElementException.class) ResponseEntity<?> notFound(NoSuchElementException e) { return error(404, e); }
    private ResponseEntity<?> error(int status, Exception e) { return ResponseEntity.status(status).body(Map.of("error", RunStore.safeError(e))); }
}
