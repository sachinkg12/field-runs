package dev.sachin.speaking.examples

import org.springframework.ai.agent.graph.graphAgent

/** Small equivalent written with the release's Kotlin DSL, compiled with the project. */
fun proposalTitleAgent() = graphAgent<String, String> {
    val trim = node<String, String>("trim") { input, _ -> input.trim() }
    val title = node<String, String>("title") { input, _ -> "A practical introduction to $input" }
    start then trim then title then end
}
