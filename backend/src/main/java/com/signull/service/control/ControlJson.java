package com.signull.service.control;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.signull.service.common.ApiProblem;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.time.*;
import java.util.*;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;

/** JSON 타입을 추정 변환하지 않고 UUID·시각·구성 동일성을 검사합니다. */
@Component
class ControlJson {
    private final ObjectMapper mapper;
    ControlJson(ObjectMapper mapper){this.mapper=mapper;}
    ObjectMapper mapper(){return mapper;}
    ObjectNode object(){return mapper.createObjectNode();}
    JsonNode read(String value){try{return value==null?null:mapper.readTree(value);}catch(Exception e){throw new IllegalStateException("Invalid stored control JSON",e);}}
    String text(JsonNode n,String field,int max){var v=n.get(field);if(v==null||!v.isTextual()||v.textValue().isBlank()||v.textValue().length()>max||v.textValue().indexOf(0)>=0)throw ApiProblem.invalid();return v.textValue();}
    String uuid(JsonNode value){if(value==null||!value.isTextual())throw ApiProblem.invalid();try{String canonical=UUID.fromString(value.textValue()).toString();if(!canonical.equalsIgnoreCase(value.textValue()))throw ApiProblem.invalid();return canonical;}catch(IllegalArgumentException e){throw ApiProblem.invalid();}}
    long integer(JsonNode n,String field){var v=n.get(field);if(v==null||!v.isIntegralNumber()||!v.canConvertToLong()||v.longValue()<0)throw ApiProblem.invalid();return v.longValue();}
    boolean bool(JsonNode n,String field){var v=n.get(field);if(v==null||!v.isBoolean())throw ApiProblem.invalid();return v.booleanValue();}
    Instant instant(JsonNode n,String field){try{return Instant.parse(text(n,field,64));}catch(DateTimeException e){throw ApiProblem.invalid();}}
    String hash(JsonNode value){try{return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(mapper.writeValueAsBytes(canonical(value))));}catch(Exception e){throw new IllegalStateException("Cannot hash control JSON",e);}}
    private JsonNode canonical(JsonNode value){if(value.isObject()){var o=object();var keys=new TreeSet<String>();value.fieldNames().forEachRemaining(keys::add);keys.forEach(k->o.set(k,canonical(value.get(k))));return o;}if(value.isArray()){var a=mapper.createArrayNode();value.forEach(v->a.add(canonical(v)));return a;}return value;}
    ObjectNode lifecycle(JsonNode control){if(control==null||!control.isObject())throw conflict("CONTROL_STORAGE_UNSUPPORTED");var life=control.get("lifecycle");if(life==null)return object().put("schemaVersion",1);if(!life.isObject()||!life.path("schemaVersion").isIntegralNumber()||!life.path("schemaVersion").canConvertToInt()||life.path("schemaVersion").asInt()!=1)throw conflict("CONTROL_STORAGE_UNSUPPORTED");return (ObjectNode)life.deepCopy();}
    static ApiProblem conflict(String reason){return new ApiProblem(HttpStatus.CONFLICT,"SESSION_STATE_CONFLICT","현재 세션과 명령 상태를 확인해 주세요.",Map.of("reason",reason));}
    static ApiProblem preparation(List<String> blockers,int version){return new ApiProblem(HttpStatus.CONFLICT,"PREPARATION_INCOMPLETE","준비 검사 결과를 확인해 주세요.",Map.of("blockers",List.copyOf(blockers),"currentVersion",version,"policyResolved",true));}
}
