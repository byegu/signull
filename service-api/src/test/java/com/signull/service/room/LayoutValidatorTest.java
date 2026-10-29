package com.signull.service.room;

import static org.assertj.core.api.Assertions.*;
import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.*;
import com.signull.service.common.ApiProblem;
import java.util.stream.Stream;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.MethodSource;

class LayoutValidatorTest {
    static final ObjectMapper JSON=new ObjectMapper();
    static ObjectNode layout() throws Exception {
        return (ObjectNode)JSON.readTree("""
          {"schemaVersion":1,"unit":"m","origin":"FRONT_LEFT","width":8,"depth":10,"height":3,
          "boundary":[[0,0],[8,0],[8,10],[0,10]],"objects":[{"id":"d1","type":"DESK","x":1,"y":1,"width":1,"depth":1}],
          "seats":[{"id":"s1","label":"1","x":1,"y":2,"deskId":"d1"}],"zones":[]}
          """);
    }
    @Test void supportsEmptyManualLayoutAndOptionalDeskReference() throws Exception {
        var input=layout(); input.withArray("objects").removeAll(); ((ObjectNode)input.withArray("seats").get(0)).remove("deskId");
        assertThatCode(()->new LayoutValidator().validate(input)).doesNotThrowAnyException();
    }
    @Test void supportsObjectsInsideConcaveRoomIncludingBoundaryContact() throws Exception {
        var input=layout();input.put("depth",8);input.set("boundary",JSON.readTree("[[0,0],[8,0],[8,8],[6,8],[6,4],[2,4],[2,8],[0,8]]"));
        assertThatCode(()->new LayoutValidator().validate(input)).doesNotThrowAnyException();
    }
    @ParameterizedTest @MethodSource("invalidInputs")
    void rejectsAmbiguousGeometryDuplicatesAndReferences(JsonNode input) {
        assertThatThrownBy(()->new LayoutValidator().validate(input)).isInstanceOf(ApiProblem.class)
                .satisfies(error->assertThat(((ApiProblem)error).code()).isEqualTo("INVALID_LAYOUT"));
    }
    static Stream<JsonNode> invalidInputs() throws Exception {
        var schema=layout();schema.put("schemaVersion",4294967297L);
        var duplicateId=layout();duplicateId.withArray("seats").add(duplicateId.withArray("seats").get(0).deepCopy());
        var duplicateLabel=layout();var second=duplicateLabel.withArray("seats").get(0).deepCopy();((ObjectNode)second).put("id","s2").put("x",3);duplicateLabel.withArray("seats").add(second);
        var duplicatePosition=layout();second=duplicatePosition.withArray("seats").get(0).deepCopy();((ObjectNode)second).put("id","s2").put("label","2");duplicatePosition.withArray("seats").add(second);
        var invalidReference=layout();((ObjectNode)invalidReference.withArray("seats").get(0)).put("deskId","missing");
        var crossed=layout();crossed.set("boundary",JSON.readTree("[[0,0],[8,10],[0,10],[8,0]]"));
        var flat=layout();flat.set("boundary",JSON.readTree("[[0,0],[1,0],[2,0]]"));
        var outOfBoundary=layout();outOfBoundary.set("boundary",JSON.readTree("[[0,0],[1,0],[1,10],[0,10]]"));
        var overhangingDesk=layout();((ObjectNode)overhangingDesk.withArray("objects").get(0)).put("x",7.5);
        var nonFinite=layout();nonFinite.put("width",Double.POSITIVE_INFINITY);
        var invalidZone=layout();invalidZone.withArray("zones").add(JSON.readTree("{\"id\":\"z\",\"type\":\"COLLECTION\",\"label\":\"수거함\",\"polygon\":[[0,0],[9,0],[0,2]]}"));
        var wrongUnit=layout();wrongUnit.put("unit","cm");
        return Stream.of(schema,duplicateId,duplicateLabel,duplicatePosition,invalidReference,crossed,flat,outOfBoundary,overhangingDesk,nonFinite,invalidZone,wrongUnit);
    }
}
