package com.signull.service.control;

import static com.signull.service.access.Permission.PREPARATION_WRITE;
import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.signull.service.access.AccessPolicy;
import com.signull.service.auth.*;
import com.signull.service.common.*;
import com.signull.service.room.LayoutValidator;
import com.signull.service.session.SessionView;
import java.time.*;
import java.util.*;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** 인증된 준비 증거를 현재 구성·측정 접수에 묶고, 검증한 구성만 READY 스냅샷으로 확정합니다. */
@Service
public class PreparationEvidenceService {
    private final JdbcClient jdbc;private final ControlJson json;private final LifecycleStore store;private final ControlProperties policy;
    private final LayoutValidator validator;private final Clock clock;private final AccessPolicy access;private final AuthStore auth;
    PreparationEvidenceService(JdbcClient jdbc,ControlJson json,LifecycleStore store,ControlProperties policy,LayoutValidator validator,Clock clock,AccessPolicy access,AuthStore auth){this.jdbc=jdbc;this.json=json;this.store=store;this.policy=policy;this.validator=validator;this.clock=clock;this.access=access;this.auth=auth;}

    @Transactional(readOnly=true)
    ObjectNode context(long id){
        var session=read(id);var room=room(session.roomId());
        long owner=jdbc.sql("SELECT e.organization_id FROM exam e JOIN exam_period p ON p.exam_id=e.exam_id WHERE p.period_id=:id").param("id",session.periodId()).query(Long.class).single();
        if(owner!=room.organizationId())throw new org.springframework.security.access.AccessDeniedException("Room owner mismatch");
        var configuration=configuration(session,room);
        var data=json.object().put("sessionId",Long.toString(id)).put("configHash",json.hash(configuration));data.set("configuration",configuration);return data;
    }

    @Transactional
    ObjectNode evidence(long id,JsonNode input){
        if(input==null||!input.isObject())throw ApiProblem.invalid();
        String report=json.uuid(input.get("reportId")),hash=json.hash(input);var lock=store.lock(store.periodFor(id));var session=lock.session(id);
        var previous=jdbc.sql("SELECT session_id,payload_hash,accepted_version FROM session_preparation_evidence WHERE report_id=CAST(:id AS uuid)").param("id",report).query((r,n)->new StoredReport(r.getLong(1),r.getString(2),r.getInt(3))).optional();
        if(previous.isPresent()){if(previous.get().session()!=id||!previous.get().hash().equals(hash))throw payloadConflict();return json.object().put("sessionId",Long.toString(id)).put("reportId",report).put("version",previous.get().version());}
        if(!Set.of("PREPARING","READY").contains(lock.periodState())||!Set.of("PREPARING","READY").contains(session.state()))throw ControlJson.conflict("NOT_PREPARING");
        var config=configuration(session,lock.rooms().get(session.roomId()));String configHash=json.hash(config);
        if(!configHash.equals(json.text(input,"configHash",64)))throw ControlJson.conflict("CONFIGURATION_CHANGED");
        if(session.state().equals("READY")&&(session.snapshot()==null||!session.snapshot().path("configHash").asText().equals(configHash)))throw ControlJson.conflict("SNAPSHOT_IMMUTABLE");
        var blockers=inspect(session,lock.rooms().get(session.roomId()),config,input);
        // 정상 형식의 최신 부정 관측은 기록해야 오래된 정상 관측으로 시작할 수 없습니다.
        var transientBlockers=Set.of("ANALYSIS_READINESS_STALE","SENSOR_HEARTBEAT_STALE");
        if(!fresh(json.instant(input,"checkedAt"),policy.evidenceMaxAge(),clock.instant())||blockers.stream().anyMatch(b->!transientBlockers.contains(b)))throw ControlJson.preparation(blockers,session.version());
        var latest=latestEvidence(session);if(latest.isPresent()&&!json.instant(input,"checkedAt").isAfter(json.instant(latest.get().report(),"checkedAt")))throw ControlJson.conflict("EVIDENCE_OUT_OF_ORDER");
        if(session.version()==Integer.MAX_VALUE)throw ControlJson.conflict("VERSION_EXHAUSTED");
        int inserted=jdbc.sql("""
            INSERT INTO session_preparation_evidence(session_id,report_id,payload_hash,config_hash,report_json,accepted_version,accepted_at)
            VALUES(:session,CAST(:report AS uuid),:hash,:config,CAST(:json AS jsonb),:version,:now) ON CONFLICT (report_id) DO NOTHING
            """).param("session",id).param("report",report).param("hash",hash).param("config",configHash).param("json",input.toString()).param("version",session.version()+1).param("now",clock.instant().atOffset(ZoneOffset.UTC)).update();
        if(inserted==0)throw payloadConflict();
        var control=(ObjectNode)session.control().deepCopy();
        if(session.state().equals("READY")){
            var life=json.lifecycle(control);life.put("analysisState",blockers.isEmpty()?"READY":"NOT_READY");
            var readiness=json.object().put("ready",blockers.isEmpty()).put("policyVersion","control-mvp-v1").put("reportId",report);var list=readiness.putArray("blockers");new LinkedHashSet<>(blockers).forEach(list::add);life.set("readiness",readiness);control.set("lifecycle",life);
        }
        jdbc.sql("UPDATE exam_room_session SET control_json=CAST(:control AS jsonb),version=version+1 WHERE session_id=:id")
            .param("control",control.toString()).param("id",id).update();
        return json.object().put("sessionId",Long.toString(id)).put("reportId",report).put("version",session.version()+1);
    }

    /** 현재 권한·배정·버전과 신선한 분석 증거를 다시 검사하여 구성의 불변 사본을 저장합니다.
     * @param subject 인증된 사용자
     * @param id 대상 세션
     * @param expectedVersion 클라이언트가 읽은 정수 버전
     * @return 확정된 세션 조회 결과
     */
    @Transactional
    public SessionView ready(SignullPrincipal subject,long id,JsonNode expectedVersion){
        if(expectedVersion==null||!expectedVersion.isIntegralNumber()||!expectedVersion.canConvertToInt()||expectedVersion.intValue()<0)throw ApiProblem.invalid();
        require(subject,id);var lock=store.lock(store.periodFor(id));require(subject,id);var s=lock.session(id);
        if(s.version()!=expectedVersion.intValue())throw version(s.version(),"VERSION_MISMATCH");
        if(!Set.of("PREPARING","READY").contains(lock.examState())||!lock.periodState().equals("PREPARING")||!s.state().equals("PREPARING"))throw version(s.version(),"NOT_PREPARING");
        if(s.snapshot()!=null)throw version(s.version(),"SNAPSHOT_ALREADY_EXISTS");
        var config=configuration(s,lock.rooms().get(s.roomId()));var evidence=latestEvidence(s);
        var blockers=inspect(s,lock.rooms().get(s.roomId()),config,evidence.map(Evidence::report).orElse(null));
        if(evidence.isPresent()&&!evidence.get().hash().equals(json.hash(config)))blockers.add("CONFIGURATION_CHANGED");
        if(!blockers.isEmpty())throw ControlJson.preparation(blockers,s.version());
        if(s.version()==Integer.MAX_VALUE)throw version(s.version(),"VERSION_EXHAUSTED");
        var snapshot=config.deepCopy().put("schemaVersion",2).put("policyVersion","control-mvp-v1").put("configHash",json.hash(config));
        var control=(ObjectNode)s.control().deepCopy();var life=json.lifecycle(control);life.put("analysisState","READY");life.set("readiness",json.object().put("ready",true).put("policyVersion","control-mvp-v1").put("reportId",evidence.get().report().path("reportId").asText()));control.set("lifecycle",life);
        jdbc.sql("UPDATE exam_room_session SET state='READY',config_snapshot=CAST(:snapshot AS jsonb),control_json=CAST(:control AS jsonb),version=version+1 WHERE session_id=:id")
            .param("snapshot",snapshot.toString()).param("control",control.toString()).param("id",id).update();store.aggregate(lock.periodId(),lock.examId());
        return sessionView(id);
    }

    /** 시작 전 READY를 취소하고 이전 준비 자료를 이력으로 옮깁니다.
     * @param subject 현재 기관 또는 해당 시험 본부
     * @param id 대상 고사실 세션
     * @param expectedVersion 클라이언트가 읽은 정수 버전
     * @param reason 재준비 사유
     * @return 새 준비를 시작할 수 있는 PREPARING 세션
     */
    @Transactional
    public SessionView reprepare(SignullPrincipal subject, long id, JsonNode expectedVersion, JsonNode reason) {
        if (expectedVersion == null || !expectedVersion.isIntegralNumber()
                || !expectedVersion.canConvertToInt() || expectedVersion.intValue() < 0) throw ApiProblem.invalid();
        if (reason == null || !reason.isTextual() || reason.textValue().isBlank()
                || reason.textValue().length() > 500 || reason.textValue().indexOf(0) >= 0) throw ApiProblem.invalid();

        requireReprepare(subject, id);
        var locked = store.lock(store.periodFor(id));
        var actor = requireReprepare(subject, id);
        var session = locked.session(id);
        int currentVersion = session.version();
        if (currentVersion != expectedVersion.intValue()) throw version(currentVersion, "VERSION_MISMATCH");
        if (!session.state().equals("READY") || !Set.of("PREPARING", "READY").contains(locked.periodState())
                || !Set.of("PREPARING", "READY").contains(locked.examState())
                || session.started() != null || session.ended() != null) {
            throw version(currentVersion, "REPREPARE_NOT_ALLOWED");
        }
        boolean controlAccepted = jdbc.sql("SELECT EXISTS(SELECT 1 FROM period_control_request WHERE period_id=:id)")
                .param("id", locked.periodId()).query(Boolean.class).single();
        if (controlAccepted) throw version(currentVersion, "REPREPARE_NOT_ALLOWED");

        var now = clock.instant();
        if (currentVersion == Integer.MAX_VALUE) throw version(currentVersion, "VERSION_EXHAUSTED");

        var control = (ObjectNode) session.control().deepCopy();
        var lifecycle = json.lifecycle(control);
        var entry = json.object().put("version", currentVersion + 1)
                .put("resetAt", now.toString()).put("reason", reason.textValue());
        entry.putObject("actor").put("type", actor.type().name()).put("id", Long.toString(actor.subjectId()))
                .put("role", actor.role().name());
        entry.set("configSnapshot", session.snapshot());
        entry.set("readiness", lifecycle.get("readiness"));
        PreparationResetHistory.append(control, entry);
        lifecycle.remove(List.of("readiness", "analysisState"));
        control.set("lifecycle", lifecycle);

        jdbc.sql("""
                UPDATE exam_room_session
                SET state='PREPARING', config_snapshot=NULL,
                    control_json=CAST(:control AS jsonb), version=version+1
                WHERE session_id=:id
                """).param("control", control.toString()).param("id", id).update();
        store.aggregate(locked.periodId(), locked.examId());
        return sessionView(id);
    }

    private SignullPrincipal requireReprepare(SignullPrincipal subject, long id) {
        access.requireSession(subject, id, PREPARATION_WRITE);
        var actor = access.requireCapability(subject, PREPARATION_WRITE);
        if (actor.role() != SignullPrincipal.Role.ORG && actor.role() != SignullPrincipal.Role.HQ) {
            throw new AccessDeniedException("Reprepare access denied");
        }
        auth.scope(actor);
        return actor;
    }

    private SessionView sessionView(long id) {
        return jdbc.sql("SELECT * FROM exam_room_session WHERE session_id=:id").param("id", id)
                .query((row, index) -> SessionView.fromRow(row, json.mapper())).single();
    }
    /** 분석 서버 없이 바로 시작하는 세션의 확정 구성. READY 스냅샷과 같은 모양이며 준비 증거 없이 서비스가 고정했다는 표시를 남깁니다(S15P31B104-222). */
    ObjectNode localSnapshot(LifecycleStore.Session session,LifecycleStore.Room room){
        var config=configuration(session,room);
        return config.deepCopy().put("schemaVersion",2).put("policyVersion","control-mvp-v1").put("configHash",json.hash(config)).put("frozenBy","SERVICE_WITHOUT_ANALYSIS");
    }
    ObjectNode configuration(LifecycleStore.Session session,LifecycleStore.Room room){
        var config=json.object().put("dataKind",session.dataKind()).put("layoutVersion",room.layoutVersion());config.set("layout",room.layout());var nodes=config.putArray("sensors");
        jdbc.sql("SELECT sensor_node_id,node_uid,placement_json::text,capabilities_json::text,organization_id FROM sensor_node WHERE exam_room_id=:id ORDER BY sensor_node_id").param("id",room.id()).query((r,n)->{
            var placement=json.read(r.getString(3));if(placement.path("enabled").isBoolean()&&placement.path("enabled").booleanValue()){
                if(r.getLong(5)!=room.organizationId())throw new org.springframework.security.access.AccessDeniedException("Sensor owner mismatch");
                var node=nodes.addObject().put("nodeId",Long.toString(r.getLong(1))).put("nodeUid",r.getString(2));node.set("placement",placement);node.set("capabilities",json.read(r.getString(4)));
            }return 0;}).list();
        var allowed=config.putArray("allowedSignals");jdbc.sql("SELECT signal_key,signal_type FROM allowed_device WHERE session_id=:id AND revoked_at IS NULL ORDER BY signal_type,signal_key").param("id",session.id()).query((r,n)->{allowed.addObject().put("signalKey",r.getString(1)).put("signalType",r.getString(2));return 0;}).list();return config;
    }
    List<String> startBlockers(LifecycleStore.Session session,LifecycleStore.Room room){
        var config=configuration(session,room);var evidence=latestEvidence(session);var blockers=inspect(session,room,config,evidence.map(Evidence::report).orElse(null));
        if(session.snapshot()==null||session.snapshot().path("schemaVersion").asInt()!=2||!session.snapshot().path("configHash").asText().equals(json.hash(config)))blockers.add("SNAPSHOT_CONFIGURATION_MISMATCH");
        if(evidence.isPresent()&&!evidence.get().hash().equals(json.hash(config)))blockers.add("CONFIGURATION_CHANGED");return blockers;
    }
    private Optional<Evidence> latestEvidence(LifecycleStore.Session session) {
        return jdbc.sql("""
                SELECT config_hash, report_json::text
                FROM session_preparation_evidence
                WHERE session_id=:id AND accepted_version>:resetVersion
                ORDER BY accepted_version DESC LIMIT 1
                """).param("id", session.id()).param("resetVersion", PreparationResetHistory.lastVersion(session.control()))
                .query((row, index) -> new Evidence(row.getString(1), json.read(row.getString(2)))).optional();
    }
    private List<String> inspect(LifecycleStore.Session session,LifecycleStore.Room room,JsonNode config,JsonNode report){
        var blockers=new ArrayList<String>();if(!room.confirmed())blockers.add("LAYOUT_NOT_CONFIRMED");try{validator.validate(room.layout());}catch(ApiProblem e){blockers.add("LAYOUT_INVALID");}
        if(config.path("sensors").size()<policy.minimumSensors())blockers.add("MINIMUM_SENSOR_COUNT");
        var positions=new HashSet<String>();for(var node:config.path("sensors")){try{validator.validatePlacement(room.layout(),node.path("placement"));}catch(ApiProblem e){blockers.add("SENSOR_PLACEMENT_INVALID");}
            var place=node.path("placement");if(!positions.add(Double.toString(place.path("x").asDouble())+":"+Double.toString(place.path("y").asDouble())))blockers.add("SENSOR_POSITIONS_DUPLICATED");
            var caps=node.path("capabilities");if(session.dataKind().equals("LIVE")&&(!caps.path("fixtureOnly").isBoolean()||caps.path("fixtureOnly").booleanValue()||!(isTrue(caps.path("validated").path("bleAdvertisementScan"))||isTrue(caps.path("validated").path("wifi24GHzPromiscuous")))))blockers.add("SENSOR_CAPABILITY_UNVERIFIED");
        }
        var points=config.path("sensors");boolean area=false;
        for(int a=0;a<points.size()&&!area;a++)for(int b=a+1;b<points.size()&&!area;b++)for(int c=b+1;c<points.size();c++){
            var pa=points.get(a).path("placement");var pb=points.get(b).path("placement");var pc=points.get(c).path("placement");
            double cross=(pb.path("x").asDouble()-pa.path("x").asDouble())*(pc.path("y").asDouble()-pa.path("y").asDouble())-(pb.path("y").asDouble()-pa.path("y").asDouble())*(pc.path("x").asDouble()-pa.path("x").asDouble());if(Math.abs(cross)>1e-6){area=true;break;}
        }
        if(points.size()>=3&&!area)blockers.add("SENSOR_POSITIONS_COLLINEAR");
        if(report==null){blockers.add("ANALYSIS_READINESS_UNVERIFIED");return blockers;}
        Instant now=clock.instant();if(!json.bool(report,"analysisReady")||!fresh(json.instant(report,"checkedAt"),policy.evidenceMaxAge(),now))blockers.add("ANALYSIS_READINESS_STALE");
        if(!report.path("nodes").isArray()||report.path("nodes").size()>128)throw ApiProblem.invalid();var heartbeats=new HashMap<String,Instant>();for(var node:report.path("nodes")){if(heartbeats.put(json.text(node,"nodeUid",100),json.instant(node,"heartbeatAt"))!=null)throw ApiProblem.invalid();}
        var selected=new HashSet<String>();for(var node:config.path("sensors")){String uid=node.path("nodeUid").asText();selected.add(uid);if(!heartbeats.containsKey(uid)||!fresh(heartbeats.get(uid),policy.heartbeatMaxAge(),now))blockers.add("SENSOR_HEARTBEAT_STALE");}if(!selected.equals(heartbeats.keySet()))blockers.add("SENSOR_SET_MISMATCH");return blockers;
    }
    private boolean isTrue(JsonNode value){return value.isBoolean()&&value.booleanValue();}
    private boolean fresh(Instant time,Duration age,Instant now){return !time.isAfter(now.plus(policy.clockSkew()))&&!time.isBefore(now.minus(age));}
    private LifecycleStore.Session read(long id){var period=store.periodFor(id);return jdbc.sql("SELECT s.*,ep.exam_id FROM exam_room_session s JOIN exam_period ep ON ep.period_id=s.period_id WHERE s.session_id=:id").param("id",id).query((r,n)->new LifecycleStore.Session(id,period,r.getLong("exam_room_id"),r.getString("state"),r.getInt("version"),r.getString("data_kind"),json.read(r.getString("config_snapshot")),json.read(r.getString("control_json")),null,null)).single();}
    private LifecycleStore.Room room(long id){return jdbc.sql("SELECT * FROM exam_room WHERE exam_room_id=:id").param("id",id).query((r,n)->new LifecycleStore.Room(id,r.getLong("organization_id"),json.read(r.getString("layout_json")),r.getInt("layout_version"),r.getBoolean("layout_confirmed"))).single();}
    private void require(SignullPrincipal p,long id){access.requireSession(p,id,PREPARATION_WRITE);auth.scope(access.requireCapability(p,PREPARATION_WRITE));}
    private ApiProblem version(int version,String reason){return new ApiProblem(HttpStatus.CONFLICT,"SESSION_STATE_CONFLICT","세션의 최신 상태와 버전을 확인해 주세요.",Map.of("currentVersion",version,"reason",reason));}
    private ApiProblem payloadConflict(){return new ApiProblem(HttpStatus.CONFLICT,"COMMAND_PAYLOAD_CONFLICT","같은 식별자의 내용이 다릅니다.",Map.of());}
    private record Evidence(String hash,JsonNode report){}
    private record StoredReport(long session,String hash,int version){}
}
