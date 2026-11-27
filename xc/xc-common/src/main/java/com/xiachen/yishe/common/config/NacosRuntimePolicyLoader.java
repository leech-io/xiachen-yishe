package com.xiachen.yishe.common.config;

import jakarta.annotation.PostConstruct;
import jakarta.annotation.PreDestroy;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.context.annotation.Profile;
import org.springframework.core.env.ConfigurableEnvironment;
import org.springframework.stereotype.Component;

import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;

/** One background reader per service; business requests only read the immutable snapshot. */
@Component
@Profile("nacos")
public class NacosRuntimePolicyLoader {
    private static final Logger LOG = LoggerFactory.getLogger(NacosRuntimePolicyLoader.class);
    private final NacosRuntimeConfigReader config;
    private final RuntimePolicyProvider provider;
    private final String service;
    private final String verifiedInitialContent;
    private final ScheduledExecutorService executor;
    private ScheduledFuture<?> polling;
    private String lastContent;
    private boolean unavailable;

    @Autowired
    public NacosRuntimePolicyLoader(RuntimePolicyProvider provider, ConfigurableEnvironment env) {
        this(new NacosRuntimeConfigReader(env), provider, env.getRequiredProperty("spring.application.name"),
                env.getRequiredProperty("xc.nacos.verified-runtime"),
                Executors.newSingleThreadScheduledExecutor(task -> {
                    Thread thread = new Thread(task,"nacos-runtime-policy-poll");
                    thread.setDaemon(true);
                    return thread;
                }));
    }

    NacosRuntimePolicyLoader(NacosRuntimeConfigReader config, RuntimePolicyProvider provider, String service,
                             String verifiedInitialContent, ScheduledExecutorService executor) {
        this.config = config;
        this.provider = provider;
        this.service = service;
        this.verifiedInitialContent = verifiedInitialContent;
        this.executor = executor;
    }

    @PostConstruct
    public void start() throws Exception {
        String initial = verifiedInitialContent;
        install(initial); // Invalid/missing initial config fails startup, before any background work.
        lastContent = initial;
        polling = executor.scheduleWithFixedDelay(this::poll,3000,3000,TimeUnit.MILLISECONDS);
    }

    private String read() throws Exception {
        return config.getConfig();
    }

    private void poll() {
        try {
            String content = read();
            if (unavailable) {
                LOG.info("Runtime config reader recovered service={}",service);
                unavailable = false;
            }
            if (content != null && content.equals(lastContent)) return;
            lastContent = content; // Deduplicate invalid input too; never repeatedly log its body.
            try { install(content); }
            catch (IllegalArgumentException ex) {
                LOG.warn("Rejected runtime policy update for {}; keeping revision {}",service,provider.current().revision());
            }
        } catch (Exception ex) {
            if (!unavailable) LOG.warn("Runtime config read unavailable for {}; keeping revision {}",service,provider.current().revision());
            unavailable = true;
        }
    }

    private void install(String content) {
        var next = RuntimePolicyProvider.parse(service,content);
        provider.replace(next);
        LOG.info("Runtime policy active service={} revision={}",service,next.revision());
    }

    @PreDestroy
    public void stop() {
        if (polling != null) polling.cancel(true);
        executor.shutdownNow();
        config.close();
    }
}
