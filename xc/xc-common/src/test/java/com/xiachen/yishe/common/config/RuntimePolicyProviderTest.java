package com.xiachen.yishe.common.config;
import org.junit.jupiter.api.Test;
import static org.assertj.core.api.Assertions.*;
class RuntimePolicyProviderTest {
    @Test void defaultsAndValidReplacementAreAtomic() {
        var provider = new RuntimePolicyProvider(8);
        assertThat(provider.current().homeTtlSeconds()).isEqualTo(600);
        var next = RuntimePolicyProvider.parse("xc-api", "{\"revision\":\"r2\",\"homeTtlSeconds\":60,\"productTtlSeconds\":30,\"listTtlSeconds\":10}");
        provider.replace(next);
        assertThat(provider.current()).isSameAs(next);
    }
    @Test void rejectsMalformedUnknownMissingAndOutOfRangeValues() {
        for (String content : new String[]{"{}", "[]", "{bad", "{\"revision\":\"r\",\"adminTokenTtlHours\":1} {}", "{\"revision\":\"x\",\"adminTokenTtlHours\":0}",
            "{\"revision\":\"x\",\"adminTokenTtlHours\":169}",
            "{\"revision\":\"x\",\"adminTokenTtlHours\":1.5}",
            "{\"revision\":\"x\",\"adminTokenTtlHours\":\"1\"}",
            "{\"revision\":\"x\",\"adminTokenTtlHours\":1,\"jwt.secret\":\"bad\"}"}) {
            assertThatThrownBy(() -> RuntimePolicyProvider.parse("xc-admin", content)).isInstanceOf(IllegalArgumentException.class);
        }
    }
    @Test void legacyAdminHoursRemainConfigurable() {
        assertThat(new RuntimePolicyProvider(12).current().adminTokenTtlHours()).isEqualTo(12);
    }
}
