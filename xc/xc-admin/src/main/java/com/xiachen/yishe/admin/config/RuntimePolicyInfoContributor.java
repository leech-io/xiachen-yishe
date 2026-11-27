package com.xiachen.yishe.admin.config;
import com.xiachen.yishe.common.config.RuntimePolicyProvider;
import org.springframework.boot.actuate.info.Info;
import org.springframework.boot.actuate.info.InfoContributor;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Component;
@Component
@Profile("nacos")
public class RuntimePolicyInfoContributor implements InfoContributor {
    private final RuntimePolicyProvider policy;
    public RuntimePolicyInfoContributor(RuntimePolicyProvider policy) { this.policy = policy; }
    public void contribute(Info.Builder builder) { builder.withDetail("config", java.util.Map.of("mode","nacos","service","xc-admin","runtime",policy.current())); }
}
