package com.xiachen.yishe.common.config;

/** One immutable version, shared by all readers of a service. */
public record RuntimePolicySnapshot(int homeTtlSeconds, int productTtlSeconds, int listTtlSeconds,
                                    long adminTokenTtlHours, String revision) {}
