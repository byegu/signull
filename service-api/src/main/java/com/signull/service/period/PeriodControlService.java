package com.signull.service.period;
import com.fasterxml.jackson.databind.JsonNode;
import com.signull.service.auth.SignullPrincipal;
import com.signull.service.control.LifecycleService;
import org.springframework.stereotype.Service;
/** 교시 명령의 접수와 실제 적용을 분리하는 영속 수명주기로 연결합니다. */
@Service
public class PeriodControlService {
 private final LifecycleService lifecycle;
 PeriodControlService(LifecycleService lifecycle){this.lifecycle=lifecycle;}
 JsonNode request(SignullPrincipal p,long period,PeriodControlModels.Operation op,JsonNode command,JsonNode reason){return lifecycle.request(p,period,op.name(),command,reason);}
 JsonNode status(SignullPrincipal p,long period,String command){return lifecycle.status(p,period,command);}
 JsonNode retry(SignullPrincipal p,long period,String command){return lifecycle.retry(p,period,command);}
}
