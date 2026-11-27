package com.xiachen.yishe.common.config;

import com.fasterxml.jackson.core.JsonParser;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import java.util.Set;
import java.util.concurrent.atomic.AtomicReference;

@Component
public class RuntimePolicyProvider {
    private static final ObjectMapper JSON = new ObjectMapper().enable(JsonParser.Feature.STRICT_DUPLICATE_DETECTION).enable(com.fasterxml.jackson.databind.DeserializationFeature.FAIL_ON_TRAILING_TOKENS);
    private final AtomicReference<RuntimePolicySnapshot> snapshot;

    public RuntimePolicyProvider(@Value("${jwt.ttl-hours:8}") long legacyAdminHours) {
        snapshot = new AtomicReference<>(new RuntimePolicySnapshot(600, 300, 60, legacyAdminHours, "env"));
    }
    public RuntimePolicySnapshot current() { return snapshot.get(); }
    public void replace(RuntimePolicySnapshot next) { snapshot.set(java.util.Objects.requireNonNull(next)); }

    public static RuntimePolicySnapshot parse(String service, String content) {
        try {
            JsonNode node = JSON.readTree(content);
            Set<String> allowed = switch (service) {
                case "xc-api" -> Set.of("revision", "homeTtlSeconds", "productTtlSeconds", "listTtlSeconds");
                case "xc-admin" -> Set.of("revision", "adminTokenTtlHours");
                default -> throw new IllegalArgumentException("Unknown runtime service");
            };
            if (node == null || !node.isObject() || node.size() != allowed.size()) throw new IllegalArgumentException();
            var names = node.fieldNames();
            while (names.hasNext()) if (!allowed.contains(names.next())) throw new IllegalArgumentException();
            JsonNode revision = node.get("revision");
            if (revision == null || !revision.isTextual() || !revision.textValue().matches("[A-Za-z0-9._-]{1,64}")) throw new IllegalArgumentException();
            return service.equals("xc-api")
                ? new RuntimePolicySnapshot(integer(node,"homeTtlSeconds",86400), integer(node,"productTtlSeconds",86400), integer(node,"listTtlSeconds",86400), 8, revision.textValue())
                : new RuntimePolicySnapshot(600,300,60,integer(node,"adminTokenTtlHours",168),revision.textValue());
        } catch (Exception ex) {
            // Configuration can contain secrets or invalid input; never include it in exceptions.
            throw new IllegalArgumentException("Invalid runtime policy schema or range");
        }
    }
    private static int integer(JsonNode node, String name, int max) {
        JsonNode value = node.get(name);
        if (value == null || !value.isIntegralNumber() || !value.canConvertToInt() || value.intValue() < 1 || value.intValue() > max) throw new IllegalArgumentException();
        return value.intValue();
    }
}
