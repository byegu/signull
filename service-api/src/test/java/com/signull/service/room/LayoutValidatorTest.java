package com.signull.service.room;

import static org.assertj.core.api.Assertions.*;
import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.*;
import com.signull.service.common.ApiProblem;
import java.util.stream.Stream;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.MethodSource;
import org.junit.jupiter.params.provider.ValueSource;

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

    @ParameterizedTest @ValueSource(doubles={0,30,-30,90,-90,180,-179.999})
    void acceptsDegreeAnglesAndPreservesInput(double angle) throws Exception {
        var input=rotated(2,3,2,1,angle);var before=input.deepCopy();
        assertThatCode(()->new LayoutValidator().validate(input)).doesNotThrowAnyException();
        assertThat(input).isEqualTo(before);
    }
    @Test void acceptsNegativeUnrotatedOriginWhenFinalShapeFits() throws Exception {
        assertThatCode(()->new LayoutValidator().validate(rotated(-0.1,2.75,2,0.5,45))).doesNotThrowAnyException();
    }
    @Test void positiveDegreesRotateClockwiseInDownwardYAxis() throws Exception {
        var input=rotated(1.5,2.8,3,0.4,45);
        input.set("boundary",JSON.readTree("[[1,1],[2,1],[5,4],[5,5],[4,5],[1,2]]"));
        assertThatCode(()->new LayoutValidator().validate(input)).doesNotThrowAnyException();
        ((ObjectNode)input.withArray("objects").get(0)).put("rotation",-45);
        invalid(input);
    }
    @Test void rejectsRotationThatMovesAnOtherwiseValidBoxOutside() throws Exception {
        invalid(rotated(0,1,1,1,45));
    }
    @ParameterizedTest @ValueSource(doubles={90,180})
    void acceptsExactWallContactAtCardinalAngles(double angle) throws Exception {
        var input=angle==90 ? rotated(-0.5,2,2,1,angle) : rotated(0,0,1,2,angle);
        assertThatCode(()->new LayoutValidator().validate(input)).doesNotThrowAnyException();
    }
    @Test void acceptsFloatingPointContactAtGeneralAngleButNotRealOverhang() throws Exception {
        var input=rotated(Math.sqrt(0.5)-0.5,1.5,1,1,45);
        assertThatCode(()->new LayoutValidator().validate(input)).doesNotThrowAnyException();
        ((ObjectNode)input.withArray("objects").get(0)).put("x",Math.sqrt(0.5)-0.5-0.000001);
        invalid(input);
    }
    @Test void acceptsContactWithDiagonalBoundary() throws Exception {
        var input=rotated(2,2.5+Math.sqrt(0.5),2,1,45);
        input.set("boundary",JSON.readTree("[[0,0],[8,8],[0,8]]"));
        assertThatCode(()->new LayoutValidator().validate(input)).doesNotThrowAnyException();
    }
    @ParameterizedTest @ValueSource(doubles={17.3,30})
    void decimalRoomBoundaryDoesNotEnlargeNumericalToleranceToFloatPrecision(double angle) throws Exception {
        double radians=Math.toRadians(angle),halfX=0.5*Math.cos(radians)+0.3*Math.sin(radians);
        var input=rotated(7.3-halfX-0.5,2.25,1,0.6,angle);
        input.put("width",7.3).put("depth",5.1);input.set("boundary",JSON.readTree("[[0,0],[7.3,0],[7.3,5.1],[0,5.1]]"));
        assertThatCode(()->new LayoutValidator().validate(input)).doesNotThrowAnyException();
        var desk=(ObjectNode)input.withArray("objects").get(0);desk.put("x",desk.path("x").asDouble()+1e-8);
        invalid(input);
    }
    @Test void rejectsConcaveBridgeEvenWhenAllRotatedVerticesAreInside() throws Exception {
        var input=rotated(0.5,3,7,1,10);input.put("depth",8);
        input.set("boundary",JSON.readTree("[[0,0],[8,0],[8,8],[6,8],[6,4],[2,4],[2,8],[0,8]]"));
        invalid(input);
    }
    @ParameterizedTest @MethodSource("invalidRotations")
    void rejectsAmbiguousOrOutOfRangeRotation(JsonNode angle) throws Exception {
        var input=rotated(2,3,2,1,0);((ObjectNode)input.withArray("objects").get(0)).set("rotation",angle);
        invalid(input);
    }
    static Stream<JsonNode> invalidRotations() {
        return Stream.of(DoubleNode.valueOf(-180),DoubleNode.valueOf(180.0001),DoubleNode.valueOf(-180.0001),
                TextNode.valueOf("30"),BooleanNode.TRUE,NullNode.instance,DoubleNode.valueOf(Double.NaN),DoubleNode.valueOf(Double.POSITIVE_INFINITY));
    }
    @Test void rejectsNonFiniteComputedGeometry() throws Exception {
        invalid(rotated(Double.MAX_VALUE,3,Double.MAX_VALUE,1,30));
    }
    @Test void sensorValidationUsesRotatedLayoutAndStillChecksBoundary() throws Exception {
        var input=rotated(2,3,2,1,30);var placement=JSON.readTree("{\"x\":3,\"y\":4,\"z\":2,\"enabled\":true}");
        assertThatCode(()->new LayoutValidator().validatePlacement(input,placement)).doesNotThrowAnyException();
        ((ObjectNode)placement).put("x",9);
        assertThatThrownBy(()->new LayoutValidator().validatePlacement(input,placement)).isInstanceOf(ApiProblem.class)
                .satisfies(error->assertThat(((ApiProblem)error).code()).isEqualTo("INVALID_PLACEMENT"));
    }
    static ObjectNode rotated(double x,double y,double w,double d,double angle) throws Exception {
        var input=layout();input.withArray("seats").removeAll();
        ((ObjectNode)input.withArray("objects").get(0)).put("x",x).put("y",y).put("width",w).put("depth",d).put("rotation",angle);
        return input;
    }
    static void invalid(JsonNode input) {
        assertThatThrownBy(()->new LayoutValidator().validate(input)).isInstanceOf(ApiProblem.class)
                .satisfies(error->assertThat(((ApiProblem)error).code()).isEqualTo("INVALID_LAYOUT"));
    }
}
