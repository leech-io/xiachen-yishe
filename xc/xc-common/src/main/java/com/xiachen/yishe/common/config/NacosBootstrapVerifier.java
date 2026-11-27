package com.xiachen.yishe.common.config;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.beans.factory.config.YamlPropertiesFactoryBean;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.context.config.ConfigDataEnvironmentPostProcessor;
import org.springframework.boot.env.EnvironmentPostProcessor;
import org.springframework.core.Ordered;
import org.springframework.core.env.ConfigurableEnvironment;
import org.springframework.core.env.Profiles;
import org.springframework.core.io.ByteArrayResource;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;

/** Requires live authenticated config even when the SDK has a disk snapshot. Runs before beans. */
public class NacosBootstrapVerifier implements EnvironmentPostProcessor, Ordered {
    public int getOrder() { return ConfigDataEnvironmentPostProcessor.ORDER + 1; }
    public void postProcessEnvironment(ConfigurableEnvironment env, SpringApplication application) {
        if (!env.acceptsProfiles(Profiles.of("nacos"))) return;
        try {
            String service = env.getRequiredProperty("spring.application.name");
            if (!Set.of("xc-api", "xc-admin").contains(service)) throw new IllegalArgumentException();
            boolean prod = env.acceptsProfiles(Profiles.of("prod"));
            if (!prod && !env.acceptsProfiles(Profiles.of("k8s-local"))) throw new IllegalArgumentException();
            String namespace = required(env, "NACOS_NAMESPACE");
            if (!namespace.equals(prod ? "xiachen-prod" : "xiachen-local")) throw new IllegalArgumentException();
            String address = required(env,"NACOS_SERVER_ADDR");
            if (!address.matches("[a-zA-Z0-9.\\-]+:[0-9]{1,5}")) throw new IllegalArgumentException();
            String group = required(env,"NACOS_GROUP");
            if (!group.equals("XIACHEN_YISHE")) throw new IllegalArgumentException();
            for (var entry : Map.of("server-addr",address,"namespace",namespace,"group",group,
                    "username",credential(env,service,"USERNAME"),"password",credential(env,service,"PASSWORD")).entrySet()) {
                if (!entry.getValue().equals(env.getProperty("spring.nacos.config."+entry.getKey()))) throw new IllegalArgumentException("Conflicting bootstrap source");
            }
            String base = "http://" + address + "/nacos/v1";
            HttpClient client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(4)).build();
            String login = call(client, HttpRequest.newBuilder(URI.create(base+"/auth/login"))
                .header("Content-Type","application/x-www-form-urlencoded")
                .POST(HttpRequest.BodyPublishers.ofString(form(Map.of("username",credential(env,service,"USERNAME"),"password",credential(env,service,"PASSWORD"))))));
            String token = new ObjectMapper().readTree(login).path("accessToken").asText();
            if (token.isBlank()) throw new IllegalArgumentException();
            String verifiedRuntime = null;
            for (String id : new String[]{"xc-shared.yaml",service+".yaml",service+"-runtime.json"}) {
                String content = call(client,HttpRequest.newBuilder(URI.create(base+"/cs/configs?"+form(Map.of("tenant",namespace,"group",group,"dataId",id,"accessToken",token)))).GET());
                if (id.endsWith(".json")) { RuntimePolicyProvider.parse(service,content); verifiedRuntime = content; continue; }
                Map<String,String> values = flatten(content);
                var importedSource = com.alibaba.cloud.nacos.NacosPropertySourceRepository.getNacosPropertySource(id,group);
                if (importedSource == null) throw new IllegalArgumentException("Missing imported config source");
                Map<String,String> importedValues = new LinkedHashMap<>();
                for (String key : importedSource.getPropertyNames()) importedValues.put(key,String.valueOf(importedSource.getProperty(key)));
                if (!importedValues.equals(values)) throw new IllegalArgumentException("Imported document differs from live source");
                validate(id.equals("xc-shared.yaml") ? "shared" : service,prod ? "prod" : "local",values);
                if (values.isEmpty()) throw new IllegalArgumentException();
                Set<String> required = id.equals("xc-shared.yaml") ? Set.of("spring.datasource.url","spring.datasource.username","spring.datasource.password","spring.data.redis.host","spring.data.redis.port","spring.data.redis.database")
                    : service.equals("xc-api") ? Set.of("wechat.mock","wechat.apps[0].appid","wechat.apps[0].secret")
                    : Set.of("xc.upload.cos.secret-id","xc.upload.cos.secret-key","xc.upload.cos.region","xc.upload.cos.bucket","xc.upload.cos.public-base","xc.upload.cos.key-prefix");
                if (!values.keySet().containsAll(required)) throw new IllegalArgumentException();
                for (var entry : values.entrySet()) {
                    if (!entry.getValue().equals(env.getProperty(entry.getKey()))) throw new IllegalArgumentException("Imported config differs from live source");
                }
            }
            env.getPropertySources().addFirst(new org.springframework.core.env.MapPropertySource("verifiedNacosRuntime",
                    Map.of("xc.nacos.verified-runtime",verifiedRuntime)));
        } catch (Exception ex) {
            throw new IllegalStateException("Nacos startup verification failed: check live server, credentials, namespace, schema and config source; no cached fallback allowed");
        }
    }
    static String credential(ConfigurableEnvironment env,String service,String suffix) {
        String specific = "XC_"+(service.equals("xc-api") ? "API" : "ADMIN")+"_NACOS_"+suffix;
        String value = env.getProperty(specific,env.getProperty("NACOS_"+suffix,
                suffix.equals("USERNAME") ? service : ""));
        if (value.isBlank() || value.contains("${")) throw new IllegalArgumentException();
        return value;
    }
    private static String required(ConfigurableEnvironment env,String key) {
        String value = env.getRequiredProperty(key);
        if (value.isBlank() || value.contains("${")) throw new IllegalArgumentException();
        return value;
    }
    static Map<String,String> flatten(String content) {
        var loader = new YamlPropertiesFactoryBean();
        loader.setResources(new ByteArrayResource(content.getBytes(StandardCharsets.UTF_8)));
        var result = new LinkedHashMap<String,String>();
        loader.getObject().forEach((k,v)->result.put(k.toString(),v.toString()));
        return result;
    }
    static void validate(String service,String environment,Map<String,String> values) {
        for (var entry : values.entrySet()) {
            String key=entry.getKey(), value=entry.getValue();
            boolean allowed = switch (service) {
                case "shared" -> Set.of("spring.datasource.url","spring.datasource.username","spring.datasource.password","spring.data.redis.host","spring.data.redis.port","spring.data.redis.database","spring.data.redis.username","spring.data.redis.password").contains(key);
                case "xc-api" -> key.equals("wechat.mock") || key.matches("wechat\\.apps\\[[0-9]+]\\.(appid|secret|label)");
                case "xc-admin" -> Set.of("xc.upload.cos.secret-id","xc.upload.cos.secret-key","xc.upload.cos.region","xc.upload.cos.bucket","xc.upload.cos.public-base","xc.upload.cos.key-prefix").contains(key);
                default -> false;
            };
            if (!allowed || value.contains("${")) throw new IllegalArgumentException("Unexpected startup configuration key");
            if (environment.equals("prod") && (key.equals("spring.datasource.url") || key.equals("spring.data.redis.host")) && (value.contains("127.0.0.1") || value.contains("localhost") || value.contains("demo"))) throw new IllegalArgumentException("Invalid production infrastructure target");
            if (environment.equals("prod") && ((key.equals("wechat.mock") && !value.equals("false")) || (key.equals("xc.upload.cos.key-prefix") && !value.startsWith("prod/")))) throw new IllegalArgumentException("Invalid production configuration");
        }
    }
    private static String form(Map<String,String> values) {
        return values.entrySet().stream().map(e->URLEncoder.encode(e.getKey(),StandardCharsets.UTF_8)+"="+URLEncoder.encode(e.getValue(),StandardCharsets.UTF_8)).collect(java.util.stream.Collectors.joining("&"));
    }
    private static String call(HttpClient client,HttpRequest.Builder builder) throws Exception {
        var response = client.send(builder.timeout(Duration.ofSeconds(5)).build(),HttpResponse.BodyHandlers.ofString());
        if (response.statusCode()!=200 || response.body().isBlank() || response.body().length()>262144) throw new IllegalStateException();
        return response.body();
    }
}
