package com.signull.service.session;
import com.signull.service.auth.SignullPrincipal;
import com.signull.service.control.PreparationEvidenceService;
import org.springframework.stereotype.Service;
/** 준비 요청을 분석 증거와 불변 스냅샷 검사로 연결합니다. */
@Service
public class PreparationService {
 private final PreparationEvidenceService preparation;
 PreparationService(PreparationEvidenceService preparation){this.preparation=preparation;}
 SessionView requestReady(SignullPrincipal subject,long id,SessionModels.Ready input){return preparation.ready(subject,id,input.expectedVersion());}
 SessionView requestReprepare(SignullPrincipal subject, long id, SessionModels.Reprepare input) {
     return preparation.reprepare(subject, id, input.expectedVersion(), input.reason());
 }
}
