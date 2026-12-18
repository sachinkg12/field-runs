# Spring AI index replay

The Regex, Lucene, and vector replays compare the candidates returned for three saved queries over 100 fictional tools. The decision recordings also include three-tool controls, matching and unrelated queries, and a catalog with the approved tool removed. The results describe ranking and tool visibility. They contain no agent answers.

From the experiment directory, build its Maven classpath. Resolve Lucene 9.12.3 and the Spring AI 2.1.0 vector store through Maven:

```sh
mvn -q test dependency:build-classpath -Dmdep.outputFile=target/classpath.txt
mvn -q dependency:get -Dartifact=org.apache.lucene:lucene-core:9.12.3
mvn -q dependency:get -Dartifact=org.springframework.ai:spring-ai-vector-store:2.1.0
lucene_jar="$HOME/.m2/repository/org/apache/lucene/lucene-core/9.12.3/lucene-core-9.12.3.jar"
vector_jar="$HOME/.m2/repository/org/springframework/ai/spring-ai-vector-store/2.1.0/spring-ai-vector-store-2.1.0.jar"
replay_classpath="$(cat target/classpath.txt):$lucene_jar:$vector_jar"
java -cp "$replay_classpath" index-replay/ReplayStock.java index-replay/inputs.json
java -cp "$replay_classpath" index-replay/ReplayDefaultLimit.java index-replay/inputs.json
java -cp "$replay_classpath" index-replay/ReplayVector.java index-replay/inputs.json index-replay/embeddings.json
```

If Maven uses a different local repository, point `lucene_jar` and `vector_jar` at that location. Compare the outputs with `replay.txt`, `default-limit-replay.txt`, and `results.jsonl`. The vector replay uses saved embeddings from the [pinned BGE model](../semantic-replay/README.md). The ranking commands make no provider calls.

`d1-3b.jsonl` and `d1-omni-600m.jsonl` contain the two local decision model recordings. The recorded replay used Ollama 0.40.24 and the Spring AI 2.1.0 System One adapter. A fresh decision replay requires a local server with the System One endpoint on port 45187, the corresponding model (`d1:3b` or `d1-omni:600m`), and `org.springframework.ai:spring-ai-systemone:2.1.0` and `org.springframework:spring-web:7.1.0` in the classpath. Pass `index-replay/inputs.json` and the local model tag to `ReplayControlledDecision.java`.

Run `shasum -a 256 -c recorded.sha256` from this directory to check the saved files.
