package com.xiachen.yishe.common.config;

import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.mock.env.MockEnvironment;
import java.net.InetSocketAddress;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Map;
import static org.assertj.core.api.Assertions.*;

class NacosLiveBootstrapTest {
    private HttpServer server;
    private MockEnvironment env;
    private final Map<String,String> files=new HashMap<>();
    @BeforeEach void setup() throws Exception {
        files.put("xc-shared.yaml","{\"spring\":{\"datasource\":{\"url\":\"jdbc:mysql://mysql/local\",\"username\":\"local\",\"password\":\"test-db\"},\"data\":{\"redis\":{\"host\":\"redis\",\"port\":6379,\"database\":2}}}}");
        files.put("xc-api.yaml","{\"wechat\":{\"mock\":true,\"apps\":[{\"appid\":\"local-app\",\"secret\":\"\"}]}}");
        files.put("xc-api-runtime.json","{\"revision\":\"v1\",\"homeTtlSeconds\":600,\"productTtlSeconds\":300,\"listTtlSeconds\":60}");
        server=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
        server.createContext("/nacos/v1",exchange->{
            String response="{\"accessToken\":\"unit-token\"}";int status=200;
            if (exchange.getRequestURI().getPath().endsWith("/cs/configs")) {
                var query=exchange.getRequestURI().getRawQuery();String id="";
                for (String part:query.split("&")) if (part.startsWith("dataId=")) id=URLDecoder.decode(part.substring(7),StandardCharsets.UTF_8);
                response=files.get(id);if(response==null){response="missing";status=404;}
            }
            byte[] bytes=response.getBytes(StandardCharsets.UTF_8);
            exchange.sendResponseHeaders(status,bytes.length);exchange.getResponseBody().write(bytes);exchange.close();
        });server.start();
        String address="127.0.0.1:"+server.getAddress().getPort();
        env=new MockEnvironment().withProperty("spring.application.name","xc-api")
            .withProperty("NACOS_SERVER_ADDR",address).withProperty("NACOS_NAMESPACE","xiachen-local")
            .withProperty("NACOS_GROUP","XIACHEN_YISHE").withProperty("NACOS_USERNAME","xc-api").withProperty("NACOS_PASSWORD","unit-password")
            .withProperty("spring.nacos.config.server-addr",address).withProperty("spring.nacos.config.namespace","xiachen-local")
            .withProperty("spring.nacos.config.group","XIACHEN_YISHE").withProperty("spring.nacos.config.username","xc-api")
            .withProperty("spring.nacos.config.password","unit-password").withProperty("jwt.secret","local-signing-key-retained-outside-nacos");
        env.setActiveProfiles("k8s-local","nacos");
        for(String id:new String[]{"xc-shared.yaml","xc-api.yaml"}) {
            var imported=NacosBootstrapVerifier.flatten(files.get(id));imported.forEach(env::withProperty);
            var previous=com.alibaba.cloud.nacos.NacosPropertySourceRepository.getNacosPropertySource(id,"XIACHEN_YISHE");
            if(previous!=null){previous.getSource().clear();previous.getSource().putAll(imported);}
            com.alibaba.cloud.nacos.NacosPropertySourceRepository.collectNacosPropertySource(new com.alibaba.cloud.nacos.client.NacosPropertySource(
                java.util.List.of(new org.springframework.core.env.MapPropertySource(id,new java.util.HashMap<>(imported))),"XIACHEN_YISHE",id,new java.util.Date(),false));
        }
    }
    @AfterEach void stop(){server.stop(0);}
    @Test void removedOptionalRemoteKeyCannotSurviveInImportedSnapshot() {
        var imported=NacosBootstrapVerifier.flatten(files.get("xc-shared.yaml"));imported.put("spring.data.redis.password","stale-optional");
        env.withProperty("spring.data.redis.password","stale-optional");
        com.alibaba.cloud.nacos.NacosPropertySourceRepository.getNacosPropertySource("xc-shared.yaml","XIACHEN_YISHE").getSource().put("spring.data.redis.password","stale-optional");
        assertThatThrownBy(this::verify).isInstanceOf(IllegalStateException.class);
    }
    @Test void runtimeReaderUsesLiveSourceAndNeverFallsBackToItsPriorResponse() throws Exception {
        try(var reader=new NacosRuntimeConfigReader(env)) {
            assertThat(reader.getConfig()).contains("v1");
            files.put("xc-api-runtime.json","{\"revision\":\"live-v2\"}");
            assertThat(reader.getConfig()).contains("live-v2");
            server.stop(0);
            assertThatThrownBy(reader::getConfig).isInstanceOf(Exception.class);
        }
    }
    @Test void verifiedLiveRuntimeIsHandedToLoader() {
        verify();assertThat(env.getProperty("xc.nacos.verified-runtime")).isEqualTo(files.get("xc-api-runtime.json"));
    }
    @Test void liveCanonicalSourceSucceedsWithRetainedJwtSecret(){assertThatCode(this::verify).doesNotThrowAnyException();}
    @Test void directCanonicalOverrideCannotHideRemoteSource(){env.withProperty("spring.datasource.url","jdbc:mysql://other/database");assertThatThrownBy(this::verify).isInstanceOf(IllegalStateException.class);}
    @Test void missingRemoteFileCannotUseImportedValue(){files.remove("xc-shared.yaml");assertThatThrownBy(this::verify).isInstanceOf(IllegalStateException.class);}
    @Test void wrongNamespaceFails(){env.withProperty("NACOS_NAMESPACE","wrong");assertThatThrownBy(this::verify).isInstanceOf(IllegalStateException.class);}
    @Test void conflictingSdkBootstrapFails(){env.withProperty("spring.nacos.config.namespace","wrong");assertThatThrownBy(this::verify).isInstanceOf(IllegalStateException.class);}
    @Test void invalidRemoteRuntimeAndProtectedStartupKeysFail(){
        files.put("xc-api-runtime.json","{bad");assertThatThrownBy(this::verify).isInstanceOf(IllegalStateException.class);
        files.put("xc-api-runtime.json","{\"revision\":\"v1\",\"homeTtlSeconds\":600,\"productTtlSeconds\":300,\"listTtlSeconds\":60}");
        files.put("xc-api.yaml","{\"jwt\":{\"secret\":\"must-not-import\"}}");assertThatThrownBy(this::verify).isInstanceOf(IllegalStateException.class);
    }
    private void verify(){new NacosBootstrapVerifier().postProcessEnvironment(env,null);}
}
