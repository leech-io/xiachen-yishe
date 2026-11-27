package com.xiachen.yishe.admin.config;

import org.junit.jupiter.api.Test;
import org.springframework.boot.env.YamlPropertySourceLoader;
import org.springframework.core.io.ClassPathResource;
import static org.assertj.core.api.Assertions.assertThat;

class NacosDisabledCompatibilityTest {
    @Test void disabledAutoConfigurationCreatesNoClientOrManager() {
        new org.springframework.boot.test.context.runner.ApplicationContextRunner()
            .withConfiguration(org.springframework.boot.autoconfigure.AutoConfigurations.of(com.alibaba.cloud.nacos.NacosConfigAutoConfiguration.class))
            .withPropertyValues("spring.nacos.config.enabled=false", "spring.profiles.active=prod")
            .run(context -> {
                assertThat(context).hasNotFailed();
                assertThat(context).doesNotHaveBean(com.alibaba.cloud.nacos.NacosConfigManager.class);
                assertThat(context).doesNotHaveBean(com.alibaba.nacos.api.config.ConfigService.class);
            });
    }

    @Test void legacyConfigurationExplicitlyDisablesNacos() throws Exception {
        var sources = new YamlPropertySourceLoader().load("base", new ClassPathResource("application.yml"));
        assertThat(sources.getFirst().getProperty("spring.nacos.config.enabled")).isEqualTo(false);
        assertThat(sources.getFirst().getProperty("spring.config.import")).isNull();
    }
}
