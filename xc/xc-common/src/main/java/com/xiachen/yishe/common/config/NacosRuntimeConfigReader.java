package com.xiachen.yishe.common.config;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.core.env.ConfigurableEnvironment;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.time.Instant;
import java.util.Map;
import java.util.stream.Collectors;

/** Authenticated live runtime reads, with no SDK disk-snapshot fallback. Used by one polling thread. */
public class NacosRuntimeConfigReader implements AutoCloseable {
    private final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(3)).build();
    private final String base;
    private final String namespace;
    private final String group;
    private final String dataId;
    private final String username;
    private final String password;
    private String token;
    private Instant tokenExpires = Instant.EPOCH;

    public NacosRuntimeConfigReader(ConfigurableEnvironment env) {
        String service = env.getRequiredProperty("spring.application.name");
        base = "http://" + env.getRequiredProperty("NACOS_SERVER_ADDR") + "/nacos/v1";
        namespace = env.getRequiredProperty("NACOS_NAMESPACE");
        group = env.getRequiredProperty("NACOS_GROUP");
        dataId = service + "-runtime.json";
        username = NacosBootstrapVerifier.credential(env,service,"USERNAME");
        password = NacosBootstrapVerifier.credential(env,service,"PASSWORD");
    }

    public String getConfig() throws Exception {
        if (token == null || Instant.now().isAfter(tokenExpires)) login();
        return send(HttpRequest.newBuilder(URI.create(base+"/cs/configs?"+form(Map.of(
                "tenant",namespace,"group",group,"dataId",dataId,"accessToken",token)))).GET());
    }

    private void login() throws Exception {
        String content = send(HttpRequest.newBuilder(URI.create(base+"/auth/login"))
                .header("Content-Type","application/x-www-form-urlencoded")
                .POST(HttpRequest.BodyPublishers.ofString(form(Map.of("username",username,"password",password)))));
        var response = new ObjectMapper().readTree(content);
        token = response.path("accessToken").asText();
        if (token.isBlank()) throw new IllegalStateException("Runtime configuration authentication failed");
        tokenExpires = Instant.now().plusSeconds(Math.max(1,response.path("tokenTtl").asLong(18000)-60));
    }

    private String send(HttpRequest.Builder request) throws Exception {
        var response = http.send(request.timeout(Duration.ofSeconds(5)).build(),HttpResponse.BodyHandlers.ofString());
        if (response.statusCode()!=200 || response.body().isBlank() || response.body().length()>262144) {
            if (response.statusCode()==401 || response.statusCode()==403) { token=null;tokenExpires=Instant.EPOCH; }
            throw new IllegalStateException("Runtime configuration live read failed");
        }
        return response.body();
    }

    private static String form(Map<String,String> values) {
        return values.entrySet().stream().map(entry->URLEncoder.encode(entry.getKey(),StandardCharsets.UTF_8)
                +"="+URLEncoder.encode(entry.getValue(),StandardCharsets.UTF_8)).collect(Collectors.joining("&"));
    }

    @Override public void close() { http.shutdownNow(); }
}
