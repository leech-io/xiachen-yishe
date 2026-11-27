package com.xiachen.yishe.common.config;

import com.alibaba.nacos.api.exception.NacosException;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;
import static org.assertj.core.api.Assertions.*;
import static org.mockito.Mockito.*;

class NacosRuntimePolicyLoaderTest {
    private static final String INITIAL="{\"revision\":\"v1\",\"adminTokenTtlHours\":8}";
    @Test void fixedDelayPollingRefreshesAtomicallyRetainsLastGoodAndNeverSubscribes() throws Exception {
        var config=mock(NacosRuntimeConfigReader.class);var executor=mock(ScheduledExecutorService.class);
        var future=mock(ScheduledFuture.class);
        doReturn(future).when(executor).scheduleWithFixedDelay(any(Runnable.class),eq(3000L),eq(3000L),eq(TimeUnit.MILLISECONDS));
        when(config.getConfig()).thenReturn(INITIAL);
        var policy=new RuntimePolicyProvider(8);
        var loader=new NacosRuntimePolicyLoader(config,policy,"xc-admin",INITIAL,executor);
        loader.start();
        var task=ArgumentCaptor.forClass(Runnable.class);
        verify(executor).scheduleWithFixedDelay(task.capture(),eq(3000L),eq(3000L),eq(TimeUnit.MILLISECONDS));
        var initial=policy.current();task.getValue().run();assertThat(policy.current()).isSameAs(initial);
        when(config.getConfig()).thenReturn("{\"revision\":\"v2\",\"adminTokenTtlHours\":1}");
        task.getValue().run();assertThat(policy.current().adminTokenTtlHours()).isEqualTo(1);
        when(config.getConfig()).thenReturn("{\"revision\":\"bad\",\"adminTokenTtlHours\":0}");
        task.getValue().run();assertThat(policy.current().revision()).isEqualTo("v2");
        when(config.getConfig()).thenThrow(new NacosException(500,"private-server-diagnostic"));
        assertThatCode(task.getValue()::run).doesNotThrowAnyException();assertThat(policy.current().revision()).isEqualTo("v2");
        doReturn(INITIAL).when(config).getConfig();
        task.getValue().run();assertThat(policy.current().revision()).isEqualTo("v1");
        loader.stop();verify(future).cancel(true);verify(executor).shutdownNow();
        verify(config).close();
    }
    @Test void initialSnapshotUsesVerifiedLiveDocumentWithoutSecondSdkRead() throws Exception {
        var reader=mock(NacosRuntimeConfigReader.class);var executor=mock(ScheduledExecutorService.class);
        when(reader.getConfig()).thenReturn(INITIAL); // Older cached revision must not be used during startup.
        var policy=new RuntimePolicyProvider(8);
        var live="{\"revision\":\"live-new\",\"adminTokenTtlHours\":1}";
        var loader=new NacosRuntimePolicyLoader(reader,policy,"xc-admin",live,executor);
        loader.start();assertThat(policy.current().revision()).isEqualTo("live-new");
        assertThat(policy.current().adminTokenTtlHours()).isEqualTo(1);verifyNoInteractions(reader);
    }
    @Test void invalidInitialPolicyFailsWithoutStartingBackgroundWork() throws Exception {
        var config=mock(NacosRuntimeConfigReader.class);var executor=mock(ScheduledExecutorService.class);
        var loader=new NacosRuntimePolicyLoader(config,new RuntimePolicyProvider(8),"xc-admin",null,executor);
        assertThatThrownBy(loader::start).isInstanceOf(IllegalArgumentException.class);
        verifyNoInteractions(executor);
    }
}
