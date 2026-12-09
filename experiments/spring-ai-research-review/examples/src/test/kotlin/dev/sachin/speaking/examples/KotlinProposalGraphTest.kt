package dev.sachin.speaking.examples

import org.junit.jupiter.api.Test
import org.assertj.core.api.Assertions.assertThat

class KotlinProposalGraphTest {
    @Test fun `Kotlin graph produces the expected typed result`() {
        assertThat(proposalTitleAgent().result("  Spring AI  ").output())
            .isEqualTo("A practical introduction to Spring AI")
    }
}
