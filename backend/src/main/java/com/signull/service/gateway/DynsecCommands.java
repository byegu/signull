package com.signull.service.gateway;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.JsonNodeFactory;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.OptionalLong;
import java.util.regex.Pattern;

/**
 * mosquitto dynamic security 명령 JSON을 만들고 응답·계정 목록을 해석하는 순수 규칙 모음입니다.
 * <p>네트워크 전송은 {@link DynsecAdminClient}가 맡습니다. 비밀번호가 들어간 명령 객체는 로그·예외 메시지에 넣지 않습니다.
 * 자동 발급 계정 이름 규칙({@link #AUTO_ACCOUNT})에 맞지 않는 계정(관리자·다른 용도 계정)은 정리 대상으로 고르지 않습니다.
 */
final class DynsecCommands {
    /** 자동 발급 게이트웨이 계정 이름. 수동 비밀번호 파일 게이트웨이는 이 형식을 쓰면 안 됩니다. */
    static final Pattern AUTO_ACCOUNT=Pattern.compile("^pr[0-9]{1,19}-[0-9a-f]{8}$");
    /** 노트북 프로그램이 처음 한 번 만들어 보관하는 기기 키. 비밀값은 아닙니다. */
    static final Pattern DEVICE_KEY=Pattern.compile("^[0-9a-f]{16}$");
    /** dynsec가 이미 있는 계정 이름의 createClient에 돌려주는 오류 문구. */
    static final String ALREADY_EXISTS="Client already exists";
    private static final Pattern TEXTNAME=Pattern.compile("^signull exp=([0-9]{1,19})(?: .*)?$");
    private static final JsonNodeFactory JSON=JsonNodeFactory.instance;

    private DynsecCommands() { }

    /** 감독관 주체와 기기 키로 게이트웨이 ID를 만듭니다.
     * @param subjectId 감독관 담당자 ID
     * @param deviceKey 16자리 소문자 hex 기기 키
     * @return {@code pr{subjectId}-{deviceKey 앞 8자리}}
     */
    static String gatewayId(long subjectId,String deviceKey) {
        if(subjectId<1||deviceKey==null||!DEVICE_KEY.matcher(deviceKey).matches())throw new IllegalArgumentException("Invalid gateway identity");
        return "pr"+subjectId+"-"+deviceKey.substring(0,8);
    }

    /** 만료 시각·고사실을 dynsec textname에 남기는 형식입니다.
     * @param expiresAt 만료 시각(초 단위로 저장)
     * @param roomId 발급한 고사실
     * @return {@code signull exp=<epoch초> room=<roomId>}
     */
    static String textname(Instant expiresAt,long roomId) { return "signull exp="+expiresAt.getEpochSecond()+" room="+roomId; }

    /** textname에서 만료 epoch초를 읽습니다.
     * @param textname dynsec textname, null 가능
     * @return 형식이 맞으면 만료 epoch초
     */
    static OptionalLong expiry(String textname) {
        if(textname==null)return OptionalLong.empty();
        var m=TEXTNAME.matcher(textname);
        if(!m.matches())return OptionalLong.empty();
        try { return OptionalLong.of(Long.parseLong(m.group(1))); } catch(NumberFormatException e) { return OptionalLong.empty(); }
    }

    static ObjectNode createClient(String username,String password,String textname) {
        return command("createClient",username).put("password",password).put("textname",textname);
    }

    /** 이미 있는 계정의 비밀번호·만료를 바꾸고 다시 켭니다. 비밀번호 변경은 그 계정의 기존 연결을 끊습니다.
     * @param username 게이트웨이 계정
     * @param password 새 비밀번호
     * @param textname 새 만료 기록
     * @return 순서대로 실행할 명령
     */
    static List<ObjectNode> refreshClient(String username,String password,String textname) {
        return List.of(command("setClientPassword",username).put("password",password),
                command("modifyClient",username).put("textname",textname),command("enableClient",username));
    }

    static ObjectNode listClients() { return JSON.objectNode().put("command","listClients").put("verbose",true); }

    static ObjectNode disableClient(String username) { return command("disableClient",username); }

    /** 응답 하나의 오류 문구입니다.
     * @param response dynsec 응답 항목
     * @return 오류가 없으면 null
     */
    static String error(JsonNode response) {
        var e=response.get("error");
        return e==null||e.isNull()?null:e.asText();
    }

    /** {@code listClients verbose} 결과에서 만료된 자동 발급 계정만 고릅니다.
     * <p>이름 규칙에 맞고, textname의 만료가 지금보다 이전이며, 아직 꺼지지 않은 계정입니다.
     * 이름 규칙에 맞지 않거나 textname을 읽을 수 없는 계정은 건드리지 않습니다.
     * @param listResponse listClients 응답 항목
     * @param now 현재 시각
     * @return 끌 계정 이름
     */
    static List<String> expiredAutoAccounts(JsonNode listResponse,Instant now) {
        var out=new ArrayList<String>();
        for(var client:listResponse.path("data").path("clients")) {
            String username=client.path("username").asText("");
            if(!AUTO_ACCOUNT.matcher(username).matches()||client.path("disabled").asBoolean(false))continue;
            var exp=expiry(client.hasNonNull("textname")?client.get("textname").asText():null);
            if(exp.isPresent()&&exp.getAsLong()<now.getEpochSecond())out.add(username);
        }
        return out;
    }

    private static ObjectNode command(String name,String username) { return JSON.objectNode().put("command",name).put("username",username); }
}
