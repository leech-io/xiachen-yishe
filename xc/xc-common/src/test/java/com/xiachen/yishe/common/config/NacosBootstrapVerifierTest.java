package com.xiachen.yishe.common.config;
import org.junit.jupiter.api.Test;
import org.springframework.mock.env.MockEnvironment;
import java.util.Map;
import static org.assertj.core.api.Assertions.*;
class NacosBootstrapVerifierTest {
    @Test void sharedComposeEnvSelectsCredentialsForTheCurrentService() {
        var env = new MockEnvironment().withProperty("NACOS_USERNAME","unused")
            .withProperty("NACOS_PASSWORD","unused-secret").withProperty("XC_API_NACOS_USERNAME","xc-api")
            .withProperty("XC_API_NACOS_PASSWORD","api-only").withProperty("XC_ADMIN_NACOS_USERNAME","xc-admin")
            .withProperty("XC_ADMIN_NACOS_PASSWORD","admin-only");
        assertThat(NacosBootstrapVerifier.credential(env,"xc-api","USERNAME")).isEqualTo("xc-api");
        assertThat(NacosBootstrapVerifier.credential(env,"xc-admin","PASSWORD")).isEqualTo("admin-only");
    }

    @Test void liveServerRequiredEvenWithLocallyImportedValues() {
        var env = new MockEnvironment().withProperty("spring.application.name","xc-api")
            .withProperty("NACOS_SERVER_ADDR","127.0.0.1:1").withProperty("NACOS_NAMESPACE","xiachen-local")
            .withProperty("NACOS_GROUP","XIACHEN_YISHE").withProperty("NACOS_USERNAME","reader").withProperty("NACOS_PASSWORD","local-test")
            .withProperty("spring.datasource.url","jdbc:mysql://mysql/local")
            .withProperty("spring.nacos.config.server-addr","127.0.0.1:1").withProperty("spring.nacos.config.namespace","xiachen-local")
            .withProperty("spring.nacos.config.group","XIACHEN_YISHE").withProperty("spring.nacos.config.username","reader")
            .withProperty("spring.nacos.config.password","local-test");
        env.setActiveProfiles("k8s-local","nacos");
        assertThatThrownBy(() -> new NacosBootstrapVerifier().postProcessEnvironment(env,null))
            .isInstanceOf(IllegalStateException.class).hasMessageNotContaining("local-test");
    }
    @Test void rejectsProductionLoopbackAndDemoDatabase() {
        assertThatThrownBy(() -> NacosBootstrapVerifier.validate("shared","prod", Map.of("spring.datasource.url","jdbc:mysql://127.0.0.1/xiachen_demo"))).isInstanceOf(IllegalArgumentException.class);
    }

    @Test void disabledDoesNotContactUnreachableServer() {
        var env = new MockEnvironment().withProperty("NACOS_SERVER_ADDR", "127.0.0.1:1");
        assertThatCode(() -> new NacosBootstrapVerifier().postProcessEnvironment(env, null)).doesNotThrowAnyException();
    }
    @Test void missingBootstrapFailsBeforeBusinessBeans() {
        var env = new MockEnvironment(); env.setActiveProfiles("prod", "nacos");
        assertThatThrownBy(() -> new NacosBootstrapVerifier().postProcessEnvironment(env, null)).isInstanceOf(IllegalStateException.class);
    }
    @Test void rejectsProtectedAndWrongEnvironmentKeys() {
        assertThatThrownBy(() -> NacosBootstrapVerifier.validate("xc-api", "prod", Map.of("server.port", "9000"))).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> NacosBootstrapVerifier.validate("xc-api", "prod", Map.of("wechat.mock", "true"))).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> NacosBootstrapVerifier.validate("xc-admin", "prod", Map.of("xc.upload.cos.key-prefix", "dev/test"))).isInstanceOf(IllegalArgumentException.class);
    }
}
