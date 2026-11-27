package com.xiachen.yishe.admin.security;
import com.xiachen.yishe.common.config.RuntimePolicyProvider;
import com.xiachen.yishe.domain.entity.Staff;
import io.jsonwebtoken.Jwts;
import io.jsonwebtoken.security.Keys;
import java.nio.charset.StandardCharsets;
import org.junit.jupiter.api.Test;
import static org.assertj.core.api.Assertions.*;
class JwtPolicyTest {
    @Test void issueCapturesOneSnapshotAndOldTokensRemainValid() {
        String secret="local-test-key-012345678901234567890123456789";
        var policy=new RuntimePolicyProvider(8);var service=new JwtService(secret,policy);
        var staff=new Staff();staff.setId(1L);staff.setUsername("admin");staff.setDisplayName("Admin");staff.setRole("ADMIN");
        var old=service.issue(staff);
        policy.replace(RuntimePolicyProvider.parse("xc-admin","{\"revision\":\"r2\",\"adminTokenTtlHours\":1}"));
        var next=service.issue(staff);
        assertThat(old.expiresInSeconds()).isEqualTo(28800);
        assertThat(next.expiresInSeconds()).isEqualTo(3600);
        var claims=Jwts.parser().verifyWith(Keys.hmacShaKeyFor(secret.getBytes(StandardCharsets.UTF_8))).build().parseSignedClaims(next.token()).getPayload();
        assertThat((claims.getExpiration().getTime()-claims.getIssuedAt().getTime())/1000).isEqualTo(next.expiresInSeconds());
        assertThat(service.parse(old.token()).username()).isEqualTo("admin");
    }
}
