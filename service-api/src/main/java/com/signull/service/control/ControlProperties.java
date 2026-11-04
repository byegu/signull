package com.signull.service.control;

import java.net.URI;
import java.time.Duration;
import java.util.List;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;

/** 변경 가능한 MVP 운영값입니다. 센서 수·신선도는 실측 정확도 보장이 아니며 비밀값은 출력하지 않습니다. */
@ConfigurationProperties("control")
record ControlProperties(@DefaultValue("4") int minimumSensors,
    @DefaultValue("PT30S") Duration heartbeatMaxAge,@DefaultValue("PT5M") Duration baselineMaxAge,
    @DefaultValue("PT10S") Duration minimumMeasurement,@DefaultValue("PT30S") Duration evidenceMaxAge,
    @DefaultValue("PT5S") Duration clockSkew,@DefaultValue("PT2S") Duration httpTimeout,
    @DefaultValue("PT5S") Duration retryDelay,@DefaultValue("PT10S") Duration ackTimeout,
    @DefaultValue("PT30S") Duration leaseDuration,@DefaultValue("3") int maxAttempts,
    @DefaultValue("true") boolean dispatchEnabled,@DefaultValue("") String analysisBaseUrl,
    @DefaultValue("") String serviceToken,@DefaultValue("") String outboundToken) {
    ControlProperties {
        if(minimumSensors<1 || maxAttempts<1)throw new IllegalStateException("Control counts must be positive");
        for(var d:List.of(heartbeatMaxAge,baselineMaxAge,minimumMeasurement,evidenceMaxAge,clockSkew,httpTimeout,retryDelay,ackTimeout,leaseDuration))
            if(d.isNegative()||d.isZero())throw new IllegalStateException("Control durations must be positive");
        if(leaseDuration.compareTo(httpTimeout)<=0)throw new IllegalStateException("Control lease must exceed HTTP timeout");
        for(String token:List.of(serviceToken,outboundToken))if(!token.isBlank()&&(token.length()<32||token.contains("\n")||token.contains("\r")))throw new IllegalStateException("Control service credentials must contain at least 32 characters");
        if(!analysisBaseUrl.isBlank()) {var uri=URI.create(analysisBaseUrl);if(!List.of("http","https").contains(uri.getScheme())||uri.getHost()==null||uri.getUserInfo()!=null||uri.getQuery()!=null||uri.getFragment()!=null)throw new IllegalStateException("Invalid control endpoint");}
    }
    @Override public String toString(){return "ControlProperties[minimumSensors="+minimumSensors+", credentials=REDACTED]";}
}
