package com.xiachen.yishe.api.controller;
import com.xiachen.yishe.common.cache.CacheKeys;
import com.xiachen.yishe.common.cache.JsonCache;
import com.xiachen.yishe.common.config.RuntimePolicyProvider;
import com.xiachen.yishe.domain.service.CatalogService;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import java.time.Duration;
import static org.assertj.core.api.Assertions.*;
import static org.mockito.Mockito.*;
class CachePolicyTest {
    @Test void nextCacheWriteUsesRefreshedTtlWithJitter() {
        var cache=mock(JsonCache.class);var catalog=mock(CatalogService.class);var policy=new RuntimePolicyProvider(8);
        policy.replace(RuntimePolicyProvider.parse("xc-api","{\"revision\":\"r2\",\"homeTtlSeconds\":60,\"productTtlSeconds\":30,\"listTtlSeconds\":10}"));
        new HomeController(catalog,cache,policy).home(1L);
        var ttl=ArgumentCaptor.forClass(Duration.class);
        verify(cache).put(eq(CacheKeys.home(1L)),isNull(),ttl.capture());
        assertThat(ttl.getValue().toSeconds()).isBetween(48L,72L);
        verify(cache,never()).evict(anyString());
    }
}
